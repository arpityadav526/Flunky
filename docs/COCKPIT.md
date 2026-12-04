# Flunky Cockpit for macOS

Cockpit is a native SwiftUI app, separate from Flunky Voice. It doesn't need an
account, microphone access, or a hosted server. It supports macOS 13 and newer.

## Try the review build

From the Flunky checkout on your Mac, with uv and Xcode Command Line Tools:

```sh
uv sync --locked
uv run --locked python scripts/build_cockpit.py
open "build/Flunky Cockpit.app"
```

Keep the checkout and its `.venv` in place while using this build. It uses the
Flunky Python environment and tool lookup path from the terminal where you built
it. If you already built a copy, choose a new path with `--output` to preserve it.

## What to try

1. Choose **Add Project** and select a local folder. Cockpit remembers it on this Mac.
2. Check the detected stack, launch command, and setup notes. Inspection does not
   execute project code.
3. Click **Launch** and confirm you trust that folder. For a generic project,
   open **Logs** to find the server's local address. Enter it in the URL field,
   click **Check URL**, and then **Open App** when it responds.
4. Click **Stop** when you're done. Cockpit stops the generic launch session and
   its workers. Generic launches also get a stop request when Cockpit quits.

If the project is a supported ChurnGuard checkout, Cockpit offers the existing
**ChurnGuard API + dashboard** preset. It waits for both services before offering
**Open App**. That preset uses Flunky's existing supervisor and can remain active
across app quits, just like Flunky Voice. Use **Stop** (or **Stop Existing** after
reopening Cockpit) to end it.

The first version launches one project at a time. It doesn't install project
dependencies, run a guessed command, configure public access, or apply
AI edits. Generic launches use the project's own server settings.
