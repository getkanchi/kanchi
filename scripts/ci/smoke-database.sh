#!/bin/sh
# Migrate a database to head (twice, as every restart does), start the backend on it and
# request /api/health and the task list. Used by CI for SQLite, PostgreSQL and MySQL.
#
#   scripts/ci/smoke-database.sh 'postgresql+psycopg://kanchi:kanchi@127.0.0.1:5432/kanchi'
#
# The database must be empty or already managed by Kanchi. No broker is needed: the monitor
# retries in the background while the API answers. Uses agent/.venv, else Poetry's environment.
set -eu

url=${1:?usage: smoke-database.sh DATABASE_URL}
port=${SMOKE_PORT:-18799}
agent_dir=$(cd "$(dirname "$0")/../../agent" && pwd)
cd "$agent_dir"

if [ -x .venv/bin/python ]; then
    python=.venv/bin/python
else
    python=$(poetry run python -c 'import sys; print(sys.executable)')
fi

export DATABASE_URL="$url"
export CELERY_BROKER_URL="${CELERY_BROKER_URL:-redis://127.0.0.1:1/0}"
export WS_HOST=127.0.0.1
export WS_PORT="$port"

echo "== alembic upgrade head"
"$python" -m alembic upgrade head
"$python" -m alembic upgrade head

log=$(mktemp)
"$python" app.py >"$log" 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -f "$log"' EXIT

echo "== start the backend on port $port"
attempt=0
until curl -fsS "http://127.0.0.1:$port/api/health" >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if ! kill -0 "$pid" 2>/dev/null || [ "$attempt" -ge 60 ]; then
        echo "The backend did not become healthy; its log follows." >&2
        cat "$log" >&2
        exit 1
    fi
    sleep 1
done

curl -fsS "http://127.0.0.1:$port/api/health"
echo
curl -fsS "http://127.0.0.1:$port/api/events/recent?limit=5" >/dev/null
echo "== ok: health and task list answered"
