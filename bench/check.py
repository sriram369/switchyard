"""Regression gates over a results directory. CI runs `run_all --quick` and then this.

The thresholds are deliberately loose (CI runners are noisy and shared); they catch real
regressions like a pool bottleneck or a broken breaker, not 5% drifts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(results: Path) -> int:
    failures: list[str] = []

    overhead = json.loads((results / "overhead.json").read_text())
    # Keyed by the full variant name: "gateway (memory state)" and "gateway (Redis + Postgres
    # state)" are separate rows and each is checked against direct.
    rows = {(r["variant"], r["concurrency"]): r for r in overhead["rows"]}
    for (variant, c), row in rows.items():
        if row["error_rate"] > 0:
            failures.append(f"overhead {variant} c={c}: error rate {row['error_rate']}")
        direct = rows.get(("direct", c))
        too_slow = direct and row["throughput_rps"] < 0.7 * direct["throughput_rps"]
        if variant != "direct" and direct and too_slow:
            failures.append(
                f"throughput at c={c}: {variant} {row['throughput_rps']} req/s is under 70% "
                f"of direct {direct['throughput_rps']} req/s"
            )
    if not any(v != "direct" for v, _ in rows):
        failures.append("overhead results have no gateway rows")

    cache = json.loads((results / "cache.json").read_text())
    if cache["hit_rate"] < 0.3:
        failures.append(f"cache hit rate {cache['hit_rate']} is under 0.3")
    if cache["hit"]["p50_ms"] > 10:
        failures.append(f"cache hit p50 {cache['hit']['p50_ms']} ms is over 10 ms")

    chaos = json.loads((results / "chaos.json").read_text())
    for run in chaos["runs"]:
        outage = run["phases"]["outage"]
        if outage["error_rate"] > 0.01:
            failures.append(f"{run['id']}: {outage['error_rate']:.1%} errors during the outage")
        if run["breaker"] and outage["p50_ms"] > 500:
            failures.append(f"{run['id']}: outage p50 {outage['p50_ms']} ms; breaker not opening?")

    for failure in failures:
        print(f"FAIL {failure}")
    print("bench gates passed" if not failures else f"{len(failures)} bench gate(s) failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "bench/results")))
