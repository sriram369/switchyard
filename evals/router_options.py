"""Is there a simple rule that beats always using the cheap model? Free: it uses saved labels only.

`router_eval` answered 58 prompts with both models and saved which answer a blind judge preferred.
This script tries a few simple ways to pick the model for each prompt and scores them **held back**:
the rule for a prompt is learned from the other 57, never from the prompt itself. A rule may look
perfect on the prompts it was made from, and that number is shown next to it.

A rule has to beat chance. Sending 10% of the money's worth of prompts to the expensive model at
random also finds 10% of the prompts that need it. So a rule learns the limit with the largest

    gain = share of the prompts that need it which it finds - share of the extra money it spends

and `chance` is how often random picks of the same size would find at least as many.

    python -m evals.router_options   # writes evals/results/router-options.json
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from math import comb
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
LABELS = HERE / "results" / "router.json"
OUT = HERE / "results" / "router-options.json"

Row = dict[str, Any]
Rule = Callable[[Row], bool]  # True: use the expensive model.
Learner = Callable[[list[Row]], Rule]


def extra_cost(row: Row) -> float:
    return float(row["smart"]["cost_usd"] - row["fast"]["cost_usd"])


def gain(rows: list[Row], rule: Rule) -> float:
    need = sum(r["needs_smart"] for r in rows)
    found = sum(r["needs_smart"] for r in rows if rule(r))
    spent = sum(extra_cost(r) for r in rows if rule(r)) / sum(map(extra_cost, rows))
    return (found / need if need else 0.0) - spent


def by_limit(value: Callable[[Row], float]) -> Learner:
    """Use the expensive model from some value on. Learns the limit, which may be "never"."""

    def learn(rows: list[Row]) -> Rule:
        def above(limit: float) -> Rule:
            return lambda r: value(r) >= limit

        limits = [float("inf"), *sorted({value(r) for r in rows}, reverse=True)]
        # `max` keeps the first of equals, which is the cheapest.
        return above(max(limits, key=lambda limit: gain(rows, above(limit))))

    return learn


def by_kind(rows: list[Row]) -> Rule:
    kinds = {r["category"] for r in rows if r["needs_smart"]}
    return lambda r: r["category"] in kinds


def words(row: Row) -> set[str]:
    return set(re.findall(r"\w+", row["prompt"].lower()))


def by_neighbor(rows: list[Row]) -> Rule:
    def alike(a: Row, b: Row) -> float:
        return len(words(a) & words(b)) / len(words(a) | words(b))

    return lambda r: bool(max(rows, key=lambda other: alike(r, other))["needs_smart"])


OPTIONS: dict[str, tuple[str, Learner]] = {
    "always_cheap": ("Always the cheap model", lambda _: lambda r: False),
    "auto": (
        "The `auto` rule as shipped, limit 0.5",
        lambda _: lambda r: r["auto"]["route"] == "smart",
    ),
    "score": ("The score of `auto`, limit learned", by_limit(lambda r: r["auto"]["score"])),
    "length": ("Length of the prompt, limit learned", by_limit(lambda r: len(r["prompt"]))),
    "kind": ("Kind of task, labeled by hand", by_kind),
    "neighbor": ("Same as the most similar known prompt", by_neighbor),
    "always_expensive": ("Always the expensive model", lambda _: lambda r: True),
}


def chance(prompts: int, need: int, sent: int, found: int) -> float:
    """How often `sent` random prompts contain at least `found` of the `need` that matter."""
    possible = range(found, min(need, sent) + 1)
    ways = sum(comb(need, k) * comb(prompts - need, sent - k) for k in possible)
    return ways / comb(prompts, sent)


def interval(hits: int, of: int) -> tuple[float, float]:
    """The exact (Clopper-Pearson) 95% interval for a share."""

    def at_most(k: int, p: float) -> float:
        return sum(comb(of, i) * p**i * (1 - p) ** (of - i) for i in range(k + 1))

    def solve(too_low: Callable[[float], bool]) -> float:
        low, high = 0.0, 1.0
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if too_low(middle) else (low, middle)
        return low

    lower = 0.0 if hits == 0 else solve(lambda p: 1 - at_most(hits - 1, p) < 0.025)
    upper = 1.0 if hits == of else solve(lambda p: at_most(hits, p) > 0.025)
    return round(lower, 4), round(upper, 4)


def score(rows: list[Row], choices: list[bool]) -> dict[str, Any]:
    need = [r["needs_smart"] for r in rows]
    sent, found = sum(choices), sum(c and n for c, n in zip(choices, need, strict=True))
    cost = sum(r["smart" if c else "fast"]["cost_usd"] for r, c in zip(rows, choices, strict=True))
    missed = sum(need) - found
    return {
        "sent_to_expensive": sent,
        "found": found,
        "as_good": len(rows) - missed,
        "as_good_interval": interval(len(rows) - missed, len(rows)),
        "cost_usd": round(cost, 6),
        "chance": round(chance(len(rows), sum(need), sent, found), 4),
    }


def compare(rows: list[Row]) -> dict[str, Any]:
    result = {}
    for name, (label, learn) in OPTIONS.items():
        held_back = [learn(rows[:i] + rows[i + 1 :])(row) for i, row in enumerate(rows)]
        seen = [bool(c) for c in map(learn(rows), rows)]
        result[name] = {
            "label": label,
            "held_back": score(rows, held_back),
            "on_its_own_prompts": score(rows, seen),
        }
    return result


def main() -> None:
    saved = json.loads(LABELS.read_text())
    rows = [r for r in saved["rows"] if not r["excluded"]]
    need = [r for r in rows if r["needs_smart"]]
    result = {
        "source": "evals/results/router.json",
        "command": "python -m evals.router_options",
        "models": saved["models"],
        "prompts": len(rows),
        "need_expensive": {
            "count": len(need),
            "interval": interval(len(need), len(rows)),
            "ids": [r["id"] for r in need],
        },
        "judge_preferred": saved["summary"]["judge_preferences"],
        "options": compare(rows),
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    for option in result["options"].values():
        for name in ("held_back", "on_its_own_prompts"):
            r = option[name]
            print(
                f"{option['label']:40} {name:19} sent {r['sent_to_expensive']:2}"
                f"  found {r['found']}/{len(need)}  as good {r['as_good']}/{len(rows)}"
                f"  ${r['cost_usd']:.4f}  chance {r['chance']:.2f}"
            )


if __name__ == "__main__":
    main()
