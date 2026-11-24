#!/usr/bin/env bash
# Generate app/src/types/api.ts from the backend's OpenAPI schema.
#
#   ./generate-api-types.sh           regenerate app/src/types/api.ts
#   ./generate-api-types.sh --check   fail when app/src/types/api.ts differs from what the
#                                     backend's schema generates (nothing is written)
#   ./generate-api-types.sh <url>     use <url>/openapi.json of a running backend instead
#
# By default the schema comes from the backend's app factory (agent/app.py create_app()), so
# no server, broker or database is needed: the same code always gives the same schema. It runs
# in agent/.venv when that exists, otherwise through Poetry.
set -euo pipefail

FRONTEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGENT_DIR="$(cd "$FRONTEND_DIR/../agent" && pwd)"
OUTPUT_DIR="$FRONTEND_DIR/app/src/types"
OUTPUT_FILE="api.ts"

mode="generate"
source_url=""
case "${1:-}" in
  --check) mode="check" ;;
  "") ;;
  -*) echo "usage: $0 [--check | <backend url>]" >&2; exit 2 ;;
  *) source_url="$1" ;;
esac

work_dir="$(mktemp -d "${TMPDIR:-/tmp}/kanchi-api-types.XXXXXX")"
trap 'rm -rf "$work_dir"' EXIT

schema="$work_dir/openapi.json"
if [[ -n "$source_url" ]]; then
  schema="${source_url%/}/openapi.json"
else
  if [[ -x "$AGENT_DIR/.venv/bin/python" ]]; then
    python_cmd=("$AGENT_DIR/.venv/bin/python")
  else
    python_cmd=(poetry run python)
  fi
  # A scratch database and authentication off: neither changes the schema, and nothing is
  # created (create_app() does not connect). Config is read at import, so set them here.
  (
    cd "$AGENT_DIR"
    DATABASE_URL="sqlite:///$work_dir/unused.db" AUTH_ENABLED=false DEVELOPMENT_MODE=false \
      LOG_LEVEL=WARNING "${python_cmd[@]}" -c '
import json, sys
from app import create_app

def widen_any(node):
    # `Any | None` is {"anyOf": [{}, {"type": "null"}]}; the generator turns that into
    # `null`, so drop the anyOf and leave an empty schema, which becomes `any`.
    if isinstance(node, dict):
        if any(option == {} for option in node.get("anyOf", [])):
            del node["anyOf"]
        for value in node.values():
            widen_any(value)
    elif isinstance(node, list):
        for value in node:
            widen_any(value)
    return node

json.dump(widen_any(create_app().openapi()), sys.stdout, indent=2)
' >"$schema"
  )
fi

target_dir="$OUTPUT_DIR"
[[ "$mode" == "check" ]] && target_dir="$work_dir/out"

# The axios template. Enums become string unions, so literals such as "rerun" type-check.
# --silent keeps the progress lines out of CI logs.
(cd "$FRONTEND_DIR" && npx --no-install swagger-typescript-api generate \
  -p "$schema" -o "$target_dir" -n "$OUTPUT_FILE" --axios --enum-style=union --silent)

if [[ "$mode" == "check" ]]; then
  if ! diff -u "$OUTPUT_DIR/$OUTPUT_FILE" "$target_dir/$OUTPUT_FILE" >"$work_dir/diff.txt"; then
    head -n 80 "$work_dir/diff.txt" >&2
    echo >&2
    echo "app/src/types/api.ts is out of date with the backend's schema." >&2
    echo "Run 'npm run generate:api' in frontend/ and commit the result." >&2
    exit 1
  fi
  echo "app/src/types/api.ts matches the backend's schema."
else
  echo "Wrote app/src/types/$OUTPUT_FILE"
fi
