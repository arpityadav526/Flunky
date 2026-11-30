# Production services

SMTP delivery and database-backed shared request protection are implemented. Configure them in the hosting provider's environment settings; do not commit credentials.

## Email

Set `SMTP_HOST`, `SMTP_PORT` (587), `SMTP_FROM`, `SMTP_USERNAME`, and `SMTP_PASSWORD`. Set `SMTP_TLS=starttls` for port 587 or `SMTP_TLS=ssl` for implicit TLS (typically port 465). Both modes verify TLS certificates. Set `MAIL_DELIVERY_ENABLED=true` when ready. Account emails contain the one-use token needed by the existing CLI verification/reset commands.

Production startup rejects enabled delivery without an SMTP host/sender. To run without account email, explicitly set `MAIL_DELIVERY_ENABLED=false`. Development without SMTP retains the private local mailbox. Delivery errors return a generic 503 without exposing credentials. SMTP runs outside the async request thread. Live delivery requires a provider account and verified sender; tests do not send external emails.

## Shared request limits

PostgreSQL deployments automatically store request counts and login lockouts in the existing database, using `DATABASE_URL`. No extra service, URL, or subscription is required. The limiter adds database traffic; normal database capacity/billing limits still apply.

Run `uv run alembic upgrade head` (revision `0006`) before starting the updated API. It creates an indexed `rate_limits` table. Keys are hashed, updates use row locks, and each limiter operation commits independently so failed login transactions cannot erase attempts. Multiple API processes/instances connected to the same database share limits. Database errors return 503 instead of bypassing protection.

Expired keys reset on access. Approximately one in 100 limiter operations also removes up to 100 expired keys in a separate transaction, skipping busy PostgreSQL rows. Local SQLite development keeps the existing in-memory limiter. Compose and Kubernetes reuse their existing PostgreSQL service. Remove any old `REDIS_URL` setting; it is no longer used.

## Offline sync

An operating-system file lock now permits one sync process per API/account cache on a machine. A second sync exits with an explanatory error; locks release when processes exit. Tasks now carry a version counter. The updated CLI sends the version it last read when updating, deleting, or restoring a task. A stale edit returns HTTP 409 without changing the server copy. Sync stops and preserves the pending queue.

Inspect the two copies with `flunky show 42` (local while edits are queued) and `flunky show 42 --server` (server, including soft-deleted tasks). Then choose:

- `flunky sync --accept-server 42`: discard pending changes/history for that task, keep the server copy, then continue syncing.
- `flunky sync --retry-local 42`: explicitly rebase queued operations onto the current server version and retry. A further concurrent edit can still stop sync. This is an explicit overwrite decision; review both copies first.

Older queues without a recorded base version require the same explicit decision. A lost mutation response can also stop replay conservatively; review the server copy before resolving. Soft-deleted tasks can be accepted from the server; restoring them requires the restore/undo flow rather than an ordinary update.

Before starting the updated backend, run `uv run alembic upgrade head` against its database (revision `0006`). Existing tasks start at version 1. Back up production data before migration and deploy the backend before the updated CLI. Today's verification used disposable databases only.

Legacy API callers may omit `expected_version` for compatibility; full stale-read protection requires version-aware clients. PUT accepts `expected_version` in JSON; DELETE and restore accept it as a query parameter. Bulk operations still express unconditional complete/delete intent, but ORM version checks reject simultaneous writes during their transaction.

## Release

Run the existing CI matrix and installed-wheel checks before publication. Signing and PyPI publishing still require maintainer credentials and service configuration. Publication and production deployment require separate verification.
