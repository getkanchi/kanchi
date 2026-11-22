"""The server's environment filter agrees with the browser's (useEnvironmentMatcher.ts).

The expected values in fixtures/environment_match_cases.json were produced by running the
frontend's matcher on each case; the last test re-runs it when Node is available, so a change
on either side that makes them disagree fails here.
"""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from ws_protocol import (
    MAX_PATTERNS,
    EnvironmentMatcher,
    InvalidEnvironment,
    matches_environment,
)

FIXTURES = Path(__file__).parent / "fixtures"
CASES_FILE = FIXTURES / "environment_match_cases.json"
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))
FRONTEND_MATCHER = (
    Path(__file__).resolve().parents[3] / "frontend/app/composables/useEnvironmentMatcher.ts"
)


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_matches_like_the_browser(case):
    environment = EnvironmentMatcher.from_message(case["environment"])

    assert matches_environment(case["target"], environment) is case["expected"]


def test_many_stars_match_in_linear_time():
    # The browser's RegExp backtracks for minutes on this; the server must not.
    environment = EnvironmentMatcher.from_message({"queue_patterns": ["*a" * 60 + "b"]})

    started = time.perf_counter()
    assert environment.matches("a" * 200, None) is False
    assert time.perf_counter() - started < 0.5


def test_equal_environments_share_one_matcher():
    first = EnvironmentMatcher.from_message({"queue_patterns": ["a*"], "id": "x", "name": "X"})
    second = EnvironmentMatcher.from_message({"queue_patterns": ["a*"], "worker_patterns": None})

    assert first is second
    assert first.as_dict() == {"queue_patterns": ["a*"], "worker_patterns": []}


@pytest.mark.parametrize(
    "environment",
    [
        "prod",
        ["prod-*"],
        {"queue_patterns": "prod-*"},
        {"worker_patterns": [1]},
        {"queue_patterns": ["x"] * (MAX_PATTERNS + 1)},
        {"queue_patterns": ["x" * 2000]},
    ],
)
def test_invalid_environments_are_refused(environment):
    with pytest.raises(InvalidEnvironment):
        EnvironmentMatcher.from_message(environment)


@pytest.mark.skipif(
    shutil.which("node") is None or not FRONTEND_MATCHER.exists(),
    reason="needs Node and the frontend sources",
)
def test_cases_still_describe_the_frontend_matcher():
    output = subprocess.run(
        [
            "node",
            str(FIXTURES / "run_frontend_env_matcher.mjs"),
            str(FRONTEND_MATCHER),
            str(CASES_FILE),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout

    assert json.loads(output) == [case["expected"] for case in CASES]
