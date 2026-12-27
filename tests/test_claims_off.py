"""With the check off, the gateway behaves byte for byte as the v0.1.0 release did."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from golden.cases import run_cases

GOLDEN = json.loads((Path(__file__).parent / "golden" / "v0_1_0.json").read_text())


@pytest.mark.parametrize(
    "headers",
    [{}, {"x-switchyard-verify": "off"}, {"x-switchyard-verify": ""}],
    ids=["no header", "off", "empty"],
)
async def test_off_matches_the_release(headers: dict[str, str]) -> None:
    now = await run_cases(headers)
    assert now.keys() == GOLDEN.keys()
    for name, recorded in GOLDEN.items():
        if name == "stream":
            continue  # v0.1.0 refused to stream. Since ADR 0009 it works: see test_streaming.py.
        # Through JSON text, so that key order and number formats count as well.
        assert json.dumps(now[name]) == json.dumps(recorded), name


async def test_the_recording_would_notice_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    now = await run_cases({"x-switchyard-verify": "observe"})
    assert now["agent turn"] != GOLDEN["agent turn"]
