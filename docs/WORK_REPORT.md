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
