import "server-only";
import fs from "node:fs";
import path from "node:path";

/*
 * Everything the site says about Switchyard is read from the repository at build time:
 * benchmark results, gateway config, router weights, ADRs and which files exist.
 * Nothing here is a hand-typed result. A missing file becomes a "pending" state in the UI.
 */

/** The public address, printed in prompts and metadata. Never the address the page is opened from. */
export const SITE = (process.env.NEXT_PUBLIC_SITE_URL || "https://switchyard-llm.vercel.app").replace(/\/+$/, "");
export const REPO = path.resolve(process.cwd(), "..");
export const GITHUB = "https://github.com/sriram369/switchyard";
export const CLAIMBENCH = "https://github.com/sriram369/claimbench";
export const CLAIMBENCH_SITE = "https://claimbench-lake.vercel.app";
export const blob = (rel: string) => `${GITHUB}/blob/main/${rel}`;
export const tree = (rel: string) => `${GITHUB}/tree/main/${rel}`;

export function read(rel: string): string | null {
  try {
    return fs.readFileSync(path.join(REPO, rel), "utf8");
  } catch {
    return null;
  }
}

export function readJson<T>(rel: string): T | null {
  const text = read(rel);
  if (text == null) return null;
  try {
    return JSON.parse(text) as T;
  } catch {
    return null;
  }
}

export function exists(rel: string): boolean {
  return fs.existsSync(path.join(REPO, rel));
}

function listDir(rel: string): string[] {
  try {
    return fs.readdirSync(path.join(REPO, rel)).sort();
  } catch {
    return [];
  }
}

/* ---------- Result shapes (bench/run_all.py) ---------- */

export type Environment = {
  date: string;
  commit: string;
  machine: string;
  cpus: number;
  python: string;
  note: string;
  memory_gb?: number;
  os?: string;
};

/** Raw files a run wrote, repo-relative: samples, access log, gateway config, spans */
export type RunFiles = Partial<Record<"samples" | "access" | "config" | "spans", string>> & Record<string, string>;
type RunMeta = { id?: string; command?: string; files?: RunFiles };

export type Summary = {
  requests: number;
  ok: number;
  error_rate: number;
  throughput_rps: number;
  p50_ms: number | null;
  p95_ms: number | null;
  p99_ms: number | null;
  max_ms: number | null;
};

export type OverheadRow = Summary & RunMeta & { variant: string; concurrency: number };
export type Overhead = {
  environment: Environment;
  upstream_latency_ms: number;
  load_generator?: string;
  command?: string;
  rows: OverheadRow[];
};

export type CacheResult = RunMeta & {
  environment: Environment;
  workload: string;
  distinct_prompts: number;
  requests: number;
  hit_rate: number;
  upstream_calls: number;
  cost_without_cache_usd: number;
  cost_with_cache_usd: number;
  saved_fraction: number;
  hit: Summary;
  miss: Summary;
  overall: Summary;
};

export type TimelinePoint = {
  t: number;
  requests: number;
  errors: number;
  p50_ms: number | null;
  p99_ms: number | null;
  targets: Record<string, number>;
};

export type TraceSpan = {
  name: string;
  offset_ms: number;
  start_ns?: number;
  end_ns?: number;
  duration_ms?: number;
  attributes?: Record<string, unknown>;
  status?: unknown;
};

export type TraceExample = {
  label: string;
  sample?: { latency_ms?: number; status?: number; target?: string; start_s?: number };
  access_log?: Record<string, unknown> | null;
  spans: TraceSpan[];
};

export type ChaosRun = RunMeta & {
  examples?: TraceExample[];
  shape: "hang" | "kill";
  breaker: boolean;
  rate_rps: number;
  events: { t: number; event: string }[];
  phases: { before: Summary; outage: Summary; after: Summary };
  overall: Summary;
  timeline: TimelinePoint[];
};
export type Chaos = { environment: Environment; upstream_latency_ms?: number; runs: ChaosRun[] };

export type RouterEval = Record<string, unknown> & { environment?: Environment };

type RuleScore = { sent_to_expensive: number; found: number; as_good: number; cost_usd: number; chance: number };

/** evals/router_options.py: simple rules for picking a model, scored on prompts they had not seen. */
export type RouterOptions = {
  prompts: number;
  need_expensive: { count: number };
  options: Record<string, { label: string; held_back: RuleScore; on_its_own_prompts: RuleScore }>;
};

export const files = {
  overhead: "bench/results/overhead.json",
  cache: "bench/results/cache.json",
  chaos: "bench/results/chaos.json",
  router: "evals/results/router.json",
  routerOptions: "evals/results/router-options.json",
} as const;

// Read once per build, at module scope, so every page sees the same numbers.
export const overhead = readJson<Overhead>(files.overhead);
export const cache = readJson<CacheResult>(files.cache);
export const chaos = readJson<Chaos>(files.chaos);
export const routerEval = readJson<RouterEval>(files.router);
export const routerOptions = readJson<RouterOptions>(files.routerOptions);

/* ---------- Drill-down catalogue ---------- */

export type Suite = "overhead" | "cache" | "chaos";

export type RunRef = {
  suite: Suite;
  slug: string;
  title: string;
  /** False when the result file or this run inside it does not exist yet */
  ready: boolean;
};

export const variantSlug = (variant: string) =>
  variant
    .replace(/^gateway\s*/i, "")
    .replace(/[()+]/g, " ")
    .trim()
    .toLowerCase()
    .replace(/\s+/g, "-") || "gateway";

export const chaosSlug = (run: Pick<ChaosRun, "shape" | "breaker">) =>
  `${run.shape}-${run.breaker ? "breaker" : "no-breaker"}`;

export const chaosTitle = (run: Pick<ChaosRun, "shape" | "breaker">) =>
  `Primary ${run.shape === "hang" ? "hangs" : "is killed"}, breaker ${run.breaker ? "on" : "off"}`;

// The runs bench/run_all.py produces. Listed up front so their pages exist (as "pending")
// before the result files do, and links never break.
const EXPECTED_CHAOS: Pick<ChaosRun, "shape" | "breaker">[] = [
  { shape: "hang", breaker: true },
  { shape: "hang", breaker: false },
  { shape: "kill", breaker: true },
];

export function runCatalogue(): RunRef[] {
  const refs: RunRef[] = [];
  const variants = new Set(["gateway (memory state)"]);
  overhead?.rows.forEach((r) => r.variant !== "direct" && variants.add(r.variant));
  for (const v of variants) {
    refs.push({
      suite: "overhead",
      slug: variantSlug(v),
      title: `Direct vs ${v}`,
      ready: Boolean(overhead?.rows.some((r) => r.variant === v)),
    });
  }
  refs.push({ suite: "cache", slug: "zipf", title: "Exact cache on a Zipf workload", ready: Boolean(cache) });
  const seen = new Set<string>();
  for (const run of [...EXPECTED_CHAOS, ...(chaos?.runs ?? [])]) {
    const slug = chaosSlug(run);
    if (seen.has(slug)) continue;
    seen.add(slug);
    refs.push({
      suite: "chaos",
      slug,
      title: chaosTitle(run),
      ready: Boolean(chaos?.runs.some((r) => chaosSlug(r) === slug)),
    });
  }
  return refs;
}

export const runHref = (suite: Suite, slug: string) => `/results/${suite}/${slug}`;

/* ---------- Gateway config (switchyard.yaml) ---------- */

/** Prices are US dollars for a million tokens. */
export type Target = { route: string; provider: string; model: string; inputPrice: number | null; outputPrice: number | null };

export function gatewayConfig() {
  const yaml = read("switchyard.yaml") ?? "";
  const targets: Target[] = [];
  let route = "";
  let inRoutes = false;
  for (const line of yaml.split("\n")) {
    if (/^routes:/.test(line)) inRoutes = true;
    else if (/^\S/.test(line)) inRoutes = false;
    if (!inRoutes) continue;
    const r = line.match(/^ {2}(\w+):\s*$/);
    if (r) route = r[1];
    const t = line.match(/provider:\s*([\w-]+),\s*model:\s*([^,}]+)/);
    const price = (key: string) => {
      const m = line.match(new RegExp(`${key}:\\s*([\\d.]+)`));
      return m ? Number(m[1]) : null;
    };
    if (t && route) targets.push({ route, provider: t[1], model: t[2].trim(), inputPrice: price("input_per_mtok"), outputPrice: price("output_per_mtok") });
  }
  const num = (key: string) => {
    const m = yaml.match(new RegExp(`^\\s+${key}:\\s*([\\d.]+)`, "m"));
    return m ? Number(m[1]) : null;
  };
  return {
    targets,
    breakerThreshold: num("breaker_failure_threshold"),
    breakerResetS: num("breaker_reset_s"),
    attemptsPerTarget: num("attempts_per_target"),
    backoffBaseS: num("backoff_base_s"),
    backoffMaxS: num("backoff_max_s"),
    deadlineS: num("request_deadline_s"),
    cacheTtlS: num("ttl_s"),
  };
}

/* ---------- Bench config and reproduce command ---------- */

/** The Python function that builds the gateway config every benchmark runs against */
export function benchConfigSource(): string | null {
  const src = read("bench/run_all.py");
  if (!src) return null;
  const start = src.indexOf("def gateway_config");
  if (start < 0) return null;
  const rest = src.slice(start);
  const end = rest.search(/\n\n\n|\n@|\ndef /);
  return (end > 0 ? rest.slice(0, end) : rest).trimEnd();
}

export function hasMakeBench(): boolean {
  return /^bench:/m.test(read("Makefile") ?? "");
}

export function reproduceCommand(suite?: Suite): string {
  if (!suite) return hasMakeBench() ? "make bench" : "python -m bench.run_all";
  return `python -m bench.run_all --only ${suite}`;
}

/* ---------- Engineering facts ---------- */

export function engineering() {
  const tests = listDir("tests").filter((f) => /^test_.*\.py$/.test(f));
  const workflows = listDir(".github/workflows").filter((f) => /\.ya?ml$/.test(f));
  const adrs = listDir("docs/adr").filter((f) => /^\d{4}-.*\.md$/.test(f));
  return {
    tests,
    workflows,
    adrs,
    hasTelemetry: exists("src/switchyard/telemetry.py"),
    hasDesign: exists("DESIGN.md"),
  };
}
