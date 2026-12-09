"""A version 1 client receives exactly the frames it received before protocol version 2."""

import asyncio
import json

from connection_manager import ConnectionManager
from tests.unit import ws_v1_scenario as scenario


def test_v1_frames_are_unchanged():
    golden = json.loads(scenario.GOLDEN.read_text())

    frames = asyncio.run(scenario.capture(ConnectionManager))

    assert frames == golden
