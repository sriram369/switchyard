import "server-only";
import { chaos, read, readJson, runHref } from "@/lib/data";
import type { Ride, SwitchTest } from "@/lib/home-view";
import { prettyModel } from "@/lib/models";
import { outageWaits } from "@/lib/replays";

/*
 * What the homepage shows, read from recorded runs and real files at build time. If a recording is
 * missing the build stops: a homepage with a made-up or empty number must not go live.
 */

function need<T>(value: T | null | undefined, what: string): T {
  if (value == null) throw new Error(`The homepage needs ${what}, and it is missing.`);
  return value;
}

/* ---------- The switch: four requests from the test that froze the main model ---------- */

export function switchTest(): SwitchTest {
  const run = need(chaos?.runs.find((r) => r.shape === "hang" && r.breaker), "the frozen-model test");
  const ride = (label: string): Ride & { startS: number } => {
    const example = need(run.examples?.find((e) => e.label.startsWith(label)), `the request "${label}"`);
    const log = example.access_log as { attempts?: string; latency_ms?: number } | null | undefined;
    const waited = example.spans.find((s) => s.attributes?.["switchyard.outcome"] === "error")?.duration_ms;
    return {
      totalMs: need(log?.latency_ms, `the time of "${label}"`),
      waitedMs: waited ?? 0,
      startS: need(example.sample?.start_s, `the start of "${label}"`),
    };
  };
  const first = ride("Outage, circuit still closed");
  const later = ride("Outage, circuit open");
  return {
    healthy: ride("Healthy"),
    first,
    later,
    recovered: ride("Recovered"),
    secondsBetween: Math.round(later.startS - first.startS),
    answered: run.phases.outage.ok,
    waited: outageWaits(),
    asked: run.phases.outage.requests,
    date: need(chaos, "the frozen-model test").environment.date,
    href: runHref("chaos", "hang-breaker"),
  };
}

/* ---------- One real answer, and its repeat, from the recorded setup by a coding agent ---------- */

const TRANSCRIPT = "docs/evidence/fresh-agent-2026-12-10/transcript.jsonl";

export function realAnswer() {
  const line = (read(TRANSCRIPT) ?? "").split("\n").find((l) => l.includes('"tool_result"') && l.includes("--- request 1\\n"));
  type Entry = { message: { content: { content: string }[] } };
  const output = (JSON.parse(need(line, "the recorded answer")) as Entry).message.content[0].content;
  const [first, repeat, usage] = output.split(/--- (?:request \d|usage)\n/).slice(1);
  const header = (text: string, name: string) =>
    need(new RegExp(`^x-switchyard-${name}: (.*?)\\r?$`, "m").exec(text)?.[1], `the header ${name}`);
  const target = header(first, "target");
  return {
    model: prettyModel(target.replace(/^openrouter\//, "")).name,
    target,
    cost: header(first, "cost-usd"),
    feature: Object.keys((JSON.parse(usage) as { data: Record<string, unknown> }).data)[0],
    repeat: { cache: header(repeat, "cache"), costUsd: Number(header(repeat, "cost-usd")) },
    source: "docs/evidence/fresh-agent-2026-12-10",
  };
}

/* ---------- The steps for a live app (examples/rollout, checked by tests/test_rollout.py) ---------- */

export function rolloutLines(): { watch: string[]; backup: string[]; limit: string[] } {
  const [watch, backup, limit] = ["1-watch", "2-backup", "3-limit"].map((name) =>
    need(read(`examples/rollout/${name}.yaml`), `examples/rollout/${name}.yaml`)
      .trimEnd()
      .split("\n")
      .filter((l) => !l.startsWith("#")),
  );
  const added = (before: string[], after: string[]) => {
    const at = after.findIndex((l, i) => l !== before[i]);
    return after.slice(at, at + after.length - before.length);
  };
  return { watch: watch.slice(watch.indexOf("routes:") + 1), backup: added(watch, backup), limit: added(backup, limit) };
}

/* ---------- The slow connection pool (ADR 0003) ---------- */

type Oha = { metrics: { requests_per_sec: number; latency_ms: { p99: number } } };

export function poolStory() {
  const [before, after] = ["httpx", "aiohttp"].map((client) => {
    const file = `bench/results/adr-0003/${client}-c128.oha.json`;
    const { metrics } = need(readJson<Oha>(file), file);
    return { perSecond: metrics.requests_per_sec, slowestMs: metrics.latency_ms.p99 };
  });
  return { before, after };
}
