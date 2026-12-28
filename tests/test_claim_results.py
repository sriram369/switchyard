"""The held-out result is told fairly: never the headline without the count for the other models."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]
RESULTS = ROOT / "site/content/claim-results.json"
PAGES = [ROOT / "README.md", ROOT / "DESIGN.md", *sorted((ROOT / "docs").rglob("*.md"))]


def test_no_paragraph_or_table_shows_the_headline_alone() -> None:
    conditions = json.loads(RESULTS.read_text())["conditions"]
    pairs = [conditions[name]["false_claims"] for name in ("none", "enforce")]
    headline = {str(pair["all"]) for pair in pairs}
    others = {str(pair["without_weakest"]) for pair in pairs}
    shown = 0
    for page in PAGES:
        for block in re.split(r"\n\s*\n", page.read_text()):
            numbers = set(re.findall(r"(?<![\d.,$-])\d+(?![\d%]|[.,]\d)", block))
            if headline <= numbers:
                shown += 1
                assert others <= numbers, f"{page.name} shows the headline alone:\n{block}"
    assert shown >= 4


def test_the_link_to_the_run_is_filled_in_everywhere_or_nowhere() -> None:
    waiting = [
        p.name
        for p in [RESULTS, *PAGES]
        if "(HELD_OUT_LINK)" in (t := p.read_text()) or '"HELD_OUT_' in t
    ]
    assert waiting in (
        [],
        [RESULTS.name, "0008-claim-check.md", "0014-reviewer.md", "claim-check.md"],
    )
