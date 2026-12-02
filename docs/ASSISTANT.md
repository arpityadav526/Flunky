# Try the project-launch assistant

This experimental first version connects Flunky to an installed Codex CLI. It works
in your terminal and uses Codex's existing sign-in and allowance. You do not need
a Flunky account, a running Flunky API, or a separate AI API key.

## First test

Install and sign in to [Codex CLI](https://developers.openai.com/codex/cli), then
run these from a terminal. From a Flunky source checkout, prefix `flunky` with
`uv run`. If an editable-install launcher cannot find `cli`, use
`uv run python -m cli.entry ai start "/path/to/project"` from the checkout.

```sh
codex login
flunky ai inspect "/path/to/project"
flunky ai start "/path/to/project" --dry-run
flunky ai start "/path/to/project"
```

Choose a project you are comfortable letting Codex edit. This version detects
Python and Node.js projects, including FastAPI and Next.js. Point directly at the
folder containing `pyproject.toml`, `requirements.txt`, or `package.json`; it does
not search monorepo subfolders. Inspection and preview do not contact AI or run
project commands. They read only these manifests, not `.env` files.

The start command opens Codex in the selected folder. Codex supplies the progress,
questions, and approval interface. It receives instructions to inspect the project,
preserve existing edits, use local dependencies, make minimal fixes, and actually
check results. You can answer questions in that session. Exit Codex to return to
Flunky. The session uses `workspace-write` and `on-request` approvals, without
bypassing its sandbox. Codex still reads project context and uses its own configured
provider/settings; Flunky does not copy or store your Codex credentials.

For a different task or executable:

```sh
flunky ai start . --goal "Fix the error that prevents this app starting"
flunky ai start . --codex "/path/to/codex"
```

## Check the result

Follow the start command Codex gives you. Keep the server running in another
terminal and check the relevant local endpoint:

```sh
flunky ai check http://127.0.0.1:3000/
flunky ai check http://127.0.0.1:8000/health
flunky ai status "/path/to/project"
```

The HTTP check returns success for a 2xx/3xx response, without following redirects.
It only accesses loopback addresses, ignores proxy settings, and times out after
five seconds. It proves an endpoint responds, not that it belongs to the selected
project or that every feature works. The endpoint is checked when you run the
command; there is no background monitoring.

`status` reads the last session record for that folder. A successful Codex exit is
called `session_finished`, never “app running.” A forcibly killed Flunky process
can leave an `in_progress` record; this is not a live process indicator. The record
is stored under Flunky's local config directory in `assistant/`, contains timestamps
and exit status, and is replaced on the next run. It does not store prompts, model
responses, or credentials. Codex manages its own session history.

## What to test and tell us

Try one small existing project. Note whether inspection identifies it correctly,
whether Codex can get it running, how often it needs your help, and whether the
final instructions are clear. Compare that experience with opening Codex directly.

General-purpose server management, saved launch recipes,
and other providers are later steps. This foundation separates local inspection,
provider execution, and HTTP verification so those interfaces can be added without
rewriting the whole CLI. Live model quality and cross-platform terminal behavior
still need hands-on testing; automated tests simulate the provider boundary.

## Voice input

Voice input is now available as an optional local feature. Install its dependencies
and download the speech model once:

```sh
uv sync --extra voice
uv run --extra voice python -m cli.entry ai voice-setup
```

Then, from the Flunky checkout:

```sh
uv run --extra voice python -m cli.entry ai voice "/path/to/project"
```

1. Press Enter when ready. If your operating system asks, allow microphone access
   for the terminal application.
2. Speak your request, then press Enter to stop. Recording stops automatically at
   30 seconds (adjust with `--seconds`, up to 60). Ctrl+C cancels.
3. Read the transcript. Enter `s` to send it, `e` to edit it, or `c` to cancel.
   Editing requires a separate confirmation. Global `--yes` does not skip review.
4. Codex opens with the approved request. Continue in its terminal interface.

To test recognition without sending anything to Codex:

```sh
uv run --extra voice python -m cli.entry ai voice "/path/to/project" --preview
uv run --extra voice python -m cli.entry ai voice-devices
```

Use `--device ID` to select a listed microphone, `--language en` for English or
`--language hi` for Hindi; the default detects language. Accuracy varies, especially
for project names and mixed-language speech. Always review before sending.

Models: `base` is the default; `tiny` is faster; `small` is larger and may improve
accuracy. Download the chosen model with `ai voice-setup --model small`, then use
`ai voice ... --model small`. Models are cached locally by Hugging Face. Setup needs
internet and disk space; subsequent recognition uses cached files only. There is
no paid transcription API. Codex still uses its configured account and allowance.

Microphone recordings live in a temporary directory and are deleted on normal
completion, errors, or cancellation. A forced kill or power failure may leave a
temporary directory. Audio is not uploaded to a transcription service. Only text
you approve is passed to Codex. Existing audio files supplied with `--audio` are
left untouched. To test a short PCM WAV file without a microphone:

```sh
uv run --extra voice python -m cli.entry ai voice . --audio request.wav --preview
```

This accepts PCM WAV recordings of 0.3–60 seconds, smaller than 25 MB. File preview
supports `--json` and non-interactive execution. Live recording and sending require
an interactive terminal. Linux may need the distribution's PortAudio library;
macOS and Windows pip wheels include it. If recording fails, check the operating
system's microphone permissions and selected input device.

This release adds voice **input**. It does not listen in the background, respond
aloud, or provide an always-on wake word. Speech recognition uses
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) and microphone capture
uses [sounddevice](https://python-sounddevice.readthedocs.io/en/latest/installation.html).
PyAV is temporarily constrained below 19 for compatibility with the released
faster-whisper decoder ([upstream issue](https://github.com/SYSTRAN/faster-whisper/issues/1589)).


## Mac menu-bar app

Install from the checkout with Xcode Command Line Tools, uv, and a signed-in Codex CLI:

```sh
uv run python scripts/install_voice_desktop.py --project "/path/to/project" --login --desktop-shortcut
```

The installer builds **Flunky Voice** in your user Applications folder. Both flags
are optional. `--login` adds a launch-at-login item and `--desktop-shortcut` adds a
Desktop launcher. Choose **Change project** in Flunky to switch folders.

Press **Control+A**, then **S** within 1.5 seconds to record. Repeat to stop.
On first use, macOS may ask for microphone access. Flunky reads back the
transcript. To send or cancel, use the buttons or activate the shortcut again,
say **send** or **cancel**, and stop recording. Flunky speaks the result.

### Review proposed edits

Select **Preview file edits before applying** while reviewing your request.
Codex generates a proposal under read-only access. Review the exact diff
and choose **Apply changes** or **Discard**. A preview supports up to six existing
UTF-8 text files, each up to 32 KB. Flunky checks that the originals still match
before applying changes and rejects linked files, paths outside the project,
and hidden paths. Previews expire after 30 minutes. When you approve edits,
Flunky writes them directly to the selected project's files. Review the diff
and use version control if you want to preserve a prior version.

The Codex command sandbox allows reads in the selected project and basic
system runtime files. It blocks common secret files such as `.env`, direct
command network access, and unrelated folders. Desktop runs disable web search,
connectors, and plugins. Codex still connects to its model service to process
your approved request and relevant project context.

### Start ChurnGuard

Choose your trusted ChurnGuard local checkout, then say **Start ChurnGuard** and
confirm, or choose **Start ChurnGuard** from the Flunky menu. The launcher runs
the project's existing Python environment with fixed FastAPI and Streamlit
commands. It binds both services to loopback, checks their health endpoints, and
shows **Open dashboard** when both respond. Choose **Stop ChurnGuard** to stop
the two services Flunky started. Both services can keep running after you quit
Flunky, and the menu can stop them after reopening it.

The launcher currently recognizes ChurnGuard only. It runs local project code
under your Mac account in the selected checkout, separate from the Codex
command sandbox. It disables dotenv loading, uses the project's normal local
data paths, and requires the dependencies and model files to be installed.
Health checks verify the servers respond.

### Tune the voice and view activity

- **Speaking voice** previews installed macOS voices. Automatic mode prefers an
  installed Enhanced or Premium English voice.
- **Recognition language** offers English, Hindi, and automatic detection.
  Auto detection chooses a language per recording. Mixed-language commands can
  still need transcript correction.
- **Project vocabulary** saves up to 400 characters of words per folder, such as
  product names and libraries. The current folder name is included automatically.
- **Activity history** shows up to 100 recent entries with UTC timestamps, project
  names, action types, outcomes, and applied filenames. It excludes audio,
  transcripts, diffs, and Codex results. Pending edit previews are stored separately
  under Flunky's local config directory until applied or discarded. Expired previews are rejected and cleaned up during later preview operations.
