"""Does `auto` routing send the right requests to the expensive model?

Ground truth comes from outcomes, not hand labels: every prompt is answered by both `fast` and
`smart`, and a judge from a third vendor compares the two answers blind, in random order. A
prompt "needs smart" only when the judge prefers the smart answer. Then:

  - router accuracy:  does the rule-based score agree with that ground truth?
  - policy quality:   share of prompts whose served answer is at least as good as smart's
  - policy cost:      what each policy (always fast, always smart, auto) would have spent

All traffic goes through a local Switchyard gateway, so the eval also exercises the gateway.

    OPENROUTER_API_KEY=... python -m evals.router_eval   # about $0.70, a few minutes
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import os
import random
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import aiohttp

from switchyard.config import load_config
from switchyard.router import score_difficulty

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "evals"


def _free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


PORT = _free_port()
URL = f"http://127.0.0.1:{PORT}/v1/chat/completions"
MAX_TOKENS = 2000
# Claude 5.5 models reason before answering, and reasoning tokens count against max_tokens.
# At 600 tokens a first run truncated or emptied 25 of 60 answers. Low effort keeps the
# comparison about the answer, and truncated rows are excluded and counted, never scored.
REASONING = {"effort": "low"}
JUDGE_MODEL = "openai/gpt-4.1"  # Must match the judge route in evals/gateway.yaml.
SEED = 20261209

JUDGE_PROMPT = """You are grading two answers to the same request. Judge correctness first, then \
completeness for what was asked, then clarity. Length is not a virtue: a short correct answer \
beats a long one with the same content. Ignore formatting differences.

Request:
<request>
{prompt}
</request>

Answer A:
<answer_a>
{a}
</answer_a>

Answer B:
<answer_b>
{b}
</answer_b>

Reply with only a JSON object: {{"winner": "A" | "B" | "tie", "reason": "<one sentence>"}}. \
Say "tie" when both are correct and adequate for the request, even if one is more polished."""


async def call(
    session: aiohttp.ClientSession, key: str, route: str, content: str, max_tokens: int
) -> dict[str, Any]:
    body = {
        "model": route,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "reasoning": REASONING,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "x-switchyard-feature": "router-eval",
        "x-switchyard-cache": "bypass",
    }
    started = time.perf_counter()
    async with session.post(URL, json=body, headers=headers) as r:
        data = await r.json()
        if r.status != 200:
            raise RuntimeError(f"{route}: HTTP {r.status}: {data}")
        return {
            "text": data["choices"][0]["message"].get("content") or "",
            "finish_reason": data["choices"][0].get("finish_reason"),
            "target": r.headers["x-switchyard-target"],
            "cost_usd": float(r.headers["x-switchyard-cost-usd"]),
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "completion_tokens": data.get("usage", {}).get("completion_tokens"),
        }


def parse_verdict(text: str) -> dict[str, str]:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError(f"judge did not return JSON: {text[:200]}")
    verdict = json.loads(match.group(0))
    if verdict.get("winner") not in ("A", "B", "tie"):
        raise ValueError(f"bad verdict: {verdict}")
    return {"winner": verdict["winner"], "reason": str(verdict.get("reason", ""))}


async def evaluate(
    session: aiohttp.ClientSession,
    key: str,
    item: dict[str, Any],
    threshold: float,
    rng: random.Random,
) -> dict[str, Any]:
    score, signals = score_difficulty({"messages": [{"role": "user", "content": item["prompt"]}]})
    auto_route = "smart" if score >= threshold else "fast"
    fast, smart = await asyncio.gather(
        call(session, key, "fast", item["prompt"], MAX_TOKENS),
        call(session, key, "smart", item["prompt"], MAX_TOKENS),
    )
    smart_is_a = rng.random() < 0.5
    complete = all(x["finish_reason"] == "stop" and x["text"].strip() for x in (fast, smart))
    if not complete:
        return {**item, "auto": {"route": auto_route, "score": round(score, 2), "signals": signals},
                "fast": fast, "smart": smart, "judge": None, "needs_smart": None,
                "excluded": "an answer was truncated or empty"}  # fmt: skip
    a, b = (smart, fast) if smart_is_a else (fast, smart)
    judge = await call(
        session,
        key,
        "judge",
        JUDGE_PROMPT.format(prompt=item["prompt"], a=a["text"], b=b["text"]),
        200,
    )
    verdict = parse_verdict(judge["text"])
    if verdict["winner"] == "tie":
        preferred = "tie"
    else:
        preferred = "smart" if (verdict["winner"] == "A") == smart_is_a else "fast"
    return {
        **item,
        "auto": {"route": auto_route, "score": round(score, 2), "signals": signals},
        "fast": fast,
        "smart": smart,
        "judge": {**verdict, "smart_was": "A" if smart_is_a else "B", "preferred": preferred,
                  "cost_usd": judge["cost_usd"], "target": judge["target"]},
        "needs_smart": preferred == "smart",
        "excluded": None,
    }  # fmt: skip


def summarize(all_rows: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [r for r in all_rows if not r["excluded"]]
    n = len(rows)
    needs = [r["needs_smart"] for r in rows]
    routed_smart = [r["auto"]["route"] == "smart" for r in rows]
    tp = sum(a and b for a, b in zip(routed_smart, needs, strict=True))
    fp = sum(a and not b for a, b in zip(routed_smart, needs, strict=True))
    fn = sum(not a and b for a, b in zip(routed_smart, needs, strict=True))
    tn = n - tp - fp - fn
    cost_fast = sum(r["fast"]["cost_usd"] for r in rows)
    cost_smart = sum(r["smart"]["cost_usd"] for r in rows)
    cost_auto = sum(r[r["auto"]["route"]]["cost_usd"] for r in rows)
    cost_oracle = sum(r["smart" if r["needs_smart"] else "fast"]["cost_usd"] for r in rows)

    def quality(chose_smart: list[bool]) -> float:
        # The served answer is as good as smart's unless we served fast where smart was better.
        ok = sum(1 for c, need in zip(chose_smart, needs, strict=True) if c or not need)
        return round(ok / n, 4)

    policies = {
        "always_fast": {"cost_usd": cost_fast, "quality": quality([False] * n)},
        "always_smart": {"cost_usd": cost_smart, "quality": 1.0},
        "auto": {"cost_usd": cost_auto, "quality": quality(routed_smart)},
        "oracle": {"cost_usd": cost_oracle, "quality": 1.0},
    }
    for p in policies.values():
        p["cost_usd"] = round(p["cost_usd"], 6)
        p["cost_vs_always_smart"] = round(p["cost_usd"] / cost_smart, 4) if cost_smart else None
    by_category: dict[str, dict[str, int]] = {}
    for r in rows:
        c = by_category.setdefault(
            r["category"], {"prompts": 0, "needs_smart": 0, "routed_smart": 0}
        )
        c["prompts"] += 1
        c["needs_smart"] += r["needs_smart"]
        c["routed_smart"] += r["auto"]["route"] == "smart"
    return {
        "prompts": len(all_rows),
        "scored": n,
        "excluded": len(all_rows) - n,
        "needs_smart": sum(needs),
        "judge_preferences": {
            k: sum(r["judge"]["preferred"] == k for r in rows) for k in ("smart", "fast", "tie")
        },
        "router": {
            "accuracy": round((tp + tn) / n, 4),
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        },
        "policies": policies,
        "by_category": by_category,
        # Everything the eval paid for, including the model calls of excluded prompts.
        "eval_cost_usd": round(
            sum(r["fast"]["cost_usd"] + r["smart"]["cost_usd"] for r in all_rows)
            + sum(r["judge"]["cost_usd"] for r in rows),
            4,
        ),
    }


async def main_async(key: str) -> None:
    items = [json.loads(line) for line in (HERE / "router_prompts.jsonl").read_text().splitlines()]
    threshold = load_config(HERE / "gateway.yaml").auto.threshold  # type: ignore[union-attr]
    rng = random.Random(SEED)
    rngs = [random.Random(rng.random()) for _ in items]
    limit = asyncio.Semaphore(6)
    timeout = aiohttp.ClientTimeout(total=180)
    async with aiohttp.ClientSession(timeout=timeout) as session:

        async def one(item: dict[str, Any], r: random.Random) -> dict[str, Any]:
            async with limit:
                row = await evaluate(session, key, item, threshold, r)
                verdict = row["judge"]["preferred"] if row["judge"] else row["excluded"]
                print(f"  {row['id']} {row['category']:12} auto={row['auto']['route']:5} "
                      f"judge={verdict}", flush=True)  # fmt: skip
                return row

        rows = await asyncio.gather(*(one(i, r) for i, r in zip(items, rngs, strict=True)))
    commit = subprocess.run(  # noqa: ASYNC221 - once, after all requests finished
        ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    result = {
        "date": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "commit": commit,
        "command": "make eval-router",
        "method": __doc__,
        "models": {
            "fast": rows[0]["fast"]["target"],
            "smart": rows[0]["smart"]["target"],
            # The first prompt may be excluded (no judge call), so look for a judged row.
            "judge": next(
                (r["judge"]["target"] for r in rows if r["judge"]), f"openrouter/{JUDGE_MODEL}"
            ),
        },
        "threshold": threshold,
        "max_tokens": MAX_TOKENS,
        "summary": summarize(list(rows)),
        "rows": list(rows),
    }
    out = HERE / "results" / "router.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))


def main() -> None:
    if not os.environ.get("OPENROUTER_API_KEY"):
        sys.exit("set OPENROUTER_API_KEY (e.g. `set -a; . ~/.config/openrouter/env; set +a`)")
    key = "sk-eval-" + secrets.token_hex(16)
    env = {
        **os.environ,
        "SWITCHYARD_API_KEYS": f"router-eval:{key}",
        "SWITCHYARD_LOG_LEVEL": "WARNING",
    }
    gateway = subprocess.Popen(
        [sys.executable, "-m", "switchyard.cli", "serve", "--config", str(HERE / "gateway.yaml"),
         "--port", str(PORT)],
        cwd=ROOT, env=env,
    )  # fmt: skip
    try:
        for _ in range(100):
            try:
                import urllib.request

                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        asyncio.run(main_async(key))
    finally:
        gateway.terminate()
        gateway.wait(10)


if __name__ == "__main__":
    main()
