"""The one codec for task call arguments: Celery's text in, JSON values out, and back.

Celery events do not carry a task's arguments, only ``repr()`` texts of them (``argsrepr``
and ``kwargsrepr``), made by ``celery.utils.saferepr`` and cut at ``argsrepr_maxsize``
characters (1024 by default). They are not JSON and not always Python literals.

Contract
--------
``decode_args(raw)`` and ``decode_kwargs(raw)`` accept:

- ``None`` or blank text: no arguments (status ``empty``).
- Text: a Celery repr such as ``(1, 'a', datetime.datetime(2024, 1, 2, 0, 0))``, possibly
  truncated, or JSON text (older stored rows).
- A list or tuple (args) or a dict (kwargs) that is already decoded, as stored in the
  database. Python objects in it are encoded as below.

They return a :class:`DecodedPayload` whose ``value`` is always JSON-safe and always a list
(args) or a dict (kwargs). Nothing the task was called with is dropped. Each value is one of:

- A plain JSON value, when the text was a JSON-compatible Python literal.
- A typed value ``{"__type__": "datetime", "__value__": "2024-01-02T00:00:00"}`` for a value
  JSON lacks but Celery's JSON serializer (kombu) carries: ``datetime``, ``date``, ``time``,
  ``uuid``, ``decimal`` and ``bytes``. These are reconstructed exactly; :func:`to_call_values`
  turns them back into Python objects when the task is sent again.
- A marker ``{"__kanchi_placeholder__": "celery_payload_truncated", "reason": ..., "original":
  ..., "message": ...}`` in place of a value Kanchi cannot reconstruct. ``reason`` is
  ``truncated`` (Celery cut it, see below) or ``unreadable`` (not a value Kanchi can rebuild:
  an object repr, a set, ``nan``, a custom ``argsrepr``). ``original`` keeps Celery's text.
  The marker key and value are the ones the UI already treats as "needs replacement".

``status`` is ``empty``, ``complete`` (every value reconstructed), ``incomplete`` (some
values are markers) or ``unreadable`` (the text as a whole is not an argument list or
mapping; ``value`` is then one marker holding the whole text: ``[marker]`` for args, the
marker itself for kwargs). A payload with any marker cannot be sent again without edits.

Truncation is detected where Celery leaves a trace:

1. a ``...`` element: Celery left out the rest of a container, or the container was nested
   deeper than its depth limit (``[...]``, ``{...}``). In a mapping it becomes the entry
   ``"..."`` (:data:`REST_KEY`) holding a marker, as it is an element of a list. Just before it
   Celery may have written a key without its value (``'amount'``, ``'amount': ``), whose
   value is then a marker, or part of a key (``'amou...'``), which the ``"..."`` entry stands
   for. The entries before the cut are kept as they are, so a cut is always ``truncated``;
2. the value just before a trailing ``...`` element, if its text ends with ``...``: the
   token Celery cut when it ran out of room (``'abc...'``, ``123...``,
   ``datetime.datetime(2024,...``);
3. a string ending with ``...`` that is the last value of a text at least
   :data:`TRUNCATION_SUSPECT_LENGTH` characters long: Celery cut the last value and had
   nothing left to mark.
"""

from __future__ import annotations

import ast
import json
import math
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from utils.payload_sanitizer import PLACEHOLDER_KEY, PLACEHOLDER_MESSAGE, PLACEHOLDER_TRUNCATED

TYPE_KEY = "__type__"
VALUE_KEY = "__value__"
TYPED_VALUE_TYPES = ("datetime", "date", "time", "uuid", "decimal", "bytes")

REASON_TRUNCATED = "truncated"
REASON_UNREADABLE = "unreadable"

# The entry of a mapping Celery cut that stands for whatever followed the cut (Celery's "...").
REST_KEY = "..."

# Celery's argsrepr_maxsize and kwargsrepr_maxsize default to 1024 characters. A text this
# long whose last value ends with "..." was probably cut there (rule 3 above).
TRUNCATION_SUSPECT_LENGTH = 1000

UNREADABLE_MESSAGE = (
    "Kanchi could not rebuild this value from the text Celery reported (shown as "
    "'original'). Enter the value the task should receive."
)
UNREADABLE_ARGS_MESSAGE = (
    "Kanchi could not read these positional arguments (shown as 'original'). Replace this "
    "entry with every positional argument the task should receive."
)
UNREADABLE_KWARGS_MESSAGE = (
    "Kanchi could not read these keyword arguments (shown as 'original'). Replace this "
    "object with the keyword arguments the task should receive."
)

PayloadStatus = Literal["empty", "complete", "incomplete", "unreadable"]


class PayloadError(ValueError):
    """A payload cannot be sent: it still holds a marker or an invalid typed value."""

    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


@dataclass(frozen=True)
class PayloadIssue:
    """A value that needs replacing before the task can be sent again."""

    path: str  # "$[1]" or "$.key", relative to the payload
    reason: str  # REASON_TRUNCATED or REASON_UNREADABLE
    original: str | None = None


@dataclass(frozen=True)
class DecodedPayload:
    value: Any  # list for args, dict for kwargs; JSON-safe
    status: PayloadStatus
    original: str | None = None  # the text it was decoded from, if it was text
    issues: tuple[PayloadIssue, ...] = field(default_factory=tuple)

    @property
    def reconstructable(self) -> bool:
        """True when the task can be sent again with exactly these values."""
        return not self.issues

    @property
    def truncated(self) -> bool:
        return any(issue.reason == REASON_TRUNCATED for issue in self.issues)


# --- markers and typed values -------------------------------------------------------------


def marker(reason: str, original: str | None, message: str | None = None) -> dict[str, Any]:
    """A placeholder for a value Kanchi cannot reconstruct; keeps Celery's text."""
    if message is None:
        message = PLACEHOLDER_MESSAGE if reason == REASON_TRUNCATED else UNREADABLE_MESSAGE
    node: dict[str, Any] = {
        PLACEHOLDER_KEY: PLACEHOLDER_TRUNCATED,
        "reason": reason,
        "message": message,
    }
    if original is not None:
        node["original"] = original
    return node


def is_marker(value: Any) -> bool:
    return isinstance(value, dict) and value.get(PLACEHOLDER_KEY) == PLACEHOLDER_TRUNCATED


def marker_reason(value: dict[str, Any]) -> str:
    # Markers written before "reason" existed only ever meant truncation.
    return REASON_UNREADABLE if value.get("reason") == REASON_UNREADABLE else REASON_TRUNCATED


def typed(type_name: str, text: str) -> dict[str, str]:
    return {TYPE_KEY: type_name, VALUE_KEY: text}


def is_typed(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {TYPE_KEY, VALUE_KEY}
        and value[TYPE_KEY] in TYPED_VALUE_TYPES
    )


def find_issues(value: Any, path: str = "$") -> list[PayloadIssue]:
    """Every marker in ``value``, with its path, in document order."""
    if is_marker(value):
        return [PayloadIssue(path, marker_reason(value), value.get("original"))]
    issues: list[PayloadIssue] = []
    if isinstance(value, list):
        for index, item in enumerate(value):
            issues.extend(find_issues(item, f"{path}[{index}]"))
    elif isinstance(value, dict) and not is_typed(value):
        for key, item in value.items():
            issues.extend(find_issues(item, f"{path}.{key}"))
    return issues


# --- decoding -----------------------------------------------------------------------------


def decode_args(raw: Any) -> DecodedPayload:
    """Decode positional arguments; ``value`` is always a list."""
    return _decode(raw, want=list)


def decode_kwargs(raw: Any) -> DecodedPayload:
    """Decode keyword arguments; ``value`` is always a dict."""
    return _decode(raw, want=dict)


def _decode(raw: Any, *, want: type) -> DecodedPayload:
    empty: Any = want()
    if raw is None:
        return DecodedPayload(empty, "empty")

    original: str | None = None
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        original = raw
        text = raw.strip()
        if not text:
            return DecodedPayload(empty, "empty", original)
        value = _decode_text(text, positional=want is list)
    else:
        value = encode_value(raw)

    if want is list and isinstance(value, (list, tuple)):
        value = list(value)
    elif want is dict and isinstance(value, dict) and not is_marker(value) and not is_typed(value):
        pass
    elif want is dict and is_marker(value) and original is None:
        # Keyword arguments stored as one marker: already what the branch below makes.
        return DecodedPayload(value, "unreadable", None, tuple(find_issues(value)))
    else:
        # The whole text is not an argument list (or mapping): keep it, unread.
        text_form = original if original is not None else _safe_repr(raw)
        if want is list:
            value = [marker(REASON_UNREADABLE, text_form, UNREADABLE_ARGS_MESSAGE)]
        else:
            value = marker(REASON_UNREADABLE, text_form, UNREADABLE_KWARGS_MESSAGE)
        return DecodedPayload(value, "unreadable", original, tuple(find_issues(value)))

    issues = tuple(find_issues(value))
    if not value:
        status: PayloadStatus = "empty"
    else:
        status = "incomplete" if issues else "complete"
    return DecodedPayload(value, status, original, issues)


def _decode_text(text: str, *, positional: bool = False) -> Any:
    if text[0] in "[{" or text in ("true", "false", "null"):
        try:
            return encode_value(json.loads(text))
        except ValueError:
            pass
    return _ReprReader(text).read(positional=positional)


def _safe_repr(value: Any) -> str:
    try:
        return repr(value)
    except Exception:  # pragma: no cover - a broken __repr__
        return f"<{type(value).__name__}>"


# --- Python values to JSON-safe values ----------------------------------------------------


def encode_value(value: Any) -> Any:
    """A JSON-safe copy of ``value``: typed values for kombu types, markers for the rest."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return marker(REASON_UNREADABLE, repr(value))
    if value is Ellipsis:
        return marker(REASON_TRUNCATED, "...")
    if isinstance(value, dict):
        if is_marker(value):
            return _reread(value)
        if is_typed(value):
            return dict(value)
        return {_json_key(key): encode_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(item) for item in value]
    if isinstance(value, datetime):
        return typed("datetime", value.isoformat())
    if isinstance(value, date):
        return typed("date", value.isoformat())
    if isinstance(value, time):
        return typed("time", value.isoformat())
    if isinstance(value, uuid.UUID):
        return typed("uuid", str(value))
    if isinstance(value, Decimal):
        return typed("decimal", str(value))
    if isinstance(value, (bytes, bytearray)):
        try:
            return typed("bytes", bytes(value).decode("utf-8"))
        except UnicodeDecodeError:
            return marker(REASON_UNREADABLE, _safe_repr(value))
    return marker(REASON_UNREADABLE, _safe_repr(value))


def _reread(node: dict[str, Any]) -> Any:
    """A stored marker; one an earlier Kanchi made for a mapping Celery cut is read again.

    Earlier versions kept such a mapping whole, as ``unreadable``. Read again from Celery's text
    it keeps, it has its entries and says ``truncated``. Every other marker stays as it is.
    """
    original = node.get("original")
    if (
        marker_reason(node) == REASON_UNREADABLE
        and isinstance(original, str)
        and original.lstrip().startswith("{")
        and "..." in original
    ):
        value = _ReprReader(original).read()
        if not is_marker(value):
            return value
    return dict(node)


def _json_key(key: Any) -> str:
    """The key a JSON serializer would have produced, which is what the worker received."""
    if isinstance(key, str):
        return key
    if key is None or isinstance(key, (bool, int, float)):
        return json.dumps(key)
    return str(key)


# --- JSON-safe values back to call values -------------------------------------------------


_TYPED_DECODERS: dict[str, Callable[[str], Any]] = {
    "datetime": datetime.fromisoformat,
    "date": date.fromisoformat,
    "time": time.fromisoformat,
    "uuid": uuid.UUID,
    "decimal": Decimal,
    "bytes": lambda text: text.encode("utf-8"),
}


def to_call_values(value: Any, path: str = "$") -> Any:
    """Turn a decoded or user-edited payload into the values to send.

    Typed values become Python objects again, so the task receives what it was first called
    with. Raises :class:`PayloadError` for a marker or an invalid typed value.
    """
    if is_marker(value):
        raise PayloadError(path, "still holds a value that needs replacement")
    if is_typed(value):
        text = value[VALUE_KEY]
        if not isinstance(text, str):
            raise PayloadError(path, f"a {value[TYPE_KEY]} value must be text")
        try:
            return _TYPED_DECODERS[value[TYPE_KEY]](text)
        except (ValueError, InvalidOperation) as exc:
            raise PayloadError(path, f"{text!r} is not a valid {value[TYPE_KEY]}") from exc
    if isinstance(value, list):
        return [to_call_values(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        return {key: to_call_values(item, f"{path}.{key}") for key, item in value.items()}
    return value


# --- reading Celery's repr text -----------------------------------------------------------

_CLOSERS = {"(": ")", "[": "]", "{": "}", "<": ">"}


class _Leaf:
    """A scalar value read from the text, in document order, for the truncation rules."""

    __slots__ = ("container", "key", "text", "kind")

    def __init__(self, container: Any, key: Any, text: str, kind: str):
        self.container = container
        self.key = key
        self.text = text
        self.kind = kind  # "str", "ellipsis" (a bare ... element), "other"


class _ReprReader:
    """Reads a ``saferepr`` text into JSON-safe values, value by value.

    ``ast.parse`` reads the text when it is valid Python. Text that is not (an object repr
    such as ``<Foo object at 0x1>``, or a token Celery cut mid-way) is split into elements
    by bracket and quote matching, and each element is read on its own, so one bad element
    becomes one marker instead of losing the whole list.
    """

    def __init__(self, text: str):
        self.text = text
        self.leaves: list[_Leaf] = []

    def read(self, *, positional: bool = False) -> Any:
        holder: list[Any] = [None]
        text = self.text.strip()
        if positional and text.startswith("(") and "..." in text:
            try:
                tree = ast.parse(text, mode="eval")
            except (SyntaxError, ValueError):
                tree = None
            if tree is not None and not isinstance(tree.body, ast.Tuple):
                # Celery writes positional arguments as a tuple. "(['a...', ...])" is one it cut
                # inside its first argument, so the comma that makes it a tuple never came.
                items: list[Any] = [None]
                items[0] = self._convert(tree.body, text, items, 0)
                holder[0] = items
                self._apply_truncation_rules()
                return holder[0]
        holder[0] = self._read_fragment(text, holder, 0)
        self._apply_truncation_rules()
        return holder[0]

    # Each reader stores its result into container[key] itself, so leaves can point at it.

    def _read_fragment(self, text: str, container: Any, key: Any) -> Any:
        text = text.strip()
        try:
            tree = ast.parse(text, mode="eval")
        except (SyntaxError, ValueError):
            return self._read_unparsed(text, container, key)
        return self._convert(tree.body, text, container, key)

    def _leaf(self, container: Any, key: Any, value: Any, text: str, kind: str) -> Any:
        self.leaves.append(_Leaf(container, key, text, kind))
        return value

    # -- values Python can parse

    def _convert(self, node: ast.expr, source: str, container: Any, key: Any) -> Any:
        segment = ast.get_source_segment(source, node) or ""
        if isinstance(node, ast.Constant):
            return self._constant(node.value, segment, container, key)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            operand = node.operand
            if isinstance(operand, ast.Constant) and type(operand.value) in (int, float):
                number: Any = operand.value
                if isinstance(node.op, ast.USub):
                    number = -number
                return self._leaf(container, key, number, segment, "other")
        if isinstance(node, (ast.List, ast.Tuple)):
            if len(node.elts) == 1 and _is_ellipsis(node.elts[0]):
                # "[...]": Celery's depth limit; the whole container is unknown.
                return self._leaf(
                    container, key, marker(REASON_TRUNCATED, segment), segment, "other"
                )
            items: list[Any] = [None] * len(node.elts)
            for index, element in enumerate(node.elts):
                items[index] = self._convert(element, source, items, index)
            return items
        if isinstance(node, ast.Set) and len(node.elts) == 1 and _is_ellipsis(node.elts[0]):
            # "{...}": a dict nested deeper than Celery's depth limit.
            return self._leaf(container, key, marker(REASON_TRUNCATED, segment), segment, "other")
        if isinstance(node, ast.Set) and _is_ellipsis(node.elts[-1]):
            # "{'amou...', ...}" or "{'amount', ...}": Python reads a set, but it is a mapping
            # Celery cut in or just after its first key (or a set it cut).
            return self._read_unparsed(segment, container, key)
        if isinstance(node, ast.Dict):
            return self._dict(node, source, segment, container, key)
        if isinstance(node, ast.Call):
            rebuilt = _rebuild_call(node)
            if rebuilt is not None:
                return self._leaf(container, key, rebuilt, segment, "other")
        # Text Python reads but Kanchi cannot rebuild; ending in "..." it is a token Celery cut
        # ("-...", a negative number cut after its sign).
        reason = REASON_TRUNCATED if _cut_token(segment) else REASON_UNREADABLE
        return self._leaf(container, key, marker(reason, segment), segment, "other")

    def _constant(self, value: Any, segment: str, container: Any, key: Any) -> Any:
        if value is Ellipsis:
            return self._leaf(container, key, marker(REASON_TRUNCATED, "..."), "...", "ellipsis")
        if isinstance(value, str):
            return self._leaf(container, key, value, segment, "str")
        if isinstance(value, complex):
            return self._leaf(container, key, marker(REASON_UNREADABLE, segment), segment, "other")
        return self._leaf(container, key, encode_value(value), segment, "other")

    def _dict(self, node: ast.Dict, source: str, segment: str, container: Any, key: Any) -> Any:
        result: dict[str, Any] = {}
        for key_node, value_node in zip(node.keys, node.values, strict=True):
            if key_node is None:  # {**other}
                return self._leaf(
                    container, key, marker(REASON_UNREADABLE, segment), segment, "other"
                )
            key_text = ast.get_source_segment(source, key_node) or ""
            if isinstance(key_node, ast.Constant) and isinstance(
                key_node.value, (str, int, float, bool, type(None))
            ):
                dict_key = _json_key(key_node.value)
                result[dict_key] = None
                result[dict_key] = self._convert(value_node, source, result, dict_key)
            else:
                value_text = ast.get_source_segment(source, value_node) or ""
                result[key_text] = self._leaf(
                    result,
                    key_text,
                    marker(REASON_UNREADABLE, f"{key_text}: {value_text}"),
                    value_text,
                    "other",
                )
        return result

    # -- text Python cannot parse

    def _read_unparsed(self, text: str, container: Any, key: Any) -> Any:
        opener = text[:1]
        if opener in "([{":
            elements, closed = _split_elements(text)
            if opener == "{":
                mapping = self._read_dict_elements(elements, closed)
                if mapping is not None:
                    return mapping
            else:
                return self._read_list_elements(elements, closed)
        reason = REASON_TRUNCATED if _cut_token(text) else REASON_UNREADABLE
        return self._leaf(container, key, marker(reason, text), text, "other")

    def _read_list_elements(self, elements: list[str], closed: bool) -> list[Any]:
        items: list[Any] = [None] * len(elements)
        for index, element in enumerate(elements):
            items[index] = self._read_fragment(element, items, index)
        if not closed and elements:
            # The text stopped inside this list: its last element was cut.
            items[-1] = marker(REASON_TRUNCATED, elements[-1].strip())
        return items

    def _read_dict_elements(self, elements: list[str], closed: bool) -> dict[str, Any] | None:
        """A mapping, entry by entry, cut or not (rule 1); None when the text is not one."""
        parts = [element.strip() for element in elements]
        # Celery's "..." ends the text it cut: everything after it is unknown.
        cut = bool(parts) and parts[-1] == "..."
        entries = parts[:-1] if cut else parts
        result: dict[str, Any] = {}
        for index, part in enumerate(entries):
            at_cut = cut and index == len(entries) - 1
            split = _split_key(part)
            if split is None or not split[1].strip():
                # A key without its value happens only where Celery stopped.
                if not at_cut:
                    return None
                whole = _whole_key(split[0] if split else part)
                if whole is not None:
                    # The key was written whole and its value did not fit. Part of a key
                    # ('amou...') is dropped: the "..." entry stands for it.
                    result[whole] = self._leaf(
                        result, whole, marker(REASON_TRUNCATED, ""), "", "other"
                    )
                continue
            key_text, value_text = split
            dict_key = _dict_key(key_text)
            result[dict_key] = None
            result[dict_key] = self._read_fragment(value_text, result, dict_key)
        if cut:
            if REST_KEY in result:
                return None
            result[REST_KEY] = None
            result[REST_KEY] = self._read_fragment("...", result, REST_KEY)
        elif not closed and result:
            result[list(result)[-1]] = marker(REASON_TRUNCATED, parts[-1])
        return result

    # -- truncation rules 2 and 3 (rule 1 is the ellipsis marker itself)

    def _apply_truncation_rules(self) -> None:
        if not self.leaves:
            return
        last = self.leaves[-1]
        if last.kind == "ellipsis" and len(self.leaves) > 1:
            cut = self.leaves[-2]
            if cut.kind == "str" and _ends_with_ellipsis(cut.container[cut.key]):
                cut.container[cut.key] = marker(REASON_TRUNCATED, cut.text)
        elif (
            last.kind == "str"
            and len(self.text) >= TRUNCATION_SUSPECT_LENGTH
            and _ends_with_ellipsis(last.container[last.key])
        ):
            last.container[last.key] = marker(REASON_TRUNCATED, last.text)


def _ends_with_ellipsis(value: Any) -> bool:
    # The value may already have been replaced by a marker (a list cut short).
    return isinstance(value, str) and value.endswith("...")


def _is_ellipsis(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is Ellipsis


def _cut_token(text: str) -> bool:
    """A token Celery cut mid-way ends with '...' outside any quotes."""
    return text.rstrip(")]}>").rstrip().endswith("...")


def _iter_top_level(text: str, start: int) -> Iterator[tuple[int, str, int]]:
    """Yield (index, char, depth) for ``text[start:]``, skipping quoted text.

    Depth counts brackets opened after ``start``. ``<`` opens a bracket only where a value
    starts (after an opening bracket, a comma or a colon), as in ``<Color.RED: 1>``.
    """
    stack: list[str] = []
    quote: str | None = None
    escaped = False
    value_start = True
    for index in range(start, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
            value_start = False
            continue
        if char in "([{" or (char == "<" and value_start):
            stack.append(_CLOSERS[char])
            value_start = True
            yield index, char, len(stack)
            continue
        if stack and char == stack[-1]:
            stack.pop()
            value_start = False
            yield index, char, len(stack) + 1
            continue
        if char in ",:":
            value_start = True
        elif not char.isspace():
            value_start = False
        yield index, char, len(stack)


def _split_elements(text: str) -> tuple[list[str], bool]:
    """Split ``(a, b, c)`` into its top-level elements; also say whether it was closed."""
    closer = _CLOSERS[text[0]]
    elements: list[str] = []
    current_start = 1
    for index, char, depth in _iter_top_level(text, 1):
        if depth == 0 and char == ",":
            elements.append(text[current_start:index])
            current_start = index + 1
        elif depth == 0 and char == closer:
            elements.append(text[current_start:index])
            elements = [element for element in elements if element.strip()]
            return elements, True
    elements.append(text[current_start:])
    return [element for element in elements if element.strip()], False


def _split_key(element: str) -> tuple[str, str] | None:
    """Split ``'key': value`` at its first top-level colon."""
    for index, char, depth in _iter_top_level(element, 0):
        if depth == 0 and char == ":":
            return element[:index], element[index + 1 :]
    return None


def _dict_key(text: str) -> str:
    """The JSON key for a key as Python wrote it; its text when it is not a literal."""
    try:
        return _json_key(ast.literal_eval(text.strip()))
    except (ValueError, SyntaxError, TypeError):
        return text.strip()


def _whole_key(text: str) -> str | None:
    """The JSON key for a key Celery wrote whole; None for part of one (``'amou...'``)."""
    try:
        value = ast.literal_eval(text.strip())
    except (ValueError, SyntaxError, TypeError):
        return None
    if isinstance(value, str) and value.endswith("..."):
        return None
    if value is not None and not isinstance(value, (str, int, float, bool)):
        return None
    return _json_key(value)


# Calls whose repr Kanchi can rebuild exactly, by the name as Celery's repr writes it.
_DATETIME_NAMES = {"datetime.datetime", "datetime"}
_DATE_NAMES = {"datetime.date", "date"}
_TIME_NAMES = {"datetime.time", "time"}
_UUID_NAMES = {"UUID", "uuid.UUID"}
_DECIMAL_NAMES = {"Decimal", "decimal.Decimal"}


def _rebuild_call(node: ast.Call) -> dict[str, str] | None:
    try:
        name = _dotted_name(node.func)
        if name in _UUID_NAMES:
            return typed("uuid", str(uuid.UUID(_only_string_arg(node))))
        if name in _DECIMAL_NAMES:
            decimal_value = Decimal(_only_string_arg(node))
            if not decimal_value.is_finite():
                return None
            return typed("decimal", str(decimal_value))
        if name in _DATETIME_NAMES | _DATE_NAMES | _TIME_NAMES:
            numbers: list[Any] = [_int_constant(arg) for arg in node.args]
            options = {kw.arg: kw.value for kw in node.keywords if kw.arg}
            if len(options) != len(node.keywords):
                return None
            tzinfo = _rebuild_tz(options.pop("tzinfo")) if "tzinfo" in options else None
            fold = _int_constant(options.pop("fold")) if "fold" in options else 0
            parts: dict[str, Any] = {k: _int_constant(v) for k, v in options.items()}
            if name in _DATE_NAMES:
                if tzinfo is not None:
                    return None
                return typed("date", date(*numbers, **parts).isoformat())
            parts.update(tzinfo=tzinfo, fold=fold)
            if name in _DATETIME_NAMES:
                return typed("datetime", datetime(*numbers, **parts).isoformat())
            return typed("time", time(*numbers, **parts).isoformat())
    except (ValueError, TypeError, OverflowError, InvalidOperation, _NotRebuildable):
        return None
    return None


class _NotRebuildable(Exception):
    pass


def _dotted_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted_name(node.value)}.{node.attr}"
    raise _NotRebuildable


def _only_string_arg(node: ast.Call) -> str:
    if len(node.args) == 1 and not node.keywords:
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    raise _NotRebuildable


def _int_constant(node: ast.expr) -> int:
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) is int
    ):
        return -node.operand.value
    raise _NotRebuildable


def _rebuild_tz(node: ast.expr) -> timezone:
    """``datetime.timezone.utc`` or ``datetime.timezone(datetime.timedelta(...))``.

    Named zones (``zoneinfo.ZoneInfo(key='Europe/Berlin')``) are refused: their offset
    depends on the zone database, and Celery's JSON serializer sends only the offset.
    """
    if isinstance(node, (ast.Attribute, ast.Name)) and _dotted_name(node) in (
        "datetime.timezone.utc",
        "timezone.utc",
    ):
        return UTC
    if isinstance(node, ast.Call) and _dotted_name(node.func) in (
        "datetime.timezone",
        "timezone",
    ):
        if len(node.args) != 1 or node.keywords:
            raise _NotRebuildable
        delta = node.args[0]
        if not isinstance(delta, ast.Call) or _dotted_name(delta.func) not in (
            "datetime.timedelta",
            "timedelta",
        ):
            raise _NotRebuildable
        parts = {kw.arg: _int_constant(kw.value) for kw in delta.keywords if kw.arg}
        positional = [_int_constant(arg) for arg in delta.args]
        return timezone(timedelta(*positional, **parts))
    raise _NotRebuildable


__all__ = [
    "DecodedPayload",
    "PayloadError",
    "PayloadIssue",
    "REASON_TRUNCATED",
    "REASON_UNREADABLE",
    "TRUNCATION_SUSPECT_LENGTH",
    "decode_args",
    "decode_kwargs",
    "encode_value",
    "find_issues",
    "is_marker",
    "is_typed",
    "marker",
    "to_call_values",
    "typed",
]
