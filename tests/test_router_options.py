"""The published comparison of routing rules (ADR 0013) follows from the saved labels."""

from __future__ import annotations

import json
from typing import Any

import pytest

from evals import router_options as options


def test_the_saved_result_is_what_the_labels_say(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    published = json.loads(options.OUT.read_text())
    monkeypatch.setattr(options, "OUT", tmp_path / "again.json")
    options.main()
    assert json.loads(options.OUT.read_text()) == published


def test_chance_counts_the_ways_to_draw() -> None:
    assert options.chance(prompts=4, need=1, sent=2, found=1) == pytest.approx(0.5)
    assert options.chance(prompts=4, need=2, sent=1, found=0) == pytest.approx(1)
    assert options.chance(prompts=4, need=2, sent=2, found=2) == pytest.approx(1 / 6)


def test_the_interval_is_the_exact_one() -> None:
    # Known values: Clopper-Pearson for 0 of 10, 5 of 10 and 10 of 10.
    assert options.interval(0, 10) == (0.0, 0.3085)
    assert options.interval(5, 10) == (0.1871, 0.8129)
    assert options.interval(10, 10) == (0.6915, 1.0)


def row(need: bool, value: float, kind: str = "a") -> dict[str, Any]:
    return {
        "needs_smart": need,
        "category": kind,
        "prompt": f"word{value}",
        "value": value,
        "fast": {"cost_usd": 1.0},
        "smart": {"cost_usd": 3.0},
    }


def test_a_rule_is_never_learned_from_the_prompt_that_it_is_scored_on() -> None:
    rows = [row(False, 1, "a"), row(False, 2, "a"), row(True, 9, "b"), row(False, 3, "c")]
    learned = options.by_kind([*rows[:2], rows[3]])
    assert options.by_kind(rows)(rows[2]) is True
    assert learned(rows[2]) is False


def test_the_limit_with_the_most_gain_is_learned() -> None:
    rows = [row(False, 1), row(False, 2), row(True, 8), row(True, 9)]
    rule = options.by_limit(lambda r: r["value"])(rows)
    assert [rule(r) for r in rows] == [False, False, True, True]
    nothing_to_find = [row(False, 1), row(False, 2)]
    never = options.by_limit(lambda r: r["value"])(nothing_to_find)
    assert not any(map(never, nothing_to_find))
