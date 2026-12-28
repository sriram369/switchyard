"""examples/rollout/: the steps that the website shows for a live app. Each one is a valid config,
and undoing a step is nothing more than removing its lines."""

from __future__ import annotations

from pathlib import Path

from switchyard.config import load_config

FOLDER = Path(__file__).resolve().parents[1] / "examples" / "rollout"
STEPS = sorted(FOLDER.glob("*.yaml"))


def lines(path: Path) -> list[str]:
    return [line for line in path.read_text().splitlines() if not line.startswith("#")]


def test_each_step_changes_one_thing() -> None:
    watch, backup, limit = map(load_config, STEPS)
    today = watch.routes["support"].targets
    assert len(today) == 1  # Nothing to switch to.
    assert backup.routes["support"].targets[:1] == today
    assert len(backup.routes["support"].targets) == 2
    assert limit.routes == backup.routes
    assert not backup.auth.client_limits
    assert limit.auth.client_limits["support-app"].daily_budget_usd == 20


def test_undoing_a_step_is_removing_its_lines() -> None:
    for before, after in zip(map(lines, STEPS), map(lines, STEPS[1:]), strict=False):
        added = len(after) - len(before)
        assert added > 0
        assert any(after[:i] + after[i + added :] == before for i in range(len(after)))
