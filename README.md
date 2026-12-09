# Kanchi

Kanchi is a real-time Celery task monitoring (and management) system with an enjoyable user interface. It provides insights into task execution, worker health, and task statistics.

## Features

- Real-time task monitoring via WebSocket
- Task filtering and searching (date range, status, name, worker, full-text)
- Task retry tracking and orphan detection
- Daily task statistics and history
- Worker health monitoring
- Auto-migrations with Alembic

## Screenshots

![Dashboard overview](.github/images/dashboard-overview.png)
![Failed tasks table](.github/images/failed-tasks-table.png)
![Task detail panel](.github/images/task-detail-panel.png)
![Workflow automation](.github/images/workflow-automation.png)
![Task retry chain](.github/images/task-retry-chain.png)
![Retry task modal](.github/images/retry-task-modal.png)

## Backend-hosted UI

The Docker image serves the generated Nuxt UI from FastAPI at `/ui`. The backend
serves the UI, API, and WebSocket endpoint from the same process. API,
WebSocket, frontend, and public-prefix URLs are injected into the generated UI at
request time, so they can be changed without rebuilding the Nuxt assets.

Defaults use same-origin relative paths:

```bash
export NUXT_PUBLIC_API_URL=
export NUXT_PUBLIC_WS_URL=/ws
export NUXT_PUBLIC_FRONTEND_URL=/ui
```

For reverse proxies that expose Kanchi below a path prefix, set
`KANCHI_ROOT_PATH` to the public prefix:

```bash
export KANCHI_ROOT_PATH=/kanchi
```

With the defaults above, that makes the frontend use `/kanchi/api/...`,
`/kanchi/ws`, and `/kanchi/ui/...`, generated assets use
`/kanchi/ui/_nuxt/...`, and FastAPI treats `/kanchi` as the ASGI root path.
The proxy may pass the prefix on (`/kanchi/api/...`) or strip it (`/api/...`); Kanchi
answers both.
`NUXT_PUBLIC_URL_PREFIX` is still supported for existing deployments and also
configures the root path when `KANCHI_ROOT_PATH` is not set.

## Quick Start (Docker Compose)

Run Kanchi using pre-built images from Docker Hub. No repository cloning required—just set a few environment variables and start the container. The container runs one FastAPI process and serves the generated UI at `/ui`.

### Prerequisites

- Docker Engine + Docker Compose plug-in installed on your host. Follow the [official Docker installation guide](https://docs.docker.com/engine/install/) for your OS.
- Running Celery broker (RabbitMQ or Redis) instance (and optionally PostgreSQL) reachable from the host.

1. **Create a docker-compose.yaml file**

   Create a new directory and save the following as `docker-compose.yaml`:

   ```yaml
   services:
     kanchi:
       image: getkanchi/kanchi:latest
       container_name: kanchi
       # Reachable from other machines too; see "Authentication" before running it on a network.
       ports:
         - "8765:8765"
         - "3000:8765"
       environment:
         # Required: Your Celery broker connection string
         CELERY_BROKER_URL: ${CELERY_BROKER_URL}

         # Optional: Database (defaults to SQLite)
         DATABASE_URL: ${DATABASE_URL:-sqlite:////data/kanchi.db}

         # Optional: Logging and development
         LOG_LEVEL: ${LOG_LEVEL:-INFO}
         DEVELOPMENT_MODE: ${DEVELOPMENT_MODE:-false}
         NUXT_PUBLIC_API_URL: ${NUXT_PUBLIC_API_URL:-}
         NUXT_PUBLIC_WS_URL: ${NUXT_PUBLIC_WS_URL:-/ws}
         NUXT_PUBLIC_FRONTEND_URL: ${NUXT_PUBLIC_FRONTEND_URL:-/ui}
         KANCHI_ROOT_PATH: ${KANCHI_ROOT_PATH:-}
         NUXT_PUBLIC_URL_PREFIX: ${NUXT_PUBLIC_URL_PREFIX:-}

         # Optional: Authentication (disabled by default)
         AUTH_ENABLED: ${AUTH_ENABLED:-false}

         # Optional: Basic HTTP authentication
         AUTH_BASIC_ENABLED: ${AUTH_BASIC_ENABLED:-false}
         BASIC_AUTH_USERNAME: ${BASIC_AUTH_USERNAME}
         BASIC_AUTH_PASSWORD_HASH: ${BASIC_AUTH_PASSWORD_HASH}

         # Optional: OAuth providers
         AUTH_GOOGLE_ENABLED: ${AUTH_GOOGLE_ENABLED:-false}
         GOOGLE_CLIENT_ID: ${GOOGLE_CLIENT_ID}
         GOOGLE_CLIENT_SECRET: ${GOOGLE_CLIENT_SECRET}
         AUTH_GITHUB_ENABLED: ${AUTH_GITHUB_ENABLED:-false}
         GITHUB_CLIENT_ID: ${GITHUB_CLIENT_ID}
         GITHUB_CLIENT_SECRET: ${GITHUB_CLIENT_SECRET}
         OAUTH_REDIRECT_BASE_URL: ${OAUTH_REDIRECT_BASE_URL}

         # Optional: Email restrictions for OAuth
         ALLOWED_EMAIL_PATTERNS: ${ALLOWED_EMAIL_PATTERNS}

         # Optional: CORS and host controls
         ALLOWED_ORIGINS: ${ALLOWED_ORIGINS}
         ALLOWED_HOSTS: ${ALLOWED_HOSTS}

         # Optional: Security tokens (generate with: openssl rand -hex 32)
         SESSION_SECRET_KEY: ${SESSION_SECRET_KEY}
         TOKEN_SECRET_KEY: ${TOKEN_SECRET_KEY}
       volumes:
         - kanchi-data:/data
       restart: unless-stopped
       healthcheck:
         test:
           [
             "CMD",
             "python",
             "-c",
             "import urllib.request; urllib.request.urlopen('http://localhost:8765/api/health').read()",
           ]
         interval: 30s
         timeout: 10s
         retries: 3
         start_period: 40s

   volumes:
     kanchi-data:
   ```

2. **Set required environment values**

   At minimum, export `CELERY_BROKER_URL` or place it in a `.env` file alongside `docker-compose.yaml`. Example:

   ```bash
   # For RabbitMQ:
   export CELERY_BROKER_URL=amqp://user:pass@rabbitmq-host:5672//

   # For Redis:
   export CELERY_BROKER_URL=redis://localhost:6379/0
   ```

   Optional overrides (see docker-compose.yaml for all available options):

   ```bash
   export DATABASE_URL=postgresql://user:pass@postgres-host:5432/kanchi
   export LOG_LEVEL=INFO
   export DEVELOPMENT_MODE=false
   export NUXT_PUBLIC_API_URL=
   export NUXT_PUBLIC_WS_URL=/ws
   export NUXT_PUBLIC_FRONTEND_URL=/ui
   export KANCHI_ROOT_PATH=/kanchi
   # Authentication / security (all optional)
   export AUTH_ENABLED=true
   export AUTH_BASIC_ENABLED=true
   export BASIC_AUTH_USERNAME=kanchi-admin
   export BASIC_AUTH_PASSWORD_HASH=pbkdf2_sha256$260000$mysalt$N8Dk...  # see below

   # OAuth
   export AUTH_GOOGLE_ENABLED=true
   export GOOGLE_CLIENT_ID=...
   export GOOGLE_CLIENT_SECRET=...
   export AUTH_GITHUB_ENABLED=true
   export GITHUB_CLIENT_ID=...
   export GITHUB_CLIENT_SECRET=...
   export OAUTH_REDIRECT_BASE_URL=https://your-kanchi-host

   # Who may sign in with OAuth (wildcards supported); without it any account may
   export ALLOWED_EMAIL_PATTERNS='*@example.com,*@example.org'

   # CORS and host controls
   export ALLOWED_ORIGINS=https://your-kanchi-host,http://localhost:8765,http://localhost:3000
   export ALLOWED_HOSTS=your-kanchi-host,localhost,127.0.0.1

   # Token secrets (must be non-default in production)
   export SESSION_SECRET_KEY=$(openssl rand -hex 32)
   export TOKEN_SECRET_KEY=$(openssl rand -hex 32)
   ```

3. **Start or update Kanchi in one command**

   ```bash
   docker compose up -d --pull always
   ```

   Re-run the same command to pull the latest image and restart the container.

4. **Visit the app**

   - Frontend: `http://localhost:8765/ui`
   - Legacy frontend port mapping: `http://localhost:3000/ui`
   - API / Docs: `http://localhost:8765`

5. **Optional commands**

   ```bash
   docker compose logs -f kanchi      # Tail logs
   docker compose down                # Stop and remove the container
   docker compose restart kanchi      # Restart the container
   docker compose pull                # Pull latest image without restarting
   ```

Kanchi expects a Celery broker (RabbitMQ or Redis) and (if desired) PostgreSQL to be managed separately—point `CELERY_BROKER_URL` and `DATABASE_URL` to the infrastructure you already run.

Migrations run automatically on startup.

### Serialization

Kanchi reads only Celery's JSON-serialized events, whatever serializer your tasks use, and never
unpickles anything. The former `ENABLE_PICKLE_SERIALIZATION` setting never had an effect and has
been removed; Kanchi logs a warning if it is still set.

### Authentication

Authentication is off by default. **Without it, anyone who can reach Kanchi's port has full
control of it.** They can read every stored task's arguments, keyword arguments, results and
tracebacks (which often contain secrets), rerun any task your workers have registered with
arguments of their choosing, create workflows and Slack actions, and change or purge settings
and data. Kanchi logs a warning at start-up when authentication is off and it listens on an
address other than loopback. The Docker image listens on every interface of its container
(`WS_HOST=0.0.0.0`), so containers always log it: Kanchi cannot see how the port is published,
and the warning says so. With the port published on `127.0.0.1` only, it is reachable from
this machine alone.

Run without authentication only on a trusted machine with the port published on `127.0.0.1`
(write the `ports` entries in `docker-compose.yaml` as `127.0.0.1:8765:8765`; as shipped they
publish on every interface), or behind a proxy that authenticates every request.
Otherwise set `AUTH_ENABLED=true` and configure basic authentication or OAuth below; every API
route and the WebSocket then require a valid access token.

#### Basic HTTP authentication

1. Generate a PBKDF2 hash for the password (for example using Python):

   ```bash
   python - <<'PY'
   import os, base64, hashlib

   password = os.environ.get('KANCHI_BASIC_PASSWORD', 'change-me').encode('utf-8')
   salt = base64.b64encode(os.urandom(16)).decode('ascii').strip('=')
   iterations = 260000
   dk = hashlib.pbkdf2_hmac('sha256', password, salt.encode('utf-8'), iterations)
   print(f"pbkdf2_sha256${iterations}${salt}${base64.b64encode(dk).decode('ascii')}")
   PY
   ```

2. Set `AUTH_ENABLED=true`, `AUTH_BASIC_ENABLED=true`, `BASIC_AUTH_USERNAME`, and `BASIC_AUTH_PASSWORD_HASH` (or `BASIC_AUTH_PASSWORD` for local testing only).

Failed password sign-ins are rate limited in a 5-minute window: 5 per client address and user
name, 50 per user name from any address, and 20 per client address; further attempts get `429`
with `Retry-After`. Behind a reverse proxy or an ingress, set `FORWARDED_ALLOW_IPS` to the
proxy's address or network (Uvicorn's setting; default `127.0.0.1,::1`) so Kanchi takes the
client's address from `X-Forwarded-For`. Until then every client has the proxy's address, so
Kanchi does not apply the per-address limit to such requests (the per-user limits still apply)
and logs once what to set.

#### OAuth (Google, GitHub)

1. Configure `AUTH_GOOGLE_ENABLED` and/or `AUTH_GITHUB_ENABLED` with the provider credentials.
2. Set `OAUTH_REDIRECT_BASE_URL` to the publicly reachable backend URL (e.g., `https://kanchi.example.com`).
3. Set `ALLOWED_EMAIL_PATTERNS` to the addresses that may sign in, for example
   `*@example.com`. **Without it, any Google or GitHub account with a verified email can sign
   in**; Kanchi logs a warning at start-up while that is so.
4. The frontend exposes convenient buttons for OAuth providers once enabled.

Only verified email addresses count: Google's `email_verified` must be true, and for GitHub
Kanchi uses the verified primary address from the account's email list.

#### Sessions and tokens

Every sign-in issues a short-lived access token and a refresh token. Adjust their lifetimes with
`ACCESS_TOKEN_LIFETIME_MINUTES` and `REFRESH_TOKEN_LIFETIME_HOURS`. Refreshing cannot extend a
session past `SESSION_MAX_LIFETIME_HOURS` (default one week) from sign-in; then the user signs
in again. Set `SESSION_SECRET_KEY` (and optionally `TOKEN_SECRET_KEY`) to a fixed random value,
or every restart signs everyone out.

With authentication on, `/docs`, `/redoc` and `/openapi.json` also require it: a bearer access
token, or the basic-auth user name and password, which a browser asks for. `/api/health` stays
public. `/metrics` is public unless you set `METRICS_AUTH_TOKEN`; then scrapers must send
`Authorization: Bearer <token>`.

### Browser security

- **Origins.** Set `ALLOWED_ORIGINS` to the origins that may call the API from a browser
  (comma-separated). While it is empty, every origin may.
- **Host names.** Set `ALLOWED_HOSTS` to the names Kanchi is reached under; this blocks DNS
  rebinding attacks against an instance on a private network.
- **Headers.** Every response carries `X-Content-Type-Options`, `Referrer-Policy` and
  `X-Frame-Options`, and `Strict-Transport-Security` when the request came over HTTPS (send
  `X-Forwarded-Proto` from a proxy listed in `FORWARDED_ALLOW_IPS`). The UI's content security policy allows only its own
  scripts, by hash; it allows inline styles, Google Fonts, and images from any HTTPS host
  (sign-in avatars).
- **Slack webhooks.** The API never returns a stored webhook URL, only a masked form; leave
  the field empty when editing to keep it.

## Local Development

### One-command sandbox (recommended for issue fixes)

On macOS or Linux, install [uv](https://docs.astral.sh/uv/getting-started/installation/),
Node.js 22.22+ (26 recommended, see `.nvmrc`) and Docker with Compose, then start Docker and run:

```bash
make local
```

Open **http://127.0.0.1:13000/ui/**. Click **Continue with Google**, then **Sign in**
in the local test provider. No Google account, OAuth credentials, existing broker,
or manually installed Python dependencies are needed. The fixture is loaded only
by the sandbox entry point; production startup continues to use real providers.

The command installs the locked backend/frontend dependencies on its first run,
then starts Redis, one Celery worker, the FastAPI backend and the Nuxt frontend.
It submits deterministic success, failure and progress tasks. Backend and frontend
edits reload automatically. Dependency setup is skipped until the lockfiles change.
The sandbox uses its own database and logs under `.local/dev/`, a dedicated Docker
project, and loopback ports 13000 (UI), 18765 (API), 18766 (OAuth) and 16379 (Redis).
It explicitly configures local services and does not use production credentials.

```bash
make local-tasks  # Submit another batch of sample tasks while the sandbox runs
make test-e2e     # Bootstrap and run Chromium browser tests in a separate sandbox
KANCHI_E2E_BROWSER=chrome make test-e2e  # Run the same suite in installed Google Chrome
make local-down  # Stop the development Redis container if a run was interrupted
```

Ctrl-C stops the local processes and removes the sandbox Redis container. The
development database remains for inspection; remove `.local/dev/kanchi.db` while
the sandbox is stopped to start with a fresh database. Logs for each process are
in `.local/dev/`; end-to-end logs are in `.local/e2e/`. The test command uses ports
13010, 18775, 18776 and 16389, resets only its own database, and stops its services
afterward. Override ports with `KANCHI_LOCAL_UI_PORT`, `KANCHI_LOCAL_API_PORT`,
`KANCHI_LOCAL_OAUTH_PORT` and `KANCHI_LOCAL_REDIS_PORT` if they are occupied.

The browser suite uses a fresh private browser context per test and runs the real
SPA, signed OAuth state, backend callback, token creation, database, broker and
worker. Only the external OAuth provider is simulated. It covers normal login,
a missing opener, provider isolation via `Cross-Origin-Opener-Policy`, denied
consent, blocked popups, slow authorization, unrelated messages, authenticated API
access and live Celery events. It does not exercise Google's consent service.
Failure screenshots/traces are saved in `frontend/test-results/`; open the HTML
report with `cd frontend && npx playwright show-report`.
On minimal Linux installations, install Chromium's system libraries once with
`cd frontend && npx playwright install-deps chromium` before running browser tests.

For an agent handoff, provide the issue and ask it to run `make local`, implement
the change, and verify with `make test-e2e`. Existing project commands remain
available below for development against your own broker or OAuth provider.

### Against your own broker

Requires Python 3.11+, Node.js 22.22+ (26 recommended), a Celery broker, and either
[uv](https://docs.astral.sh/uv/) or Poetry. Install dependencies as described in
[AGENTS.md](AGENTS.md#setup), then:

```bash
export CELERY_BROKER_URL=redis://localhost:6379/0   # or your RabbitMQ URL
make dev        # backend on :8765, UI with hot reload on http://127.0.0.1:3000/ui/
```

`make dev` stores data in `agent/kanchi.db` unless you set `DATABASE_URL`, and writes logs to
`agent/kanchi.log`.

### Load-testing environment

```bash
cd scripts/test-celery-app
make start          # RabbitMQ, Redis, three workers and beat
make test-mixed     # Generate a mixed load for 60 seconds
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Before opening a pull request, run:

```bash
make check   # ruff check, ruff format --check, frontend lint and typecheck
make test    # backend pytest and frontend unit tests
```

[AGENTS.md](AGENTS.md) lists every development command, the environment variables and how to
create migrations and regenerate the frontend's API types.

## Getting Help

Have questions, feedback, or want to connect with other Kanchi users? Join our community on Discord:

[![Discord](https://img.shields.io/badge/Discord-Join%20us-5865F2?logo=discord&logoColor=white)](https://discord.gg/gSp9wsu3k)

## License

Licensed under [MIT](LICENSE)
