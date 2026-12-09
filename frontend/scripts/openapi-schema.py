"""Print the backend's OpenAPI schema, adjusted for the TypeScript generator.

Run from agent/ with the backend's Python (generate-api-types.sh does this). It builds the
schema from create_app(), so no server, broker or database is needed.
"""

import json
import os
import sys

# Python puts this script's folder first on the path; the backend's modules are in the
# working directory (agent/).
sys.path.insert(0, os.getcwd())

from app import create_app  # noqa: E402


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


def refs(node):
    if isinstance(node, dict):
        if isinstance(node.get("$ref"), str):
            yield node["$ref"].rsplit("/", 1)[-1]
        for value in node.values():
            yield from refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from refs(value)


def closure(names, schemas):
    seen, todo = set(), list(names)
    while todo:
        name = todo.pop()
        if name in seen or name not in schemas:
            continue
        seen.add(name)
        todo.extend(refs(schemas[name]))
    return seen


def require_response_fields(doc):
    # Pydantic marks a field with a default as optional, but the backend serialises every
    # field of a response model (no exclude_unset or exclude_none on any route), so in a
    # schema used only in responses every property is always present. Saying so spares the
    # UI `?? []` for values that are always there. Schemas also used in requests keep their
    # optional fields. (Pydantic's json_schema_serialization_defaults_required would declare
    # the same on the backend.)
    schemas = doc.get("components", {}).get("schemas", {})
    inputs, outputs = set(), set()
    for path in doc.get("paths", {}).values():
        for operation in path.values():
            if not isinstance(operation, dict):
                continue
            inputs.update(refs([operation.get("requestBody"), operation.get("parameters")]))
            outputs.update(refs(operation.get("responses")))
    inputs, outputs = closure(inputs, schemas), closure(outputs, schemas)
    for name in sorted(outputs - inputs):
        schema = schemas[name]
        if name in ("HTTPValidationError", "ValidationError") or "properties" not in schema:
            continue
        schema["required"] = list(schema["properties"])
    return doc


if __name__ == "__main__":
    doc = require_response_fields(widen_any(create_app().openapi()))
    json.dump(doc, sys.stdout, indent=2)
