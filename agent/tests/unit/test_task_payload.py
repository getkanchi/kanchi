"""The payload codec's contract, driven by one table of cases (see utils/task_payload.py)."""

import datetime as dt
import decimal
import enum
import uuid

import pytest
from celery.utils.saferepr import saferepr

from utils.task_payload import (
    PayloadError,
    decode_args,
    decode_kwargs,
    is_marker,
    to_call_values,
)

T = "truncated"
U = "unreadable"
DT = {"__type__": "datetime", "__value__": "2024-01-02T03:04:05+00:00"}
UUID5 = {"__type__": "uuid", "__value__": "00000000-0000-0000-0000-000000000005"}


class Color(enum.Enum):
    RED = 1


class Opaque:
    def __repr__(self):
        return "<app.Opaque object at 0x1>"


def M(reason, original):
    """Stands for a marker with this reason and original text in an expected value."""
    return ("marker", reason, original)


def matches(actual, expected):
    if isinstance(expected, tuple) and expected[:1] == ("marker",):
        _, reason, original = expected
        return (
            is_marker(actual)
            and actual["reason"] == reason
            and (original is None or actual.get("original") == original)
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(matches(a, e) for a, e in zip(actual, expected, strict=True))
        )
    if isinstance(expected, dict):
        return (
            isinstance(actual, dict)
            and actual.keys() == expected.keys()
            and all(matches(actual[k], e) for k, e in expected.items())
        )
    return type(actual) is type(expected) and actual == expected


LONG = "word " * 400

# (case id, decoder, raw input, expected value, status, [(issue path, reason)])
CASES = [
    # Empty
    ("none args", decode_args, None, [], "empty", []),
    ("blank args", decode_args, "  ", [], "empty", []),
    ("empty tuple", decode_args, "()", [], "empty", []),
    ("empty dict", decode_kwargs, "{}", {}, "empty", []),
    ("none kwargs", decode_kwargs, None, {}, "empty", []),
    # Python literals, as Celery writes them
    (
        "tuple of literals",
        decode_args,
        "(1, 'a', None, True, -2.5)",
        [1, "a", None, True, -2.5],
        "complete",
        [],
    ),
    ("one-tuple", decode_args, "(1,)", [1], "complete", []),
    (
        "nested containers",
        decode_args,
        "([1, (2, 3)], {'k': [4]})",
        [[1, [2, 3]], {"k": [4]}],
        "complete",
        [],
    ),
    (
        "kwargs literal",
        decode_kwargs,
        "{'dry_run': False, 'n': 3}",
        {"dry_run": False, "n": 3},
        "complete",
        [],
    ),
    (
        "non-string dict keys become JSON keys",
        decode_kwargs,
        "{'m': {1: 'a', None: 'b'}}",
        {"m": {"1": "a", "null": "b"}},
        "complete",
        [],
    ),
    (
        "string ending in ... alone is data",
        decode_args,
        "('Loading...',)",
        ["Loading..."],
        "complete",
        [],
    ),
    # JSON text (older stored rows)
    ("json args", decode_args, '[true, null, "x"]', [True, None, "x"], "complete", []),
    ("json kwargs", decode_kwargs, '{"dry_run": true}', {"dry_run": True}, "complete", []),
    # Already decoded values (database rows)
    ("stored list", decode_args, [1, {"a": 2}], [1, {"a": 2}], "complete", []),
    ("stored tuple", decode_args, (1, 2), [1, 2], "complete", []),
    ("stored dict", decode_kwargs, {"a": [1]}, {"a": [1]}, "complete", []),
    ("stored typed value stays", decode_args, [DT], [DT], "complete", []),
    (
        "python datetime is typed",
        decode_args,
        [dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=dt.UTC)],
        [DT],
        "complete",
        [],
    ),
    # Values JSON lacks: rebuilt exactly as typed values
    (
        "datetime with utc",
        decode_args,
        "(datetime.datetime(2024, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc),)",
        [DT],
        "complete",
        [],
    ),
    (
        "naive datetime",
        decode_args,
        "(datetime.datetime(2024, 1, 2, 0, 0),)",
        [{"__type__": "datetime", "__value__": "2024-01-02T00:00:00"}],
        "complete",
        [],
    ),
    (
        "fixed offset",
        decode_kwargs,
        "{'at': datetime.datetime(2024, 1, 2, 0, 0, "
        "tzinfo=datetime.timezone(datetime.timedelta(seconds=3600)))}",
        {"at": {"__type__": "datetime", "__value__": "2024-01-02T00:00:00+01:00"}},
        "complete",
        [],
    ),
    (
        "date and time",
        decode_args,
        "(datetime.date(2024, 1, 2), datetime.time(1, 2, 3))",
        [
            {"__type__": "date", "__value__": "2024-01-02"},
            {"__type__": "time", "__value__": "01:02:03"},
        ],
        "complete",
        [],
    ),
    (
        "uuid",
        decode_args,
        "(UUID('00000000-0000-0000-0000-000000000005'),)",
        [UUID5],
        "complete",
        [],
    ),
    (
        "decimal",
        decode_args,
        "(Decimal('1.50'),)",
        [{"__type__": "decimal", "__value__": "1.50"}],
        "complete",
        [],
    ),
    ("bytes", decode_args, "(b'ab',)", [{"__type__": "bytes", "__value__": "ab"}], "complete", []),
    # Values Kanchi cannot rebuild: kept as text, the rest of the list survives
    (
        "object repr",
        decode_args,
        "(1, <app.Opaque object at 0x1>, 3)",
        [1, M(U, "<app.Opaque object at 0x1>"), 3],
        "incomplete",
        [("$[1]", U)],
    ),
    (
        "enum repr with colon",
        decode_kwargs,
        "{'c': <Color.RED: 1>, 'n': 2}",
        {"c": M(U, "<Color.RED: 1>"), "n": 2},
        "incomplete",
        [("$.c", U)],
    ),
    (
        "dataclass-like call",
        decode_args,
        "(User(id=1),)",
        [M(U, "User(id=1)")],
        "incomplete",
        [("$[0]", U)],
    ),
    (
        "named time zone",
        decode_args,
        "(datetime.datetime(2024, 1, 2, 0, 0, tzinfo=zoneinfo.ZoneInfo(key='Europe/Berlin')),)",
        [M(U, None)],
        "incomplete",
        [("$[0]", U)],
    ),
    ("set", decode_args, "({1, 2},)", [M(U, "{1, 2}")], "incomplete", [("$[0]", U)]),
    ("nan", decode_args, "(nan,)", [M(U, "nan")], "incomplete", [("$[0]", U)]),
    (
        "custom argsrepr",
        decode_args,
        "<redacted>",
        [M(U, "<redacted>")],
        "unreadable",
        [("$[0]", U)],
    ),
    (
        "kwargs that are not a mapping",
        decode_kwargs,
        "[1, 2]",
        M(U, "[1, 2]"),
        "unreadable",
        [("$", U)],
    ),
    ("args that are not a sequence", decode_args, "5", [M(U, "5")], "unreadable", [("$[0]", U)]),
    # Truncation (Celery's saferepr)
    (
        "rest of container left out",
        decode_args,
        "(1, ...)",
        [1, M(T, "...")],
        "incomplete",
        [("$[1]", T)],
    ),
    (
        "depth limit list",
        decode_args,
        "([[[...]]],)",
        [[[M(T, "[...]")]]],
        "incomplete",
        [("$[0][0][0]", T)],
    ),
    (
        "depth limit dict",
        decode_args,
        "({'a': {'b': {...}}},)",
        [{"a": {"b": M(T, "{...}")}}],
        "incomplete",
        [("$[0].a.b", T)],
    ),
    (
        "string cut before ...",
        decode_args,
        "('abc def...', ...)",
        [M(T, "'abc def...'"), M(T, "...")],
        "incomplete",
        [("$[0]", T), ("$[1]", T)],
    ),
    (
        "number cut",
        decode_args,
        "(1, 12345..., ...)",
        [1, M(T, "12345..."), M(T, "...")],
        "incomplete",
        [("$[1]", T), ("$[2]", T)],
    ),
    (
        "call cut",
        decode_args,
        "(datetime.datetime(2024,..., ...)",
        [M(T, "datetime.datetime(2024,..., ...)")],
        "incomplete",
        [("$[0]", T)],
    ),
    (
        "long last string cut",
        decode_kwargs,
        "{'k': '" + "x" * 1100 + "...'}",
        {"k": M(T, None)},
        "incomplete",
        [("$.k", T)],
    ),
    # A mapping Celery cut keeps its entries, wherever the cut lands; "..." stands for the rest
    (
        "mapping cut in a value",
        decode_kwargs,
        "{'account': 'acc_8f2k...', ...}",
        {"account": M(T, "'acc_8f2k...'"), "...": M(T, "...")},
        "incomplete",
        [("$.account", T), ("$....", T)],
    ),
    (
        "mapping cut in a key",
        decode_kwargs,
        "{'account': 'acc_8f2k', 'amou...', ...}",
        {"account": "acc_8f2k", "...": M(T, "...")},
        "incomplete",
        [("$....", T)],
    ),
    (
        "mapping cut after a key",
        decode_kwargs,
        "{'account': 'acc_8f2k', 'amount', ...}",
        {"account": "acc_8f2k", "amount": M(T, ""), "...": M(T, "...")},
        "incomplete",
        [("$.amount", T), ("$....", T)],
    ),
    (
        "mapping cut before a value",
        decode_kwargs,
        "{'account': 'acc_8f2k', 'amount': , ...}",
        {"account": "acc_8f2k", "amount": M(T, ""), "...": M(T, "...")},
        "incomplete",
        [("$.amount", T), ("$....", T)],
    ),
    (
        "mapping cut in its first key",
        decode_kwargs,
        "{'acc...', ...}",
        {"...": M(T, "...")},
        "incomplete",
        [("$....", T)],
    ),
    (
        "nested mapping cut in its first key",
        decode_args,
        "(4900, {'curr...', ...})",
        [4900, {"...": M(T, "...")}],
        "incomplete",
        [("$[1]....", T)],
    ),
    (
        "first argument cut",
        decode_args,
        "(['aaaa...', ...])",
        [[M(T, "'aaaa...'"), M(T, "...")]],
        "incomplete",
        [("$[0][0]", T), ("$[0][1]", T)],
    ),
    (
        "negative number cut after its sign",
        decode_kwargs,
        "{'a': 1, 'n': -...}",
        {"a": 1, "n": M(T, "-...")},
        "incomplete",
        [("$.n", T)],
    ),
    (
        "a set Celery cut",
        decode_args,
        "({1, 2, ...},)",
        [M(T, "{1, 2, ...}")],
        "incomplete",
        [("$[0]", T)],
    ),
]


@pytest.mark.parametrize(
    ("decoder", "raw", "expected", "status", "issues"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_decode_case_table(decoder, raw, expected, status, issues):
    decoded = decoder(raw)

    assert matches(decoded.value, expected), decoded.value
    assert decoded.status == status
    assert [(issue.path, issue.reason) for issue in decoded.issues] == issues
    assert decoded.reconstructable == (not issues)
    if isinstance(raw, str):
        assert decoded.original == raw


# Real saferepr output at Celery's default limit, decoded and checked the same way.
SAFEREPR_CASES = [
    (
        "mixed types",
        (
            dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=dt.UTC),
            uuid.UUID(int=5),
            decimal.Decimal("1.5"),
            Color.RED,
            Opaque(),
            None,
        ),
        [
            DT,
            UUID5,
            {"__type__": "decimal", "__value__": "1.5"},
            M(U, "<Color.RED: 1>"),
            M(U, "<app.Opaque object at 0x1>"),
            None,
        ],
        [("$[3]", U), ("$[4]", U)],
    ),
    ("long string last", (1, "x" * 2000), [1, M(T, None)], [("$[1]", T)]),
    ("long list", (list(range(1000)),), None, "truncated"),
    ("many datetimes", (dt.datetime(2024, 1, 2),) * 60, None, "truncated"),
    ("long words in kwargs", {"k": LONG}, None, "truncated"),
]


@pytest.mark.parametrize(
    ("value", "expected", "issues"),
    [case[1:] for case in SAFEREPR_CASES],
    ids=[case[0] for case in SAFEREPR_CASES],
)
def test_decode_celery_saferepr(value, expected, issues):
    text = saferepr(value, 1024)
    decoded = (decode_kwargs if isinstance(value, dict) else decode_args)(text)

    if expected is not None:
        assert matches(decoded.value, expected), decoded.value
        assert [(issue.path, issue.reason) for issue in decoded.issues] == issues
    else:
        assert decoded.truncated
        assert not decoded.reconstructable


def test_nothing_is_dropped_from_a_list_with_one_bad_value():
    decoded = decode_args("('a', <Foo>, datetime.datetime(2024, 1, 2, 0, 0), 4)")

    assert len(decoded.value) == 4
    assert decoded.value[1]["original"] == "<Foo>"


def test_to_call_values_rebuilds_python_objects():
    decoded = decode_args(
        "(datetime.datetime(2024, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc), "
        "UUID('00000000-0000-0000-0000-000000000005'), Decimal('1.5'), b'ab', "
        "datetime.date(2024, 1, 2), {'k': [1]})"
    )

    assert to_call_values(decoded.value) == [
        dt.datetime(2024, 1, 2, 3, 4, 5, tzinfo=dt.UTC),
        uuid.UUID(int=5),
        decimal.Decimal("1.5"),
        b"ab",
        dt.date(2024, 1, 2),
        {"k": [1]},
    ]


def test_to_call_values_refuses_markers_with_their_path():
    with pytest.raises(PayloadError) as excinfo:
        to_call_values(decode_kwargs("{'a': [1, ...]}").value, "$.kwargs")

    assert excinfo.value.path == "$.kwargs.a[1]"


def test_to_call_values_refuses_an_invalid_typed_value():
    with pytest.raises(PayloadError) as excinfo:
        to_call_values([{"__type__": "datetime", "__value__": "not a date"}])

    assert excinfo.value.path == "$[0]"


def test_task_event_keeps_arguments_it_cannot_parse():
    from models import TaskEvent

    event = TaskEvent(
        task_id="t",
        task_name="tasks.x",
        event_type="task-received",
        timestamp=dt.datetime(2024, 1, 1, tzinfo=dt.UTC),
        args="(datetime.datetime(2024, 1, 2, 0, 0), <Foo>)",
        kwargs="<redacted>",
    )

    assert event.args[0] == {"__type__": "datetime", "__value__": "2024-01-02T00:00:00"}
    assert event.args[1]["original"] == "<Foo>"
    assert event.kwargs["original"] == "<redacted>"


# Arguments Celery cuts at every length up to their whole repr: a mapping, and a tuple whose first
# argument holds one.
CUT_KWARGS = {
    "account": "acc_8f2k",
    "amount": -4900,
    "currency": "EUR",
    "timeout": 10.5,
    "metadata": {"order": "o_1", "tags": ["a", "b"], "source_system": "web"},
}
CUT_ARGS = ({"currency": "EUR", "timeout": 10}, ["x", "yy", "zzz"], "acc_8f2k")


def _fits(decoded, original):
    """``decoded`` holds what was sent, with markers where Celery cut it."""
    if is_marker(decoded):
        return True
    if isinstance(original, dict):
        return isinstance(decoded, dict) and all(
            (key == "..." and is_marker(value)) or (key in original and _fits(value, original[key]))
            for key, value in decoded.items()
        )
    if isinstance(original, (list, tuple)):
        return isinstance(decoded, list) and all(
            is_marker(value) if index >= len(original) else _fits(value, original[index])
            for index, value in enumerate(decoded)
        )
    if isinstance(decoded, str) and isinstance(original, str) and decoded.endswith("..."):
        # The last value, cut with nothing left out after it: rule 3 needs a long text.
        return original.startswith(decoded[:-3])
    return decoded == original


@pytest.mark.parametrize(
    ("value", "decoder"),
    [(CUT_KWARGS, decode_kwargs), (CUT_ARGS, decode_args)],
    ids=["kwargs", "args"],
)
def test_every_cut_celery_makes_is_a_cut(value, decoder):
    whole = saferepr(value)
    for limit in range(1, len(whole) + 1):
        text = saferepr(value, limit)
        decoded = decoder(text)

        assert [issue.reason for issue in decoded.issues if issue.reason != T] == [], text
        assert decoded.status in ("complete", "incomplete"), text
        assert _fits(decoded.value, value), (text, decoded.value)


def test_a_mapping_an_earlier_version_kept_as_unreadable_is_read_again_as_cut():
    stored = {
        "__kanchi_placeholder__": "celery_payload_truncated",
        "reason": U,
        "message": "Kanchi could not read these keyword arguments.",
        "original": "{'account': 'acc_8f2k', 'amou...', ...}",
    }

    decoded = decode_kwargs(stored)

    assert matches(decoded.value, {"account": "acc_8f2k", "...": M(T, "...")})
    assert [(issue.path, issue.reason) for issue in decoded.issues] == [("$....", T)]


def test_keyword_arguments_stored_as_one_marker_are_read_back_as_they_are():
    stored = decode_kwargs("<redacted>").value

    decoded = decode_kwargs(stored)

    assert decoded.value == stored
    assert decoded.status == "unreadable"
