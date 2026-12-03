# Flunky

Manage developer tasks and generate project structures from your terminal.

Flunky provides a Typer/Rich CLI, an optional Textual task board, a FastAPI backend, and templates for ten project stacks. Project generation works locally; task management connects to the API and supports cached reads and queued offline changes.

**Start here:** [Project status in plain English](docs/PROJECT_STATUS.md) · [Complete TXT guide](docs/USER_GUIDE.txt) · [Command reference](docs/COMMANDS.md) · [Launch readiness](docs/LAUNCH_READINESS.md)

![Flunky CLI demo](docs/demos/cli.gif)

## Get an existing project running

Open a terminal in a Python or Node.js project and run:

```sh
flunky project inspect .
flunky project run start . --dry-run
flunky project run start .
flunky project run test .
```

Inspection shows the detected stack, package manager, likely commands, and setup
gaps. It reads project manifests and leaves your files alone. For a project with
both Node and Python, pass `--stack node` or `--stack python`. To check a running
service from another terminal, use `flunky project check http://127.0.0.1:3000/`.

For Node projects, inspection also lists scripts declared in `package.json`,
such as `npm run build` and `npm run preview`, even when no start or test script
is defined. It reports names and command previews without showing script bodies
or running them. With `--json`, the inventory is available as `node_scripts`;
a preview is null when the package manager is unclear or the name needs shell-specific quoting.

Use `flunky project brief .` to get a short setup brief you can paste into your
preferred AI assistant. It includes detected commands and setup notes and leaves
out environment variable values. These commands work without a Flunky account.

## Install on Windows

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if you don't already have it:

```powershell
winget install --id astral-sh.uv --exact
```

Open a new PowerShell window, then install Flunky from GitHub:

```powershell
uv tool install --python 3.13 "flunky @ https://github.com/arpityadav526/Flunky/archive/refs/heads/main.zip"
uv tool update-shell
```

Reopen PowerShell and run `flunky --version`. uv manages Python and installs
Flunky for your user. For a Start menu shortcut, use the
[Windows installer instructions](docs/WINDOWS.md). Windows supports the CLI,
terminal task board, project commands, and optional terminal voice input. The
menu-bar voice app and global shortcut are macOS features.

## Install from this checkout

Requirements: Python 3.11–3.13 and [uv](https://docs.astral.sh/uv/). Run these commands from the repository root:

```sh
uv sync --locked --extra dev --extra test
uv tool install .
flunky --version
flunky --help
```

If Flunky is already installed, update it from this checkout with `uv tool install --force .`. If your shell cannot find `flunky`, run `uv tool update-shell` and open a new terminal. `pipx install .` is an alternative isolated installation method.

Public PyPI publication has not been verified as this release. Install from this checkout until the release is published and its identity confirmed.

## Install with Docker (no host Python required)

Docker Desktop supports macOS and Windows (Linux containers); Linux can use Docker
Engine with the Compose plugin. From this checkout:

```sh
docker run --rm --mount "type=bind,source=.,target=/workspace" -w /workspace python:3.13-slim python scripts/setup_container.py
docker compose --env-file .env.docker up -d --build --wait --wait-timeout 180
```

Open http://localhost:8000/docs. On Linux, add `--user "$(id -u):$(id -g)"` to the
first command. See [container installation](docs/CONTAINERS.md) for containerized
CLI commands, persistent data, upgrades, and Kubernetes installation.

## Generate a project

No backend or account is needed:

New projects go directly onto your Desktop, regardless of your terminal's current folder. Use `--directory .` to create one in the current folder, or `--directory /path/to/folder` to choose another parent folder. `FLUNKY_PROJECTS_DIR` can override the default for scripts.

```sh
flunky init my-app --stack fastapi --yes
flunky init fullstack-app --stack fastapi --type fullstack --addons docker,ci --yes
flunky init preview-app --stack nextjs --dry-run
flunky structure apply existing-project --dry-run
```

Run `flunky init` without arguments for the wizard. The generator adds standard documentation, policies, checks, CI configuration and stack-specific source files. Existing files are preserved. Dependency installation, Git initialization and opening VS Code are opt-in through `--install`, `--git` and `--open`.

| Stacks | Layouts |
| --- | --- |
| Python, Python CLI, FastAPI, data science | `app`, `fullstack`, `monorepo`, `library`, `cli` |
| Next.js, MERN, NestJS, Electron | Same layout options |
| Expo / React Native, Flutter | Same layout options; native setup is separate |

Add-ons: `docker`, `ci`, `database`, `auth`, `linting`, `docs-site`, `testing`, `monorepo`. Tests, linting and CI are included in the baseline. The auth add-on provides integration guidance; it does not enable authentication. See [blueprints](docs/BLUEPRINTS.md) for exact behavior and custom templates.

## Run the task backend

The production backend is live at **https://flunky-api.vercel.app**, backed by Neon Postgres. The installed Mac CLI uses this URL through its `prod` profile. Run `flunky doctor`; no server terminal is needed, and the API does not depend on your Mac staying awake. See [the cloud setup guide](docs/VERCEL_SETUP.txt) for deployment details and limitations. Email verification and password-reset delivery support SMTP; configure your email provider as described in [production configuration](docs/PRODUCTION_SETUP.md).

To use the hosted backend on another machine:

```sh
flunky config profile prod
flunky config set api_url https://flunky-api.vercel.app
flunky doctor
```

For optional local development:

Keep the backend running in one terminal. The following macOS/Linux example uses a separate demo database, preserving an existing `flunky.db`:

```sh
export DATABASE_URL="sqlite+aiosqlite:///./flunky-demo.db"
uv run alembic upgrade head
uv run uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In PowerShell, set the variable with `$env:DATABASE_URL = 'sqlite+aiosqlite:///./flunky-demo.db'`, then run the same migration/server commands. Start from the repository root and use the same database setting on subsequent runs. Read the [migration instructions](docs/BACKEND.md) before upgrading a legacy database.

API reference: [localhost:8000/docs](http://localhost:8000/docs). Health and readiness: `/health` and `/ready`.

In a second terminal:

```sh
flunky config profile local
flunky config set api_url http://localhost:8000
flunky doctor
flunky register
flunky login
flunky add "Fix login bug" -p high -d tomorrow -t backend
flunky list
```

`login` opens browser approval. Use `flunky login --with-password --username NAME` for an interactive password login; scripts can add `--password-stdin` and supply the password through stdin.

Registration usernames must be 3–50 letters, numbers, underscores or hyphens, with no spaces. Passwords must be 8–1024 characters. Invalid input is explained before the CLI sends the registration request.

The Compose alternative runs PostgreSQL 16 and the API with automatic migrations. Follow the [container installation guide](docs/CONTAINERS.md) for Docker and Kubernetes setup.

## Everyday commands

Use the ID returned by `add` or `list` in place of `1`:

```sh
flunky                          # Auth status and task dashboard
flunky today
flunky upcoming
flunky list --completed false --sort due_date
flunky show 1
flunky edit 1 --title "Fix login redirect" --priority high
flunky done 1
flunky undo
flunky rm 1 --yes
flunky sync                      # Replay queued offline changes
flunky show 1 --server            # Inspect the server copy during a conflict
flunky sync --accept-server 1     # Discard this task's queued edits and keep server copy
flunky tui                       # Full-screen board
flunky logout
```

The TUI supports arrow keys, `/` for search, Escape to return to the task list, `d` to complete, `u` to undo, and `q` to quit. Offline-created tasks use negative IDs: for example, `flunky show -- -1`.

Global flags: `--json`, `--quiet`, `--yes`, `--no-color`, `--debug`. Use `COMMAND --help` for options. Piped/CI execution does not prompt. Legacy `task` commands and `init create STACK NAME` remain available; the full command reference includes them.

## Repository layout

```text
Flunky/
├── cli/                         CLI commands, API client and offline storage
│   ├── ui/                      Shared terminal output and prompts
│   ├── blueprints/              Project-generation command flows
│   ├── services/                Scaffold engine and project registry
│   ├── templates/               Bundled, versioned template layers
│   │   ├── _base/               Standards shared by generated projects
│   │   └── <stack>/             manifest.json and named *.j2 source files
│   └── ai/                      Experimental Codex project-launch assistant
├── backend/                     FastAPI application and database models
│   ├── core/                    Configuration, security, mail and logging
│   ├── routers/                 HTTP endpoints
│   ├── services/                Application behavior
│   ├── repositories/            Database queries
│   └── schemas/                 Request and response validation
├── migrations/                  Alembic revisions
├── tests/                       Backend, CLI, security and generator tests
├── scripts/                     Build, docs generation and verification tools
├── packaging/                   Standalone executable launcher
├── docs/                        User guide, operations and release documentation
│   ├── USER_GUIDE.txt           Complete setup and command guide
│   ├── demos/                   CLI GIF and VHS recording source
│   ├── history/                 Archived reports and old tree snapshot
│   ├── performance/             Startup measurement evidence
│   └── verification/            CLI logs and dependency audit evidence
├── .github/                     CI, documentation, security and release workflows
├── pyproject.toml               Package metadata, dependencies and tool settings
├── uv.lock                      Resolved Python dependencies
├── alembic.ini                  Migration configuration
├── compose.yaml                PostgreSQL and API services
├── Dockerfile                   Non-root backend image
└── mkdocs.yml                   Documentation-site configuration
```

Template filenames mirror the files they generate: for example, `cli/templates/fastapi/src/__package_name__/api.py.j2`. Each manifest maps its source files to rendered destinations. Maintain the assets through `scripts/build_template_assets.py`; regeneration preserves the layout.

Local environments, databases, secrets, editor settings, caches, logs and build products are ignored by Git. `.venv/` is the uv development environment. `build/`, `dist/` and `site/` are generated as needed rather than maintained as source. Generated personal/sample projects belong outside this repository. The November 30 cleanup preserved the existing samples in a sibling backup folder; see [project status](docs/PROJECT_STATUS.md).

## Architecture

```mermaid
flowchart LR
  CLI[Typer / Rich / Textual] --> Cache[SQLite cache and outbox]
  CLI --> API[FastAPI /v1]
  API --> Auth[Argon2id and revocable sessions]
  API --> DB[Async SQLAlchemy]
  DB --> SQLite[SQLite for local development]
  DB --> Postgres[PostgreSQL 16]
  CLI --> Templates[Validated Jinja blueprints]
```

Authentication supports rotating refresh tokens, server-side logout and personal access tokens. Credentials prefer the OS keychain, with a warned file fallback. Task storage supports filtering, pagination and soft deletion. Database changes use Alembic migrations.

## Terminal setup

Use a UTF-8 terminal; no special icon font is required. Flunky respects `NO_COLOR` and supports ASCII fallbacks. Set a theme with `flunky config set theme high-contrast` (also `auto`, `dark`, `light`).

Install completion with `flunky completion install zsh`, or choose `bash`, `fish`, `powershell` or `pwsh`. This writes a dedicated completion file and prints activation instructions without changing shell startup files. See the [TXT guide](docs/USER_GUIDE.txt) for shell-specific activation.

## Develop and verify

```sh
uv sync --locked --extra dev --extra test --extra docs
uv run ruff check cli backend tests scripts packaging
uv run ruff format --check cli backend tests scripts packaging
uv run mypy
uv run python -m pytest --cov --cov-fail-under=90
uv run python -m scripts.verify_live
uv run python -m scripts.verify_blueprints
uv run python -m scripts.generate_docs
uv run mkdocs build --strict
uv build
```

The exhaustive blueprint check generates 12,800 combinations. Installed-wheel command verification is available through `scripts/verify_cli_surface.py --cli PATH_TO_FLUNKY`. Run Python scripts as modules from the repository root, for example `uv run python -m scripts.verify_cli_surface --cli .install-check/bin/flunky` after creating that test installation.

## Flunky Voice on macOS

Flunky Voice is a menu-bar assistant for a selected project. Press **Control+A,
then S** to start or stop recording, review the transcript, and send it to
your signed-in Codex. Speech recognition runs locally. The app reads results aloud
and lets you select a macOS speaking voice.

- **Review before applying.** Request an edit preview to see a diff and explicitly
  apply or discard the edits. Flunky rejects the preview if the source has changed.
- **Start ChurnGuard.** Say “Start ChurnGuard” and confirm. Flunky starts the local
  API and dashboard, checks both, and offers a button to open the dashboard.
- **Recognition settings.** Choose English, Hindi, or automatic detection, and
  save a project vocabulary so names and technical terms are easier to recognize.
- **Activity history.** See sent requests, applied filenames, and service activity.
  Flunky stores this activity on your Mac.

Build and install from the checkout with a signed-in Codex CLI and Xcode Command
Line Tools:

```sh
uv run python scripts/install_voice_desktop.py --project "/path/to/project" --login --desktop-shortcut
```

The Codex command sandbox scopes reads to the selected project and basic runtime
files. Desktop Codex requests stay read-only and command internet access stays
off. Use the built-in ChurnGuard launcher when you need to run both local servers.
See the [assistant guide](docs/ASSISTANT.md) for setup, access details, and CLI use.

## Status and release gates

Recorded M7 verification: 625 tests passed on macOS Python 3.10–3.13, 92.50% coverage, 109 real installed-CLI invocations, and 14.4 ms mean warm help startup on Apple M3. PostgreSQL/Docker and a local arm64 standalone build were also exercised. See [verification evidence](docs/VERIFICATION.md) for the scope of each run and subsequent cleanup checks.

Public launch still needs hosted Windows/Linux/Intel CLI validation, publishing and signing setup, production SMTP configuration and database migration, and hosted validation of the updated mobile template. The current local mobile audit reports zero advisories. Native packaging and some library-specific work remain project responsibilities. There is no billing system. The macOS Codex voice assistant is available in the source checkout. The [launch report](docs/LAUNCH_READINESS.md) documents the limitations rather than claiming those gates have passed.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Release procedure](docs/RELEASING.md) · [MIT license](LICENSE)
