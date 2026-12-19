<p align="center">
  <a href="https://kanchi.io">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset=".github/images/logo-dark.svg">
      <img src=".github/images/logo-light.svg" alt="Kanchi" width="64" height="64">
    </picture>
  </a>
</p>

<h1 align="center">Kanchi</h1>

<p align="center">
  A self-hosted dashboard for Celery: live tasks and workers, failed and lost tasks in one place,<br>
  and reruns you check first.
</p>

<p align="center">
  <a href="https://github.com/getkanchi/kanchi/releases/latest"><img src="https://img.shields.io/github/v/release/getkanchi/kanchi?label=release" alt="Latest release"></a>
  <a href="https://hub.docker.com/r/getkanchi/kanchi"><img src="https://img.shields.io/docker/pulls/getkanchi/kanchi" alt="Docker pulls"></a>
  <a href="https://github.com/getkanchi/kanchi/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/getkanchi/kanchi/ci.yml?branch=main&label=CI" alt="CI status"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://discord.gg/gSp9wsu3k"><img src="https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">
  <a href="https://kanchi.io">Website</a> ·
  <a href="https://kanchi.io/docs/">Documentation</a> ·
  <a href="https://kanchi.io/changelog/">Changelog</a> ·
  <a href="https://discord.gg/gSp9wsu3k">Discord</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/images/dashboard-dark.png">
  <img src=".github/images/dashboard-light.png" alt="Kanchi's dashboard: everything is running as usual, all workers online, failures, runtime p95 and processed tasks for the last six hours against their usual range, and the tasks that failed.">
</picture>

Kanchi reads the events your Celery workers send to the broker, keeps them in its own database
and shows every task, worker and queue as it runs. Failed tasks, and tasks lost when a worker
stops, wait on the dashboard: open one, check its arguments and run it again. It is an
open-source alternative to Flower.

## Features

- **Tasks, live.** Every task as it runs, with search, filters and time ranges. A run shows its
  traceback, arguments, result, attempts and the reruns that came from it. With
  [`kanchi-sdk`](https://kanchi.io/docs/report-progress/), long tasks report their progress.
- **Dashboard.** Failures, runtime p95 and processed tasks from one hour to 30 days, against the
  same time on earlier days, and the tasks that fail.
- **Rerun and resolve.** Rerun a task as it was or with edited arguments, or rerun and resolve up
  to 100 at once. Each run shows when it was rerun, with which changes, and whether the rerun
  worked.
- **Workers and queues.** Online and offline workers, what they run, and tasks orphaned when a
  worker stops. Queue depth and consumers, read from the broker.
- **Workflows.** Post to Slack or retry a task when a task or worker event matches your
  conditions, with a circuit breaker and an hourly limit.
- **Runs on what you have.** One container next to RabbitMQ or Redis, with SQLite, PostgreSQL or
  MySQL for storage. Sign-in with a password, Google or GitHub, Prometheus metrics, a health
  endpoint and scheduled retention.

## Quick start

You need Docker with Compose, and a Celery app that uses RabbitMQ or Redis.

1. **Turn on task events.** Celery sends none by default. Start your workers with `-E`, and set
   `task_send_sent_event = True` in the apps that send tasks:

   ```bash
   celery -A proj worker -E
   ```

2. **Write `compose.yaml`** with the broker URL your workers use:

   ```yaml
   services:
     kanchi:
       image: getkanchi/kanchi:3
       ports:
         - "127.0.0.1:8765:8765"
       environment:
         CELERY_BROKER_URL: redis://host.docker.internal:6379/0
         DATABASE_URL: sqlite:////data/kanchi.db
       extra_hosts:
         - "host.docker.internal:host-gateway"
       volumes:
         - kanchi-data:/data
       restart: unless-stopped

   volumes:
     kanchi-data:
   ```

3. **Start it** and open <http://localhost:8765/ui>:

   ```bash
   docker compose up -d
   ```

> [!IMPORTANT]
> Sign-in is off by default: anyone who can reach the port can read task arguments and results,
> and rerun tasks. The file above publishes the port on `127.0.0.1` only. Before you make
> Kanchi reachable from a network, turn on sign-in as described in
> [Access](https://kanchi.io/docs/access/).

The [Start](https://kanchi.io/docs/) guide explains each step and what to do when no tasks
appear. For Kubernetes, see [`k8s-manifests/`](k8s-manifests/).

## Documentation

| Guide | What it covers |
|---|---|
| [Start](https://kanchi.io/docs/) | Run Kanchi and see your first task |
| [Configuration](https://kanchi.io/docs/configuration/) | Every environment variable, with its default |
| [Access](https://kanchi.io/docs/access/) | Sign-in, e-mail patterns, allowed origins and hosts |
| [Database](https://kanchi.io/docs/database/) | SQLite, PostgreSQL and MySQL |
| [Behind a proxy](https://kanchi.io/docs/behind-a-proxy/) | Serve Kanchi at a host or below a path |
| [Metrics](https://kanchi.io/docs/metrics/) | The Prometheus endpoint |
| [API](https://kanchi.io/docs/api/) | The REST API and the WebSocket |
| [Upgrade](https://kanchi.io/docs/upgrade/) | Upgrade from 2.x |

## Development

```bash
make local   # sandbox: Redis, a Celery worker, backend and UI with hot reload, sample tasks
make check   # lint, format and type checks
make test    # backend and frontend unit tests
```

`make local` needs [uv](https://docs.astral.sh/uv/), Node.js 22.22 or later, and Docker or a
local `redis-server`; it serves the UI at <http://127.0.0.1:13000/ui/>.
[CONTRIBUTING.md](CONTRIBUTING.md) explains how to propose a change, and [AGENTS.md](AGENTS.md)
describes the repository and every command.

## Community

Ask questions and share feedback on [Discord](https://discord.gg/gSp9wsu3k). Report bugs and
request features in [GitHub issues](https://github.com/getkanchi/kanchi/issues).

## License

Kanchi is released under the [MIT License](LICENSE).
