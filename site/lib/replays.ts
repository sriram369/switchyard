import "server-only";
import fs from "node:fs";
import path from "node:path";
import { gunzipSync } from "node:zlib";
import { REPO, blob, cache, chaos, files, routerEval, runHref, type Environment, type TraceExample } from "@/lib/data";
import type { Replay, ReplayRun, ReplayStep } from "@/lib/replay-view";
import { prettyModel } from "@/lib/models";

/*
 * Requests that really went through the gateway, read from the result files in the repository.
 * Nothing is re-enacted: every duration, outcome, cost and reply comes from a recorded run. A
 * missing file drops its replay instead of inventing one.
 */

const ROLE: Record<string, string> = { primary: "Main model", secondary: "Backup model" };
const role = (target: string) => ROLE[target.split("/")[0]] ?? target;

function outageRun(title: string, example: TraceExample): ReplayRun | null {
  const log = example.access_log as { attempts?: string; latency_ms?: number; cost_usd?: number } | null | undefined;
  if (!log?.attempts || log.latency_ms == null) return null;
  const spans = example.spans.filter((s) => s.name === "switchyard.upstream_attempt");
  const steps: ReplayStep[] = log.attempts.split(", ").map((entry) => {
    const [target, outcome] = [entry.slice(0, entry.lastIndexOf("=")), entry.slice(entry.lastIndexOf("=") + 1)];
    if (outcome === "circuit_open") return { name: role(target), id: target, note: "skipped", startMs: 0, ms: 0, tone: "skipped" };
    const span = spans.shift();
    const ok = outcome === "ok";
    return {
      name: role(target),
      id: target,
      note: ok ? "answered" : "no reply, gave up",
      startMs: span?.offset_ms ?? 0,
      ms: span?.duration_ms ?? 0,
      tone: ok ? "ok" : "failed",
    };
  });
  return { title, steps, totalMs: log.latency_ms, costUsd: log.cost_usd ?? 0 };
}

function outage(): Replay | null {
  const run = chaos?.runs.find((r) => r.shape === "hang" && r.breaker);
  const find = (label: string) => run?.examples?.find((e) => e.label.startsWith(label));
  const first = find("Outage, circuit still closed");
  const later = find("Outage, circuit open");
  if (!chaos || !first || !later) return null;
  const a = outageRun("The first question after it froze", first);
  const gap = (later.sample?.start_s ?? 0) - (first.sample?.start_s ?? 0);
  const b = outageRun(`Another question, ${gap.toFixed(0)} second later`, later);
  if (!a || !b) return null;
  return {
    id: "outage",
    label: "Outage",
    summary: "The main model stopped replying. Switchyard gave up after one second and asked the backup. After a few failures it stopped trying the main model at all, so later questions did not wait.",
    models: "simulated",
    recorded: chaos.environment.date,
    commit: chaos.environment.commit,
    source: { href: runHref("chaos", "hang-breaker"), label: "The full test" },
    runs: [a, b],
  };
}

type Sample = { start_s: number; latency_ms: number; cache: string; target: string; prompt: string; request_id: string };

function gzLines<T>(rel: string): T[] {
  try {
    const text = gunzipSync(fs.readFileSync(path.join(REPO, rel))).toString("utf8");
    return text.trim().split("\n").map((l) => JSON.parse(l) as T);
  } catch {
    return [];
  }
}

function repeat(): Replay | null {
  const dir = "bench/results/raw/cache-zipf";
  const samples = gzLines<Sample>(`${dir}/samples.jsonl.gz`);
  const costs = new Map(
    gzLines<{ request_id: string; cost_usd: number }>(`${dir}/access.log.gz`).map((l) => [l.request_id, l.cost_usd]),
  );
  const hit = samples.find((s) => s.cache === "hit");
  const miss = hit && samples.find((s) => s.cache === "miss" && s.prompt === hit.prompt);
  if (!cache || !miss || !hit) return null;
  const totals = [miss, hit].map((s) => ({ ms: s.latency_ms, cost: costs.get(s.request_id) }));
  if (totals[0].cost == null || totals[1].cost == null) return null;
  return {
    id: "repeat",
    label: "Repeat",
    summary: "The first time, a model answered and Switchyard saved the reply. The second time it returned the saved reply without asking any model.",
    question: miss.prompt,
    models: "simulated",
    recorded: cache.environment.date,
    commit: cache.environment.commit,
    source: { href: runHref("cache", "zipf"), label: "The full test" },
    runs: [
      {
        title: "First time",
        steps: [{ name: role(miss.target), id: miss.target, note: "answered", startMs: 0, ms: totals[0].ms, tone: "ok" }],
        totalMs: totals[0].ms,
        costUsd: totals[0].cost,
      },
      {
        title: "Second time",
        steps: [{ name: "Saved reply", id: "exact match", note: "returned", startMs: 0, ms: totals[1].ms, tone: "saved" }],
        totalMs: totals[1].ms,
        costUsd: totals[1].cost,
      },
    ],
  };
}

type EvalAnswer = { text: string; target: string; cost_usd: number; latency_ms: number };

function real(): Replay | null {
  const rows = routerEval?.rows as { id: string; prompt: string; fast: EvalAnswer }[] | undefined;
  const row = rows?.find((r) => r.id === "p13");
  const env = routerEval as (Partial<Environment> & Record<string, unknown>) | null;
  if (!row || !env?.date || !env.commit) return null;
  const { name } = prettyModel(row.fast.target.replace(/^openrouter\//, ""));
  return {
    id: "real",
    label: "Real model",
    summary: `An ordinary question, answered by ${name} through Switchyard. The cost is what the provider billed.`,
    question: row.prompt,
    models: "real",
    recorded: env.date,
    commit: env.commit,
    source: { href: blob(files.router), label: "All 60 recorded prompts" },
    runs: [
      {
        title: "One question",
        steps: [{ name, id: row.fast.target, note: "answered", startMs: 0, ms: row.fast.latency_ms, tone: "ok" }],
        totalMs: row.fast.latency_ms,
        costUsd: row.fast.cost_usd,
        reply: row.fast.text,
      },
    ],
  };
}

/** How many questions in the frozen-model test waited out the one-second timeout before the backup answered. */
export function outageWaits(): number {
  const [from, to] = [10, 25]; // seconds; the outage window of the chaos suite
  return gzLines<Sample>("bench/results/raw/chaos-hang-breaker/samples.jsonl.gz").filter(
    (s) => s.start_s >= from && s.start_s < to && s.latency_ms >= 1000,
  ).length;
}

export function replays(): Replay[] {
  return [outage(), repeat(), real()].filter((r): r is Replay => r !== null);
}
