"""The CI benchmark gate, run on small hand-built result files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bench.check import main

SUMMARY = {"error_rate": 0.0, "p50_ms": 50.0}


def write(tmp: Path, overhead_rows: list[dict[str, Any]], **chaos_outage: float) -> Path:
    (tmp / "overhead.json").write_text(json.dumps({"rows": overhead_rows}))
    (tmp / "cache.json").write_text(json.dumps({"hit_rate": 0.7, "hit": {"p50_ms": 0.5}}))
    outage = {**SUMMARY, **chaos_outage}
    run = {"id": "chaos-hang-breaker", "breaker": True, "phases": {"outage": outage}}
    (tmp / "chaos.json").write_text(json.dumps({"runs": [run]}))
    return tmp


def row(variant: str, rps: float, c: int = 32) -> dict[str, Any]:
    return {"variant": variant, "concurrency": c, "throughput_rps": rps, "error_rate": 0.0}


def test_passes_healthy_results(tmp_path: Path) -> None:
    rows = [row("direct", 600), row("gateway (memory state)", 590)]
    assert main(write(tmp_path, rows)) == 0


def test_each_gateway_variant_is_checked_against_direct(tmp_path: Path) -> None:
    # The memory row regressed; a healthy shared-state row must not hide it.
    rows = [
        row("direct", 600),
        row("gateway (memory state)", 100),
        row("gateway (Redis + Postgres state)", 580),
    ]
    assert main(write(tmp_path, rows)) == 1


@pytest.mark.parametrize("outage", [{"error_rate": 0.05}, {"p50_ms": 2000.0}])
def test_failover_regressions_fail(tmp_path: Path, outage: dict[str, float]) -> None:
    rows = [row("direct", 600), row("gateway (memory state)", 590)]
    assert main(write(tmp_path, rows, **outage)) == 1
