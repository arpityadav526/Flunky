# Work report — November 30, 2026

## Completed locally

- SMTP delivery with TLS, authentication, timeouts, safe errors, production configuration checks, and background thread execution.
- Shared request limits/login lockouts stored in the existing PostgreSQL database, with hashed keys, row locking, incremental expiry cleanup, and fail-closed outage behavior. No Redis service or dependency remains.
- A file lock prevents concurrent sync processes sharing an account cache.
- Versioned tasks detect stale updates/deletes/restores across devices. Conflicts return 409, preserve pending edits, and stop replay. Users can inspect the server copy with `show --server`, then explicitly accept it or retry their queued edits.
- Migration `0005` gives existing tasks version 1; migration/readiness tests use the new schema. Production data was not touched.
- React Native template uses a scoped `@expo/fingerprint` minimatch 11.0.9 override. Expo stays on its current major version. Updated both the template and its asset-generation script.
- Refreshed dependency lockfile and pinned uv 0.9.21 across documentation, test, and release workflows.
- Regenerated CLI help/command reference and updated project status/setup documentation.

## Verification

- Full suite: **663 tests passed**, five PostgreSQL-only cases skipped locally, three snapshots, **93.12% coverage**. One existing upstream test-client deprecation warning.
- Wheel and source archive built successfully in `/tmp/flunky-db-limits-build/`.
- Ruff lint/format and mypy (49 modules) passed; `uv lock --check` passed.
- A fresh Python 3.12 environment completed the docs workflow's locked dependency sync, command-reference generation, and strict MkDocs build.
- The failed [hosted documentation run](https://github.com/arpityadav526/Flunky/actions/runs/43539306248) rejected a stale lockfile during dependency setup, before docs generation. It used a different unpinned uv version; CI now uses the locally verified version with the refreshed lockfile. A later hosted run reached reference generation and exposed ANSI/dimension differences from CI environment variables; the generator now normalizes terminal settings. Local normal and forced-color outputs match.
- Generated React Native project: fresh npm install, tests, lint, TypeScript build, and Expo fingerprint generation passed. Fresh npm audit: **zero advisories**, saved in `verification/expo-audit.json`. Native app/device behavior was not exercised.
- All 1,280 React Native stack/layout/add-on generation combinations passed.
- Isolated live server/real CLI smoke passed account login, task lifecycle, logout, and token revocation.
- Conflict regressions cover stale update/delete/restore, simultaneous database sessions, queue preservation, explicit resolution, version chaining, old unversioned queues, request transmission, server inspection, and delete/undo replay.
- SMTP uses a simulated server in tests. Database limiter tests cover shared instances, concurrent requests, lockout recovery, expiry/cleanup, failure-transaction durability, API integration, and outage handling. A dedicated PostgreSQL 16 CI service runs the PostgreSQL cases; local database tests use isolated SQLite files because Docker is unavailable. Live SMTP integration remains to be verified.

## Before deployment

Back up the database, run `alembic upgrade head` (revision `0006`), deploy the backend, then update clients. Configure SMTP provider credentials and a verified sender; the limiter reuses `DATABASE_URL`. See [production setup](PRODUCTION_SETUP.md).

Version-aware clients get stale-read protection; legacy API callers can omit expected versions for compatibility. Bulk operations express unconditional intent. A lost mutation response may conservatively stop replay; inspect both copies before choosing a resolution. Generic template auth/native/library limitations remain documented.

Publishing, signing, native validation, hosted platform CI, real SMTP/database limiter integration, and production rollout still depend on external services/infrastructure. Docker engine is unavailable here; its configuration parsed successfully, but containers/Kubernetes were not started.

Production rollout, database migration, and live SMTP/database limiter verification remain separate deployment steps. A responding health endpoint alone does not verify those steps.

## CI repair follow-up

- Windows failures were three terminal snapshots: Rich selected legacy borders instead of the recorded modern borders. Snapshot tests now explicitly select modern capabilities; normal Windows rendering remains adaptive.
- Updated certifi, dnspython, filelock, opentelemetry-api, and virtualenv to patched releases and recorded minimum safe versions. Fresh locked dev environment audit reports no known vulnerabilities; evidence: `verification/python-audit.json`.
- Minimum Flunky Python version is now 3.11 because patched dependencies require it; Python 3.10 reached upstream end of life on October 1, 2026. Installation guides and the CI matrix match this requirement. Generated Python starters retain their separate requirements.
- Flutter starter imports standalone `material_ui` and declares the matching SDK minimums. Analyzer warnings are not suppressed.
- Blueprint jobs no longer cancel sibling stacks after a single failure. Branch CI concurrency cancels superseded runs.
- Local validation: 664 passed, five PostgreSQL-only cases skipped, three snapshots, 93.05% coverage; Ruff/mypy, strict docs build, and 1,280 Flutter generation combinations passed. Windows execution and actual Flutter analyze/widget tests are verified by hosted CI rather than claimed as local checks.

- Hosted audit and Flutter analyzer/widget checks passed on the CI repair commit. Windows passed unit tests, then exposed a subprocess decoding issue in installed-CLI verification; the verification script now explicitly exchanges UTF-8 instead of using Windows-1252.
- Added a subprocess regression test for command-reference generation under GitHub Actions/forced-color/narrow-terminal variables. The generator explicitly fixes Typer's terminal mode/width, and both environments produce identical, ANSI-free documentation.
- After the UTF-8 reader fix, all 109 real CLI subprocess invocations passed locally, including help for every command, all ten starters, offline replay, and device login.
- Hosted Windows runs completed all 109 CLI invocations, then detected an unclosed device-flow polling SQLite connection during temporary-directory cleanup. The polling connection now closes explicitly on every iteration, including error paths, so Windows can remove the database.
