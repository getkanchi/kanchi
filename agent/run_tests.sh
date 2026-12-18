#!/bin/sh
# Run the backend test suite. Extra arguments go to pytest, for example:
#   ./run_tests.sh -k retention
#   ./run_tests.sh --cov=. --cov-report=term-missing
set -e

cd "$(dirname "$0")"

if [ -x .venv/bin/pytest ]; then
    exec .venv/bin/pytest "$@"
fi
exec poetry run pytest "$@"
