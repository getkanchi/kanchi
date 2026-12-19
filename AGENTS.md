# AGENTS.md

Kanchi monitors Celery: a FastAPI backend (`agent/`) consumes Celery events from the broker,
stores them with SQLAlchemy and pushes them to the browser over a WebSocket; a Nuxt 4 SPA
(`frontend/`) is the UI. In production one process serves the API, `/ws` and the built UI at `/ui/`.

Frontend conventions and commands are in [`frontend/AGENTS.md`](frontend/AGENTS.md).

## How to verify a change

Run these from the repository root before you commit. Times are for a warm machine.

| What changed | Command | Time |
|---|---|---|
| Anything | `make check` (ruff check, ruff format --check, frontend lint and typecheck, generated API types current) | ~40 s |
| Anything | `make test` (backend pytest, frontend unit tests) | ~15 s |
| Backend only | `make test-backend` and `make check-backend` | ~5 s |
| A single backend test | `cd agent && .venv/bin/pytest tests/unit/test_retry_chain.py -k chain` | ~2 s |
| UI behaviour | `make e2e` (Playwright against a mocked API, starts its own dev server, no Docker) | ~1 min |
| Ingest, auth, anything end to end | `make test-e2e` (real Redis, worker, backend and UI; needs Docker or a local `redis-server`) | ~1–3 min |
| Migrations or SQL | `scripts/ci/smoke-database.sh "sqlite:////tmp/k.db"`, and the same with a PostgreSQL and a MySQL URL if you have them | ~10 s each |
| SQL in a service, models, migrations | `cd agent && KANCHI_TEST_DATABASE_URL=postgresql+psycopg://... .venv/bin/pytest` (or `mysql+pymysql://...`) runs the whole backend suite on that database: the unit tests instead of in-memory SQLite, and the migration, drift and API integration tests instead of their own SQLite files. Use an empty scratch database; the tests drop every table in it | ~30–90 s |
| A migration on a database with data | `agent/.venv/bin/python scripts/ci/upgrade-path.py URL --events 20000` builds the schema `main` ships, fills every table, upgrades with timings, checks rows and timestamp instants, downgrades and upgrades again. Empty database, or `--reset` | ~5–60 s |
| Types (informational) | `cd agent && .venv/bin/mypy .` | ~5 s |

- `make` uses `agent/.venv` when it exists, otherwise `poetry run`.
- **mypy does not gate anything yet.** Baseline: **131 errors in 40 files** (1 December 2026).
  The models are typed (`Mapped[...]`), so most of what remains is real: nullable columns used
  without a `None` check, and untyped helpers. Do not add new errors in code you touch.
- CI (`.github/workflows/ci.yml`) runs the backend checks on Python 3.11 and 3.12, the frontend
  checks, migrations plus a boot on SQLite, PostgreSQL (psycopg2 and psycopg 3) and MySQL
  (PyMySQL), a Docker build when Docker inputs change, and `make test-e2e` on pushes to `main`.
- To see a change in the running app, use `make local` (below) and open `http://127.0.0.1:13000/ui/`.

## Setup

Python 3.11+ (3.12 recommended, see `.python-version`) and Node 26 (`.nvmrc`).

```bash
# Backend, with uv (no Poetry needed)
cd agent
uv venv --python 3.12 .venv
uvx --from poetry==2.1.3 --with poetry-plugin-export==1.9.0 poetry export --with dev --extras db-postgres --extras db-mysql --without-hashes -o /tmp/kanchi-req.txt
uv pip sync --python .venv/bin/python /tmp/kanchi-req.txt

# Backend, with Poetry (uses agent/.venv if it exists)
cd agent && poetry install --extras "db-postgres db-mysql"

# Frontend
cd frontend && npm ci
```

Dependencies are locked in `agent/poetry.lock` (written by Poetry 2.1.3) and
`frontend/package-lock.json`. Change them with Poetry and npm, never by hand.

## Run

| Command | What you get |
|---|---|
| `make local` | Isolated sandbox: Redis in Docker, a Celery worker, backend and frontend with hot reload, a local OAuth provider, sample tasks. UI `http://127.0.0.1:13000/ui/`, API port 18765, data and logs in `.local/dev/`. Needs uv, Node, and Redis from Docker or a local `redis-server` (used when Docker is not installed, or when `KANCHI_LOCAL_REDIS_SERVER` names the binary). |
| `make local-tasks` | Submit more sample tasks to the running sandbox. |
| `make dev` | Backend and frontend with hot reload against your own broker (`CELERY_BROKER_URL`). UI `http://127.0.0.1:3000/ui/`, API `:8765`. Override with `API_PORT=` and `UI_PORT=`. Uses `agent/kanchi.db` unless you set `DATABASE_URL`. |
| `make backend` / `make frontend` | One half of `make dev`. |
| `make build-ui` | Build the SPA into `agent/ui/`, which the backend serves at `/ui/`. |
| `cd agent && .venv/bin/python app.py` | The production entry point (no reload). It reads only environment variables, no flags. |

When you run the app yourself, set a scratch `DATABASE_URL` and non-default ports.
The backend starts without a reachable broker: the monitor thread keeps retrying and the API answers.

Endpoints: API `/api/*`, health `/api/health`, WebSocket `/ws`, UI `/ui/`, OpenAPI `/docs`,
Prometheus `/metrics`.

## Repository map

```
agent/                     backend (a flat set of modules, not a package; pytest and alembic run from here)
  app.py                   create_app(), lifespan startup, /api/health; `python app.py` starts uvicorn
  main.py                  legacy entry point; its --broker/--host/--port flags do not reach the app
  config.py                Config dataclass, every environment variable (table below)
  database.py              SQLAlchemy models (typed Mapped style) and DatabaseManager
  models.py                Pydantic models for the API and events
  monitor.py               CeleryEventMonitor: event receiver thread with reconnects; hands events
                           to the ingest pipeline
  queue_monitor.py         polls queue depth from the broker and asks workers for their queues
                           (ingesting process only); services/broker_queues.py says what depth
                           means on Redis and RabbitMQ, services/queue_health.py when a queue
                           needs attention
  ingest_pipeline.py       bounded queue and the one writer thread (batches, backpressure, retries)
  ingest_supervisor.py     starts and stops ingest; the leader lock (one ingesting process)
  ingest_rules.py          event time (Celery's clock) and state precedence
  event_handler.py         process_batch: one transaction per batch, then broadcasts and workflows
  connection_manager.py    WebSocket clients and broadcasting
  worker_health_monitor.py marks workers offline
  api/                     one router factory per resource: create_router(app_state)
  services/                business logic; workflow_engine.py and workflow_executor.py run automations;
                           ingest_service.py writes a batch of events (services on that path do
                           not commit)
  security/                auth manager, tokens, auth dependencies, security headers and CSP,
                           CORS/WebSocket origins, login rate limit, start-up exposure warnings
  alembic/versions/        migrations (run automatically at startup)
  tests/unit/              service-level tests on in-memory SQLite (create_all)
  tests/integration/       HTTP through create_app() and alembic upgrade head on a temp SQLite file
  seed_database.py         demo data (`make seed`)
frontend/                  Nuxt 4 SPA; see frontend/AGENTS.md
scripts/local.py           the sandbox behind make local / make test-e2e (scripts/local/ holds its parts)
scripts/ci/                scripts CI runs, usable locally
scripts/test-celery-app/   heavier RabbitMQ + Redis + 3 workers load generator (its own Makefile)
k8s-manifests/             example Kubernetes manifests
ruff.toml                  lint and format settings for all Python in the repo
```

## Backend facts that matter when you change code

- **SQLAlchemy is synchronous** (`create_engine`, `Session`). Most routes are plain `def` functions
  that FastAPI runs in a thread pool. SQLite uses `NullPool`, a new connection per session.
- **Three databases must keep working:** SQLite (default), PostgreSQL and MySQL. Avoid
  dialect-specific SQL, or branch on the dialect for all three. Every schema change needs an Alembic
  migration in the same commit as the model change: `tests/integration/test_migrations.py` migrates
  a fresh database and fails on any difference from the models (types, nullability, server
  defaults, indexes, constraints), and `alembic check` reports none. It runs on SQLite, and CI
  runs it on PostgreSQL and MySQL too. Alembic does not compare a MySQL `DATETIME`'s precision
  or a collation only one side names; `tests/integration/test_timestamp_storage.py` and
  `tests/integration/test_identifier_collation.py` check those.
- **Use the column types in `database.py`, not the plain ones:** `UTCDateTime()` for timestamps
  (`DATETIME(6)` on MySQL, whose `DATETIME` rounds to the second), `LONG_TEXT` for text
  (`MEDIUMTEXT` on MySQL, whose `TEXT` holds 64 KB), `DOUBLE_FLOAT` for floats (MySQL's `FLOAT` is
  single precision), and `CurrentTimestamp()` as a timestamp server default. Create engines with
  `create_database_engine()`: it pins PostgreSQL and MySQL sessions to UTC and writes JSON
  without escaping non-ASCII text.
- **Identifiers are `exact_string(n)`, text for people is `String(n)` or `LONG_TEXT`.** MySQL's
  default collation compares case- and accent-insensitively (`'Foo' = 'foo'`); SQLite and
  PostgreSQL do not. `exact_string` gives MySQL a binary collation (`utf8mb4_0900_bin`), so task
  ids and names, hosts, queues, states, keys and foreign keys compare exactly everywhere. Use
  `ilike` to search; plain `like` is case-insensitive only on SQLite. An insert that may meet a
  row the database already holds uses `insert_ignoring_duplicates()`.
- **Configuration is read when `config` is first imported.** Most `Config` fields are frozen at
  import; `Config.from_env()` does not re-read them. In tests, construct `Config(...)` explicitly
  (see `tests/integration/test_api_smoke.py`), and run migrations in a subprocess with
  `DATABASE_URL` set (see `tests/integration/conftest.py`): `alembic/env.py` ignores the URL it is
  given and uses `Config`, so an in-process run would migrate the default `agent/kanchi.db`.
- **Global state:** `app.app_state` holds the database manager, monitor, connection manager and
  workflow engine; routers read it at request time. Each router defines its own `get_db` inside
  `create_router`, so `app.dependency_overrides` cannot replace it; set `app_state` attributes instead.
- **TestClient without `with`** skips the lifespan, so no monitor or scheduler threads start.
- Never edit `agent/kanchi.db` (a developer's local database) or anything under `.local/`.

## Migrations

```bash
cd agent
DATABASE_URL=sqlite:////tmp/scratch.db .venv/bin/alembic upgrade head
DATABASE_URL=sqlite:////tmp/scratch.db .venv/bin/alembic revision --autogenerate -m "add x"
.venv/bin/alembic current
```

Then run `scripts/ci/smoke-database.sh` on a fresh database (PostgreSQL and MySQL too if you can),
and `scripts/ci/upgrade-path.py` for a migration that rewrites a table: it reports how long each
migration takes on a filled database. Every start runs the migrations under a lock (a PostgreSQL
advisory lock, MySQL `GET_LOCK`, a `<file>.migration-lock` file lock on SQLite), so concurrent
starts wait for each other.

## API types for the frontend

After changing a route or response model, regenerate the frontend types:
`cd frontend && npm run generate:api`. It builds the schema from `create_app()` in `agent/.venv`
(or Poetry), so no server is needed. `npm run check:api` fails when the committed types are out of
date. Never edit `frontend/app/src/types/` by hand.

## Environment variables (agent/config.py)

| Variable | Default | Meaning |
|---|---|---|
| `CELERY_BROKER_URL` | `amqp://guest:guest@localhost:5672//` | Broker the monitor reads events from (RabbitMQ or Redis). |
| `DATABASE_URL` | `sqlite:///kanchi.db` (relative to the working directory) | `sqlite:///path`, `postgresql://` (psycopg2), `postgresql+psycopg://` (psycopg 3) or `mysql+pymysql://`. A URL whose driver is missing or async (`mysql://`, `mysql+aiomysql://`) stops `python app.py` with one line naming these (`database.check_database_url`). |
| `WS_HOST` | `localhost` | Bind address of `python app.py` (the image sets `0.0.0.0`). |
| `WS_PORT` | `8765` | Port of `python app.py`. |
| `DEVELOPMENT_MODE` | `false` | `true`/`1`/`yes`: truncate and write backend and frontend logs to `LOG_FILE`; enables `POST /api/logs/frontend`. |
| `LOG_LEVEL` | `INFO` | Python log level, in any case (`debug`, `INFO`); an unknown level is `INFO`. |
| `LOG_FILE` | `kanchi.log` | Unified log file in development mode, relative to the working directory. |
| `FRONTEND_DIST_DIR` | `agent/ui` | Built SPA served at `/ui/`; skipped if the directory is missing. |
| `NUXT_PUBLIC_API_URL` | empty (same origin) | API base URL injected into the served UI. |
| `NUXT_PUBLIC_WS_URL` | `/ws` | WebSocket URL injected into the served UI. |
| `NUXT_PUBLIC_FRONTEND_URL` | `/ui` | UI base URL injected into the served UI. |
| `KANCHI_ROOT_PATH` | empty | Public path prefix behind a reverse proxy, e.g. `/kanchi`; becomes the ASGI root path. |
| `ASGI_ROOT_PATH` | empty | Root path used when `KANCHI_ROOT_PATH` is empty. |
| `NUXT_PUBLIC_URL_PREFIX` | empty | Legacy public prefix for UI assets; root path when the two above are empty. |
| `ALLOWED_ORIGINS` | empty, meaning every origin | Comma-separated origins allowed to call the API from a browser (CORS). |
| `ALLOWED_HOSTS` | empty, meaning no host check | Comma-separated `Host` header allow-list. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1,::1` | Proxies (addresses, networks or `*`) whose `X-Forwarded-For` and `X-Forwarded-Proto` Uvicorn believes; the client address then counts for sign-in limits. Through an untrusted proxy the per-address sign-in limit is skipped and a warning names this setting. |
| `CORS_ALLOW_CREDENTIALS` | `true` | CORS `allow_credentials`. |
| `AUTH_ENABLED` | `false` | Require sign-in for the API, WebSocket and API docs. Off on a non-loopback `WS_HOST` logs a start-up warning. |
| `AUTH_BASIC_ENABLED` | `false` | Username and password sign-in. |
| `BASIC_AUTH_USERNAME` | unset | Basic auth user. |
| `BASIC_AUTH_PASSWORD_HASH` | unset | `pbkdf2_sha256$<iterations>$<salt>$<base64 hash>` ([Access](https://kanchi.io/docs/access/#basic-sign-in) shows how to make one). |
| `BASIC_AUTH_PASSWORD` | unset | Plain-text password; local testing only. |
| `AUTH_GOOGLE_ENABLED` / `AUTH_GITHUB_ENABLED` | `false` | OAuth providers. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | unset | Google OAuth app. |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | unset | GitHub OAuth app. |
| `GOOGLE_OAUTH_SCOPES` | `openid,email,profile` | Requested Google scopes. |
| `GITHUB_OAUTH_SCOPES` | `read:user,user:email` | Requested GitHub scopes. |
| `OAUTH_REDIRECT_BASE_URL` | unset (OAuth fails without it) | Public base URL; callbacks go to `<base>/api/auth/oauth/<provider>/callback`. |
| `OAUTH_STATE_TTL_MINUTES` | `5` | Lifetime of the signed OAuth state. |
| `ALLOWED_EMAIL_PATTERNS` | empty, meaning every verified account may sign in (start-up warns) | Comma-separated `fnmatch` patterns for verified OAuth emails, e.g. `*@example.com`. |
| `SESSION_SECRET_KEY` | random per process when unset, empty or `change-me` | Signing secret; set it, or every restart signs everyone out. |
| `TOKEN_SECRET_KEY` | `SESSION_SECRET_KEY` | Token signing secret. |
| `ACCESS_TOKEN_LIFETIME_MINUTES` | `30` | Access token lifetime. |
| `REFRESH_TOKEN_LIFETIME_HOURS` | `24` | Refresh token lifetime. |
| `SESSION_MAX_LIFETIME_HOURS` | `168` | Absolute session lifetime from sign-in; refreshing cannot extend it. |
| `METRICS_AUTH_TOKEN` | unset, meaning `/metrics` is public | When set, `/metrics` requires `Authorization: Bearer <token>`. |
| `KANCHI_PUBLIC_URL` | unset, then `OAUTH_REDIRECT_BASE_URL` | URL users open Kanchi at, without `/ui` (e.g. `https://ops.example.com/kanchi`); workflow messages link to `<url>/ui/tasks/<id>` (the path is `NUXT_PUBLIC_FRONTEND_URL`; when that is an absolute URL, links start with it instead). No link when neither is set. Read when a workflow runs. |
| `TASK_ACTION_MAX_SELECTION` | `100` | Most tasks one bulk action may select. |
| `MAX_WS_CLIENTS` | `100` | Most WebSocket connections; more are closed with code 1013. |
| `WS_BATCH_INTERVAL_MS` | `100` | How long messages for a protocol 2 WebSocket client are collected into one frame (`docs/websocket-protocol.md`). |
| `WS_CLIENT_QUEUE_SIZE` | `2000` | Messages that may wait for one WebSocket client; beyond that they are coalesced, then dropped with a resync. |
| `WS_SEND_TIMEOUT_SECONDS` | `10` | A WebSocket send slower than this closes that client with code 4408. |
| `EVENT_BUFFER_SIZE` | `1000` | Read but not used. |
| `KANCHI_INGEST_QUEUE_SIZE` | `10000` | Events held between the broker receiver and the database writer. |
| `KANCHI_INGEST_BATCH_SIZE` | `500` | Most events written per transaction. |
| `KANCHI_INGEST_BATCH_WAIT_MS` | `200` | Longest wait for a batch to fill before it is written. |
| `KANCHI_INGEST_WHEN_FULL` | `block` | `block`: a full queue stops reading from the broker (events wait there); `drop`: drop and count. |
| `KANCHI_INGEST_MAX_BLOCK_SECONDS` | RabbitMQ: the queue TTL; others: `2` | After waiting this long for room the receiver drops (and counts) events until there is room. Redis closes a pub/sub subscriber that falls a few MB behind, losing events uncounted. |
| `KANCHI_EVENT_QUEUE_TTL_SECONDS` | `300` | Message TTL of Kanchi's event queue on the broker (Celery's default is 5). RabbitMQ only. |
| `KANCHI_EVENT_QUEUE_EXPIRES_SECONDS` | `3600` | RabbitMQ: Kanchi's event queue gets a stable name (from the installation ID stored in the database, and the database URL) and survives disconnects for this long, so a reconnect or restart resumes it. `0`: a new auto-delete queue per connection. |
| `KANCHI_EVENT_QUEUE_NAME` | unset | RabbitMQ: name Kanchi's event queue `celeryev.<name>` instead. Only needed when two installations on one broker share a copied database reached by the same URL (they would split the events). |
| `KANCHI_EVENT_CLOCK_SKEW_SECONDS` | `300` | An event stamped further ahead of Kanchi's clock (or over a day behind) gets Kanchi's receive time instead. |
| `KANCHI_HEALTH_MAX_LAG_SECONDS` | `60` | `/api/health` reports `degraded` when events wait longer than this to be written. |
| `KANCHI_QUEUES` | empty | Comma-separated queues to watch even when no worker consumes them and nothing is sent to them. Other queues are found from workers, `task-sent` events and (Redis) the broker. |
| `KANCHI_QUEUE_POLL_SECONDS` | `10` | How often the ingesting process reads queue depth from the broker. `0` turns queue polling off. Another process (no ingest lock) does not poll and says so. |
| `KANCHI_QUEUE_INSPECT_SECONDS` | `300` | How often each worker is asked which queues it consumes (also when it comes online); on Redis also how often the broker's queue list is read. |
| `KANCHI_QUEUE_INSPECT_TIMEOUT_SECONDS` | `2` | How long Kanchi waits for workers to answer a remote-control query. |
| `KANCHI_QUEUE_MAX` | `200` | Most queues tracked; further queue names are counted (`untracked_queues`) and ignored. `KANCHI_QUEUES` always fit. |
| `KANCHI_QUEUE_METRICS_MAX_SERIES` | `100` | Most queues with Prometheus series; the rest get none and are counted in `kanchi_queue_series_dropped`. |
| `KANCHI_QUEUE_HISTORY_MINUTES` | `30` | Depth history kept in memory per queue. |

Frontend build-time variables (`NUXT_APP_BASE_URL`, `NUXT_PUBLIC_KANCHI_VERSION`) and the
sandbox's `KANCHI_LOCAL_*` variables are described in `frontend/AGENTS.md` and `scripts/local.py`.

## Conventions

- Python: `ruff check` and `ruff format` with the root `ruff.toml` (100 columns, Python 3.11 syntax).
  The two ignored rules and their reasons are in that file.
- Commits: small, one concern each, Conventional Commits subjects (`fix(search): ...`,
  `feat(...)`, `test(...)`, `docs(...)`); the body says why.
- Add or update a test with every behaviour change; prefer the integration tests' pattern for routes.
