"""Speech boundaries: review before execution, offline models, and capture cleanup."""

import sys
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import typer
from typer.testing import CliRunner

from cli import main, ui
from cli.ai import voice


@pytest.fixture
def project(tmp_path):
    (tmp_path / "requirements.txt").write_text("fastapi")
    return tmp_path


@pytest.fixture
def wav(tmp_path):
    path = tmp_path / "sample.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\0" * 32000)
    return path


def invoke(project, **options):
    args = dict(
        folder=project,
        model=voice.SpeechModel.base,
        language=None,
        seconds=30,
        device=None,
        audio=None,
        preview=False,
        codex="codex",
    )
    args.update(options)
    voice.voice_command(**args)


@pytest.fixture
def speech(monkeypatch):
    ui.configure(set())
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(voice.runner, "find_codex", lambda _: "codex")
    monkeypatch.setattr(voice, "load_model", lambda *a, **k: object())
    monkeypatch.setattr(voice, "transcribe", lambda *a: "Get this project running")
    start = Mock()
    monkeypatch.setattr("cli.ai.start", start)
    return start


def test_audio_preview_never_executes(project, wav, speech):
    invoke(project, audio=wav, preview=True)
    speech.assert_not_called()


@pytest.mark.parametrize("choice", ["c", "cancel", "", "nonsense"])
def test_cancel_and_unknown_choices_do_not_send(project, wav, speech, monkeypatch, choice):
    ui.state.yes = True
    monkeypatch.setattr(voice.typer, "prompt", lambda *a, **k: choice)
    invoke(project, audio=wav)
    speech.assert_not_called()


def test_send_reviewed_text(project, wav, speech, monkeypatch):
    monkeypatch.setattr(voice.typer, "prompt", lambda *a, **k: "s")
    invoke(project, audio=wav)
    speech.assert_called_once_with(project, "Get this project running", False, "codex")


@pytest.mark.parametrize("confirmed", [False, True])
def test_edit_requires_confirmation(project, wav, speech, monkeypatch, confirmed):
    monkeypatch.setattr(voice.typer, "prompt", Mock(side_effect=["e", "Run tests only"]))
    monkeypatch.setattr(voice.typer, "confirm", lambda *a, **k: confirmed)
    invoke(project, audio=wav)
    if confirmed:
        speech.assert_called_once_with(project, "Run tests only", False, "codex")
    else:
        speech.assert_not_called()


@pytest.mark.parametrize("cancelled", [False, True])
def test_microphone_temporary_file_cleanup(project, speech, monkeypatch, cancelled):
    paths = []

    def record(path, **kwargs):
        paths.append(path)
        path.write_bytes(b"private audio")
        if cancelled:
            raise KeyboardInterrupt

    monkeypatch.setattr(voice, "record_audio", record)
    monkeypatch.setattr(voice.typer, "prompt", lambda *a, **k: "")
    if cancelled:
        with pytest.raises(typer.Exit) as exc:
            invoke(project, preview=True)
        assert exc.value.exit_code == 130
    else:
        invoke(project, preview=True)
    assert paths and not paths[0].exists()
    speech.assert_not_called()


def test_script_requires_audio_preview(project):
    result = CliRunner().invoke(main.app, ["ai", "voice", str(project)])
    assert result.exit_code != 0
    assert "interactive terminal" in result.output


def test_json_audio_preview(project, wav, speech):
    import json

    result = CliRunner().invoke(
        main.app, ["--json", "ai", "voice", str(project), "--audio", str(wav), "--preview"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["transcript"] == "Get this project running"
    speech.assert_not_called()


def test_invalid_project_and_missing_audio(tmp_path, project, speech):
    with pytest.raises(typer.BadParameter, match="existing PCM WAV"):
        invoke(project, audio=tmp_path / "missing.wav", preview=True)
    (project / "requirements.txt").unlink()
    with pytest.raises(typer.BadParameter, match="Python or Node"):
        invoke(project, preview=True)
    speech.assert_not_called()


def test_missing_dependency(monkeypatch):
    monkeypatch.setattr(voice.importlib, "import_module", Mock(side_effect=ImportError))
    with pytest.raises(voice.VoiceError, match="uv sync --extra voice"):
        voice.dependency("faster_whisper")


def test_models_offline_except_setup(monkeypatch):
    whisper = SimpleNamespace(WhisperModel=Mock())
    monkeypatch.setattr(voice, "dependency", lambda _: whisper)
    voice.load_model(voice.SpeechModel.base)
    assert whisper.WhisperModel.call_args.kwargs["local_files_only"] is True
    voice.setup_command(voice.SpeechModel.tiny)
    assert whisper.WhisperModel.call_args.kwargs["local_files_only"] is False
    whisper.WhisperModel.side_effect = RuntimeError("not cached")
    with pytest.raises(typer.BadParameter, match="voice-setup"):
        voice.setup_command(voice.SpeechModel.base)


def test_transcription_validation_and_vad(wav):
    model = SimpleNamespace(
        transcribe=Mock(return_value=([SimpleNamespace(text=" Run tests. ")], None))
    )
    assert voice.transcribe(wav, model, "en") == "Run tests."
    assert model.transcribe.call_args.kwargs["vad_filter"] is True
    for text in ["", "x" * 4001]:
        model.transcribe.return_value = ([SimpleNamespace(text=text)], None)
        with pytest.raises(voice.VoiceError):
            voice.transcribe(wav, model, None)
    model.transcribe.side_effect = RuntimeError("bad")
    with pytest.raises(voice.VoiceError, match="Could not transcribe"):
        voice.transcribe(wav, model, "bad")
    wav.write_bytes(b"not wav")
    with pytest.raises(voice.VoiceError, match="PCM WAV"):
        voice.transcribe(wav, model, None)


def test_too_short_audio(wav):
    with wave.open(str(wav), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\0" * 10)
    with pytest.raises(voice.VoiceError, match="0.3 and 60"):
        voice.transcribe(wav, object(), None)


def test_recording_stops_and_closes_stream(wav, monkeypatch):
    stream = MagicMock()
    stream.__enter__.return_value = stream
    stream.read.return_value = (b"\0" * 3200, False)
    sound = SimpleNamespace(
        query_devices=lambda *a: {"default_samplerate": 16000},
        RawInputStream=Mock(return_value=stream),
    )
    monkeypatch.setattr(voice, "dependency", lambda _: sound)
    monkeypatch.setattr(
        voice, "stop_requested", Mock(side_effect=[False, False, False, False, True])
    )
    voice.record_audio(wav, seconds=30, device=2)
    with wave.open(str(wav)) as recorded:
        assert recorded.getnframes() == 6400
    stream.__exit__.assert_called_once()
    assert sound.RawInputStream.call_args.kwargs["device"] == 2
    monkeypatch.setattr(voice, "stop_requested", lambda: False)
    stream.read.return_value = (b"", True)
    with pytest.raises(voice.VoiceError, match="dropped"):
        voice.record_audio(wav, seconds=1, device=None)
    sound.RawInputStream.side_effect = RuntimeError("denied")
    with pytest.raises(voice.VoiceError, match="microphone access"):
        voice.record_audio(wav, seconds=1, device=None)


def test_list_devices(monkeypatch):
    ui.configure(set())
    sound = SimpleNamespace(
        query_devices=Mock(
            return_value=[
                {"name": "Speaker", "max_input_channels": 0},
                {"name": "Microphone", "max_input_channels": 1},
            ]
        )
    )
    monkeypatch.setattr(voice, "dependency", lambda _: sound)
    voice.devices_command()
    assert ui.state.data == {"devices": [{"id": 1, "name": "Microphone"}]}
    sound.query_devices.side_effect = RuntimeError("device failure")
    with pytest.raises(typer.BadParameter, match="Could not list"):
        voice.devices_command()


def test_posix_enter_stop(monkeypatch):
    monkeypatch.setattr(voice, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(voice.select, "select", lambda *a: ([sys.stdin], [], []))
    monkeypatch.setattr(sys.stdin, "readline", lambda: "\n")
    assert voice.stop_requested()
    monkeypatch.setattr(voice.select, "select", lambda *a: ([], [], []))
    assert not voice.stop_requested()


def test_windows_enter_stop(monkeypatch):
    keyboard = SimpleNamespace(
        kbhit=Mock(side_effect=[True, True]), getwch=Mock(side_effect=["x", "\r"])
    )
    monkeypatch.setattr(voice, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(voice.importlib, "import_module", lambda _: keyboard)
    assert voice.stop_requested()
    keyboard.kbhit = lambda: False
    assert not voice.stop_requested()


def test_real_audio_decoder_when_voice_extra_installed(wav):
    # No model download or microphone needed. Catches incompatible PyAV upgrades.
    audio = pytest.importorskip("faster_whisper.audio")
    decoded = audio.decode_audio(str(wav), sampling_rate=16000)
    assert decoded.shape == (16000,)
    assert not decoded.any()
