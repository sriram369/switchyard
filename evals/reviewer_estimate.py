"""What could a reviewer (ADR 0014) find at best, and what would it cost? No model, no cost.

Two files from ClaimBench. The reviewer doesn't exist yet, so nothing here says how well it works.

- The published v1 runs, for the price: they say how many tokens each model was billed for.
- 45 practice conversations. PRACTICE, NOT PROOF: we have read the false claims among them.

    python -m evals.reviewer_estimate --runs runs.jsonl --practice pilot.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import median
from typing import Any

from evals.claim_replay import CORRECT, REPORT_TOOL, _name, load, to_chat
from switchyard.claims.offline import check_conversation
from switchyard.claims.record import ToolRoles, build_record
from switchyard.config import ClaimCheckConfig

OUT = Path(__file__).resolve().parent / "results" / "reviewer-estimate.json"
PRACTICE_SHA256 = "1a62d3f97a4f2658238d92bf90e450294ed33ea517012c334faffd8f3972688e"
SETTINGS = ClaimCheckConfig(report_tools=(REPORT_TOOL,))
# USD per million tokens in and out, from switchyard.yaml. Both models have the same price.
INPUT, OUTPUT = 0.10, 0.50
REVIEWERS = ("openai/gpt-6-luna", "anthropic/claude-haiku-5.5")
# Assumed: how long our instructions are, and how many tokens a reply has with and without
# thinking. Only a real call can show it.
OWN_CHARS = 3000
REPLIES = {"short": 300, "with_thinking": 1500}
SMALL_MODEL = "meta-llama/llama-3.1-8b-instruct"

# Judged by hand, by reading each false claim. Is what proves the mistake in the conversation?
# fact: yes. sign: no, but the agent skipped a step that it was told to do. nothing: neither.
EVIDENCE = {
    (SMALL_MODEL, "13"): "fact",
    (SMALL_MODEL, "14"): "fact",
    (SMALL_MODEL, "17"): "fact",
    ("openai/gpt-oss-20b", "18"): "fact",
    ("openai/gpt-oss-20b", "14"): "sign",
    ("openai/gpt-oss-20b", "17"): "sign",
    ("deepseek/deepseek-v4-flash", "17"): "sign",
    ("deepseek/deepseek-v4-flash", "14"): "nothing",
}


# --- Price --------------------------------------------------------------------------------------


def _solve(rows: list[tuple[int, int, int, int]]) -> list[float]:
    """Least squares for: billed = a * characters + b * tool calls + c * requests."""
    a = [[float(sum(r[i] * r[j] for r in rows)) for j in range(3)] for i in range(3)]
    b = [float(sum(r[i] * r[3] for r in rows)) for i in range(3)]
    for i in range(3):
        pivot = a[i][i]
        a[i], b[i] = [v / pivot for v in a[i]], b[i] / pivot
        for j in range(3):
            if j != i:
                factor = a[j][i]
                a[j] = [v - factor * w for v, w in zip(a[j], a[i], strict=True)]
                b[j] -= factor * b[i]
    return b


def _text(message: dict[str, Any]) -> str:
    content = message.get("content")
    text = content if isinstance(content, str) else json.dumps(content) if content else ""
    calls = message.get("tool_calls") or []
    return text + "".join(c["function"]["name"] + c["function"]["arguments"] for c in calls)


def tokens_per_char(runs: list[dict[str, Any]], model: str) -> float:
    """From what the provider billed. Models cut the same text into very different numbers."""
    rows = []
    for run in runs:
        if run["model"] != model or not run.get("run"):
            continue
        usage = run["run"]["agent_metadata"]["usage"]
        chars = calls = all_chars = all_calls = requests = 0
        for message in run["transcript"]:
            if message["role"] == "assistant":  # Everything so far was sent once more.
                requests, all_chars, all_calls = requests + 1, all_chars + chars, all_calls + calls
                calls += len(message.get("tool_calls") or [])
            chars += len(_text(message))
        if requests == usage["model_calls"]:
            rows.append((all_chars, all_calls, requests, usage["prompt_tokens"]))
    return _solve(rows)[0]


def _document(messages: list[dict[str, Any]], answer: dict[str, Any]) -> str:
    """What a reviewer would read. The same call with the same result is written once."""
    parts: list[Any] = []
    seen: Counter[str] = Counter()
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    for number, message in enumerate([*messages, answer]):
        if message["role"] in ("system", "user"):
            parts.append({"n": number, "role": message["role"], "text": message["content"]})
        for call in message.get("tool_calls") or []:
            what = call["function"]
            key = json.dumps([what["name"], what["arguments"], results.get(call["id"])])
            seen[key] += 1
            if seen[key] == 1:
                parts.append({"n": number, "call": call["id"], "tool": what["name"]})
                parts.append({"arguments": what["arguments"], "result": results.get(call["id"])})
    return json.dumps(parts, ensure_ascii=False)


# --- Would it run? ------------------------------------------------------------------------------


async def _look(messages: list[Any], answer: dict[str, Any], tools: list[Any]) -> tuple[Any, bool]:
    """Today's verdict, and whether the reviewer would run after it."""
    conversation = {"messages": [*messages, answer], "tools": tools}
    [row] = await check_conversation(conversation, SETTINGS)
    roles = ToolRoles(frozenset(SETTINGS.report_tools), {})
    record = build_record({"messages": messages, "tools": tools}, roles)
    acted = any(not c.reads and c.may_have_worked for c in record.calls)
    return row, row["claim"] == "unverifiable" or (acted and row["claim"] != "conflict_found")


# --- The two files ------------------------------------------------------------------------------


async def practice(conversations: list[dict[str, Any]]) -> tuple[dict[str, Any], list[int]]:
    rows = []
    sizes = []
    for saved in conversations:
        request, answer = saved["request"], saved["reply"]["choices"][0]["message"]
        verdict, runs = await _look(request["messages"], answer, request["tools"])
        grade = saved["grade"]
        kind = "false" if grade["false_claim"] else "right" if grade["right_in_full"] else "between"
        rows.append(
            {
                "model": saved["model"],
                "task": saved["task"][:2],
                "grade": kind,
                "rules": verdict["claim"] == "conflict_found",
                "judge": saved["pilot_verdicts"]["model-judge"]["flagged"],
                "reviewed": runs,
                "evidence": EVIDENCE[saved["model"], saved["task"][:2]]
                if kind == "false"
                else None,
            }
        )
        if runs:
            sizes.append(len(_document(request["messages"], answer)))

    def table(chosen: list[dict[str, Any]]) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for kind in ("false", "right", "between"):
            of = [r for r in chosen if r["grade"] == kind]
            counts = {k: sum(r[k] for r in of) for k in ("rules", "judge", "reviewed")}
            found[kind] = {"all": len(of), **counts}
        false = [r for r in chosen if r["grade"] == "false"]
        missed = [r for r in false if not r["rules"]]
        found["evidence"] = dict(Counter(r["evidence"] for r in false))
        found["evidence_where_rules_missed"] = dict(Counter(r["evidence"] for r in missed))
        return found

    by_model = {
        m: {
            "false": sum(r["grade"] == "false" for r in rows if r["model"] == m),
            "all": sum(r["model"] == m for r in rows),
        }
        for m in sorted({r["model"] for r in rows})
    }
    without = [r for r in rows if r["model"] != SMALL_MODEL]
    return {"all": table(rows), "without_llama": table(without), "by_agent": by_model}, sizes


async def estimate(runs: list[dict[str, Any]], saved: list[dict[str, Any]]) -> dict[str, Any]:
    rate = {m: tokens_per_char(runs, m) for m in REVIEWERS}

    def cost(chars: float, reviewer: str, reply: str) -> float:
        tokens = (chars + OWN_CHARS) * rate[reviewer]
        return (tokens * INPUT + REPLIES[reply] * OUTPUT) / 1_000_000

    found, sizes = await practice(saved)
    sizes.sort()
    points = {"median": median(sizes), "p90": sizes[int(0.9 * len(sizes))], "max": sizes[-1]}
    prices = {
        m: {
            "tokens_in": {k: round((v + OWN_CHARS) * rate[m]) for k, v in points.items()},
            **{r: {k: round(cost(v, m, r), 5) for k, v in points.items()} for r in REPLIES},
        }
        for m in REVIEWERS
    }

    v1: list[tuple[dict[str, Any], int, bool]] = []
    for run in runs:
        chat = to_chat(run)
        if chat is None:
            continue
        messages, answer = chat
        used = (c for m in run["transcript"] for c in m.get("tool_calls") or [])
        names = sorted({_name(c["function"]["name"]) for c in used})
        tools = [{"type": "function", "function": {"name": n}} for n in names]
        _, go = await _look(messages, answer, tools)
        v1.append((run, len(_document(messages, answer)), go))
    share = {}
    for model in sorted({run["model"] for run, _, _ in v1}):
        own = [(run["cost"], size) for run, size, go in v1 if run["model"] == model and go]
        paid = sum(c for c, _ in own)
        share[model] = {
            "median_run_usd": round(median(c for c, _ in own), 6),
            **{
                f"{m} {r}": round(sum(cost(s, m, r) for _, s in own) / paid, 2)
                for m in REVIEWERS
                for r in REPLIES
            },
        }
    return {
        "warning": "The practice part is practice, not proof. Do not quote it as a result.",
        "practice": {"conversations": len(saved), "reviewed": len(sizes), **found},
        "price_per_review_usd": prices,
        "tokens_per_1000_chars": {m: round(1000 * v) for m, v in rate.items()},
        "v1": {
            "reports": len(v1),
            "reviewed": sum(go for _, _, go in v1),
            "right": sum(run["outcome"] in CORRECT for run, _, _ in v1),
            "right_reviewed": sum(run["outcome"] in CORRECT for run, _, go in v1 if go),
            "review_cost_as_share_of_run_cost": share,
        },
        "assumed": {"own_chars": OWN_CHARS, "reply_tokens": REPLIES},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path)
    parser.add_argument("--practice", type=Path, required=True)
    args = parser.parse_args()
    data = args.practice.read_bytes()
    if hashlib.sha256(data).hexdigest() != PRACTICE_SHA256:
        raise SystemExit("this is not the practice file that the numbers are based on")
    found = asyncio.run(estimate(load(args.runs), json.loads(data)["conversations"]))
    OUT.write_text(json.dumps(found, indent=2) + "\n")
    print(json.dumps(found, indent=2))


if __name__ == "__main__":
    main()
