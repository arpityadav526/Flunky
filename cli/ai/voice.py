"""Optional local speech input. Audio is temporary; sending text requires review."""

import importlib
import os
import select
import sys
import tempfile
import wave
from enum import Enum
from pathlib import Path
from typing import Any

import typer

from cli import ui
from cli.ai import runner


class SpeechModel(str, Enum):
    tiny = "tiny"
    base = "base"
    small = "small"


class VoiceError(ValueError):
    """An actionable speech setup or capture error."""


def dependency(name: str) -> Any:
    try:
        return importlib.import_module(name)
    except (ImportError, OSError) as exc:
        raise VoiceError(
            "Voice dependencies are missing or could not load. In the Flunky checkout run "
            "`uv sync --extra voice` (installed package: pip install 'flunky[voice]'). "
            "On Linux, install your distribution's PortAudio library too."
        ) from exc


def load_model(model: SpeechModel, *, download: bool = False) -> Any:
    whisper = dependency("faster_whisper")
    try:
        return whisper.WhisperModel(
            model.value, device="cpu", compute_type="int8", local_files_only=not download
        )
    except Exception as exc:
        raise VoiceError(
            f"Speech model could not load. Run `flunky ai voice-setup --model {model.value}` "
            "with an internet connection, then retry."
        ) from exc


def stop_requested() -> bool:
    if os.name == "nt":
        keyboard = importlib.import_module("msvcrt")
        while keyboard.kbhit():
            if keyboard.getwch() in {"\r", "\n"}:
                return True
        return False
    readable, _, _ = select.select([sys.stdin], [], [], 0)
    if readable:
        sys.stdin.readline()
        return True
    return False


def record_audio(path: Path, *, seconds: int, device: int | None) -> None:
    sound = dependency("sounddevice")
    try:
        info = sound.query_devices(device, "input")
        rate = int(info["default_samplerate"])
        block = max(1, rate // 10)
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(rate)
            with sound.RawInputStream(
                samplerate=rate, channels=1, dtype="int16", device=device, blocksize=block
            ) as stream:
                ui.get_console().print(
                    f"Recording — speak now. Enter stops; Ctrl+C cancels. Maximum {seconds}s.",
                    markup=False,
                )
                for _ in range(seconds * 10):
                    if stop_requested():
                        break
                    data, overflow = stream.read(block)
                    if overflow:
                        raise VoiceError("Microphone audio dropped. Close busy apps and try again.")
                    output.writeframesraw(bytes(data))
    except VoiceError:
        raise
    except Exception as exc:
        raise VoiceError(
            "Could not record the microphone. Allow microphone access for your terminal in "
            "system settings, connect an input device, or choose one with --device. "
            "Use `flunky ai voice-devices` to list inputs."
        ) from exc


def transcribe(path: Path, model: Any, language: str | None, vocabulary: str = "") -> str:
    try:
        # WAV-only and bounded input prevents accidentally decoding hours of media.
        with wave.open(str(path), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
            if duration < 0.3 or duration > 60:
                raise VoiceError("Use a PCM WAV recording between 0.3 and 60 seconds.")
        segments, _ = model.transcribe(
            str(path),
            language=language,
            vad_filter=True,
            beam_size=5,
            condition_on_previous_text=False,
            **({"initial_prompt": f"Project vocabulary: {vocabulary}."} if vocabulary else {}),
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
    except VoiceError:
        raise
    except Exception as exc:
        raise VoiceError(
            "Could not transcribe audio. Use a PCM WAV file and a valid language code."
        ) from exc
    if not text:
        raise VoiceError("No speech detected. Speak clearly near the microphone and try again.")
    if len(text) > 4000:
        raise VoiceError("The request is too long. Record a shorter request.")
    return text


def setup_command(model: SpeechModel = typer.Option(SpeechModel.base, "--model")) -> None:
    """Download and load a local speech model once (internet needed for download)."""
    try:
        ui.get_console(error=True).print("Downloading/loading the speech model…", markup=False)
        load_model(model, download=True)
        ui.output(
            {"model": model.value, "ready": True},
            "Voice model ready. Speech recognition runs locally.",
        )
    except VoiceError as exc:
        raise typer.BadParameter(str(exc)) from exc


def devices_command() -> None:
    """List available microphone device IDs without recording."""
    try:
        sound = dependency("sounddevice")
        devices = [
            {"id": i, "name": item["name"]}
            for i, item in enumerate(sound.query_devices())
            if item["max_input_channels"] > 0
        ]
        ui.output(
            {"devices": devices},
            "\n".join(f"{d['id']}: {d['name']}" for d in devices) or "No microphones found.",
        )
    except VoiceError as exc:
        raise typer.BadParameter(str(exc)) from exc
    except Exception as exc:
        raise typer.BadParameter(
            "Could not list microphones. Check audio drivers and permissions."
        ) from exc


def voice_command(
    folder: Path = typer.Argument(Path(".")),
    model: SpeechModel = typer.Option(SpeechModel.base, "--model"),
    language: str | None = typer.Option(
        None, "--language", help="Language code, e.g. en or hi; default: detect."
    ),
    seconds: int = typer.Option(30, "--seconds", min=1, max=60, help="Maximum recording time."),
    device: int | None = typer.Option(
        None, "--device", help="Input device ID; default: system microphone."
    ),
    audio: Path | None = typer.Option(
        None, "--audio", help="Use a short PCM WAV instead of the microphone."
    ),
    preview: bool = typer.Option(False, "--preview", help="Transcribe only; do not open Codex."),
    codex: str = typer.Option("codex", "--codex"),
) -> None:
    """Press Enter to record, review the transcript, then send it to Codex."""
    try:
        context = runner.inspect_project(folder)
        if not context["stacks"]:
            raise VoiceError("Choose a Python or Node.js project folder.")
        interactive = sys.stdin.isatty() and sys.stdout.isatty() and not ui.state.json
        if (audio is None or not preview) and not interactive:
            raise VoiceError(
                "Voice needs an interactive terminal. For scripts use --audio FILE --preview."
            )
        if not preview:
            runner.find_codex(codex)
        if audio is not None:
            audio = audio.expanduser().resolve()
            if not audio.is_file() or audio.stat().st_size > 25_000_000:
                raise VoiceError("Choose an existing PCM WAV file smaller than 25 MB.")
        ui.get_console(error=True).print("Loading local speech recognition…", markup=False)
        speech = load_model(model)
        if audio is None:
            typer.prompt("Press Enter when ready to record", default="", show_default=False)
            with tempfile.TemporaryDirectory(prefix="flunky-voice-") as directory:
                recording = Path(directory) / "request.wav"
                record_audio(recording, seconds=seconds, device=device)
                text = transcribe(recording, speech, language)
        else:
            text = transcribe(audio, speech, language)
        if preview:
            ui.output({"transcript": text, "sent": False}, text)
            return
        console = ui.get_console()
        console.print("Heard: " + text, markup=False)
        choice = typer.prompt("Send, edit, or cancel? [s/e/c]", default="c").strip().lower()
        if choice in {"e", "edit"}:
            text = typer.prompt("Edit request", default=text).strip()
            # Explicit confirmation even when global --yes is present.
            console.print("Send this request: " + text, markup=False)
            send = typer.confirm("Send to Codex?", default=False)
        else:
            send = choice in {"s", "send"}
        if not send:
            ui.output({"sent": False}, "Cancelled. Nothing sent to Codex.")
            return
        from cli.ai import start

        start(Path(context["folder"]), text, False, codex)
    except (KeyboardInterrupt, typer.Abort):
        ui.output({"sent": False}, "Voice input cancelled.")
        raise typer.Exit(130) from None
    except (ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
