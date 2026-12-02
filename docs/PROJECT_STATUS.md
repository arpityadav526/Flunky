# Flunky: current project status

Reviewed November 30, 2026. Version 0.1.0. Current runtime requirement: Python 3.11 or newer.

Flunky is a working terminal tool with two main jobs:

- **Manage tasks:** accounts, priorities, due dates, a terminal task board, offline changes, and sync.
- **Start projects:** starter code, documentation, and checks for ten technology stacks. This works locally without an account.

## Improvements completed

- Real email delivery support through an SMTP provider.
- Shared request protection through the existing PostgreSQL database; no separate service is needed.
- One sync process per account/cache on a machine.
- Task versions that detect edits from another device, preserve queued changes, and let you choose which copy to keep.
- A scoped mobile dependency fix, with a fresh zero-advisory npm audit and generated-project tests/build checks.
- Refreshed lockfile, a pinned CI package manager, and a successful fresh Python 3.12 documentation build.

See [the work report](WORK_REPORT.md) for validation and [production setup](PRODUCTION_SETUP.md) for configuration/migration instructions.

## Project onboarding and Windows

`flunky project inspect` detects commands and setup gaps for Python and Node.js
repos. `project run` previews or runs trusted local scripts, `project check` probes
local HTTP endpoints, and `project brief` makes an AI handoff you can paste into
your preferred assistant. The [Windows guide](WINDOWS.md) covers installation,
the Start menu shortcut, and optional terminal voice.

## What you still need to arrange

SMTP credentials and a verified sender, deployment/database migration, and public-release/signing account setup. Native device/installer testing and hosted platform CI still need to run before a public release. Generic auth/library template limitations remain documented in the blueprint guide. There is no billing system. A terminal prototype now delegates project setup to your installed Codex CLI; see [the assistant testing guide](ASSISTANT.md). Optional local voice input now supports recording, transcript review, and sending to Codex. The macOS menu-bar app supports shortcut activation, local transcription, edit previews and approval, project vocabulary and language selection, activity history, and a health-checked ChurnGuard launcher.

## Repository layout

| Folder | Purpose |
| --- | --- |
| `cli/` | Terminal commands, offline cache, task board, and templates |
| `backend/` | Accounts, task API, and database access |
| `migrations/` | Database upgrade steps |
| `tests/` | Automated checks |
| `scripts/` | Build and verification helpers |
| `docs/` | Guides and verification evidence |
| `deploy/`, `.github/` | Deployment and automation configuration |

## Cleanup

Generated samples were moved intact to `/Users/arpityadav526/Desktop/Flunky-cleanup-backup-2026-11-30/`. Old caches/build output were removed; databases, credentials, editor settings, and existing Python environments were preserved. A moved sample's virtual environment may need recreating because launcher paths can reference its old location.

Production rollout, database migration, and live SMTP/database limiter verification remain pending deployment checks.
