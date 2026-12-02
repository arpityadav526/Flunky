# Use Flunky on Windows

The Windows CLI supports project inspection and launch, scaffolding, task
management, and optional microphone input through the terminal. The native
Flunky Voice menu-bar app is available on macOS.

## Install

Install uv from [Astral's instructions](https://docs.astral.sh/uv/getting-started/installation/),
then open a fresh PowerShell window.

```powershell
uv tool install --python 3.13 "flunky @ https://github.com/arpityadav526/Flunky/archive/refs/heads/main.zip"
uv tool update-shell
```

Reopen PowerShell and verify with `flunky --version`.

For a **Start menu shortcut**, clone the repository or extract the
[source ZIP](https://github.com/arpityadav526/Flunky/archive/refs/heads/main.zip).
Open PowerShell in that folder. Review the installer script, then run:

```powershell
powershell -NoProfile -ExecutionPolicy RemoteSigned -File scripts/install_windows.ps1
```

If Windows marks the downloaded script as remote, review it before using
`Unblock-File scripts/install_windows.ps1`. The installer itself requires no
administrator account. Search for **Flunky** in Start to open the command guide.

Add `-Voice` to the installer command to include voice dependencies. Then run
`flunky ai voice-setup` once to download the speech model. From a project folder,
run `flunky ai voice . --preview` to try transcription. To send approved text
to Codex, install and sign in to the Codex CLI separately and omit `--preview`.
Allow microphone access for desktop apps if Windows asks.

## First use

```powershell
cd 'C:\Users\you\source\my-project'
flunky project inspect .
flunky project run start . --dry-run
flunky project run start .
```

Run `flunky project brief .` for a short handoff to another assistant.
To uninstall, run `uv tool uninstall flunky` and remove the optional Flunky
shortcut from your Start menu Programs folder.
