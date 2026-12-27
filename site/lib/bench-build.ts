import "server-only";
import {
  blob,
  cache,
  chaos,
  chaosSlug,
  exists,
  files,
  overhead,
  runCatalogue,
  runHref,
  variantSlug,
  type Environment,
} from "@/lib/data";
import { ms, pct, usd, int } from "@/lib/format";
import type { BarGroup, BenchTab, LegendItem, Methodology, SeriesKey } from "@/lib/bench-view";

/** "gateway (Redis + Postgres state)" -> "Redis + Postgres", "direct" -> "direct" */
export const shortVariant = (v: string) =>
  v === "direct" ? "direct" : (v.match(/\((.+?)\s*(state)?\)/)?.[1] ?? v).replace(/ state$/, "");

const seriesFor = (i: number): SeriesKey => (i === 0 ? "base" : i === 1 ? "subject" : "third");

function overheadTab(): BenchTab {
  const runs = runCatalogue()
    .filter((r) => r.suite === "overhead")
    .map((r) => ({ title: r.title, href: runHref(r.suite, r.slug), ready: r.ready }));
  if (!overhead) {
    return {
      id: "overhead",
      label: "Overhead",
      headline: "Gateway overhead, p50 and p99",
      ready: false,
      legend: [],
      groups: [],
      runs,
      pendingText: "The overhead benchmark has not been published yet.",
    };
  }
  const data = overhead;
  const variants = [...new Set(data.rows.map((r) => r.variant))].sort((a, b) =>
    a === "direct" ? -1 : b === "direct" ? 1 : a.localeCompare(b),
  );
  const legend: LegendItem[] = variants.map((v, i) => ({
    series: seriesFor(i),
    label: v === "direct" ? "direct to upstream" : v,
  }));
  const levels = [...new Set(data.rows.map((r) => r.concurrency))].sort((a, b) => a - b);
  const groups: BarGroup[] = levels.map((c) => {
    const rows = variants
      .map((v, i) => ({ row: data.rows.find((r) => r.variant === v && r.concurrency === c), i, v }))
      .filter((x) => x.row);
    const bars = (["p50_ms", "p99_ms"] as const).flatMap((metric) =>
      rows.map(({ row, i, v }) => ({
        label: `${metric === "p50_ms" ? "p50" : "p99"} ${shortVariant(v)}`,
        value: row![metric] ?? 0,
        display: ms(row![metric]),
        series: seriesFor(i),
        href: runHref("overhead", variantSlug(v === "direct" ? (variants[1] ?? "gateway (memory state)") : v)),
      })),
    );
    const first = rows[0]?.row;
    const note = first
      ? `${int(first.requests)} requests each. Throughput: ${rows
          .map(({ row, v }) => `${shortVariant(v)} ${int(Math.round(row!.throughput_rps))} req/s`)
          .join(", ")}.`
      : undefined;
    return { title: `${c} concurrent ${c === 1 ? "client" : "clients"}`, note, bars };
  });
  return {
    id: "overhead",
    label: "Overhead",
    headline: "Latency straight to the upstream vs through the gateway",
    ready: true,
    legend,
    groups,
    runs,
    pendingText: "",
  };
}

function cacheTab(): BenchTab {
  const href = runHref("cache", "zipf");
  const runs = [{ title: "Exact cache on a Zipf workload", href, ready: Boolean(cache) }];
  if (!cache) {
    return {
      id: "cache",
      label: "Cache",
      headline: "Cost and latency with the exact cache",
      ready: false,
      legend: [],
      groups: [],
      runs,
      pendingText: "The cache benchmark is being re-run. Its numbers appear here when the result file is published.",
    };
  }
  return {
    id: "cache",
    label: "Cache",
    headline: `${pct(cache.hit_rate)} hit rate, ${pct(cache.saved_fraction)} of spend saved`,
    ready: true,
    legend: [
      { series: "base", label: "without cache / miss" },
      { series: "subject", label: "with cache / hit" },
    ],
    groups: [
      {
        title: "Simulated spend for the workload",
        note: cache.workload,
        bars: [
          { label: "without cache", value: cache.cost_without_cache_usd, display: usd(cache.cost_without_cache_usd), series: "base", href },
          { label: "with cache", value: cache.cost_with_cache_usd, display: usd(cache.cost_with_cache_usd), series: "subject", href },
        ],
      },
      {
        title: "Upstream calls",
        bars: [
          { label: "requests sent", value: cache.requests, display: int(cache.requests), series: "base", href },
          { label: "upstream calls", value: cache.upstream_calls, display: int(cache.upstream_calls), series: "subject", href },
        ],
      },
      {
        title: "Latency, p50",
        bars: [
          { label: "cache miss", value: cache.miss.p50_ms ?? 0, display: ms(cache.miss.p50_ms), series: "base", href },
          { label: "cache hit", value: cache.hit.p50_ms ?? 0, display: ms(cache.hit.p50_ms), series: "subject", href },
        ],
      },
    ],
    runs,
    pendingText: "",
  };
}

function chaosTab(): BenchTab {
  const runs = runCatalogue()
    .filter((r) => r.suite === "chaos")
    .map((r) => ({ title: r.title, href: runHref(r.suite, r.slug), ready: r.ready }));
  if (!chaos || chaos.runs.length === 0) {
    return {
      id: "chaos",
      label: "Chaos",
      headline: "A primary that hangs or dies under load",
      ready: false,
      legend: [],
      groups: [],
      runs,
      pendingText: "The chaos runs are being re-run. Their numbers appear here when the result file is published.",
    };
  }
  const byRun = chaos.runs.map((r) => ({
    r,
    label: `${r.shape}, breaker ${r.breaker ? "on" : "off"}`,
    series: (r.breaker ? "subject" : "base") as SeriesKey,
    href: runHref("chaos", chaosSlug(r)),
  }));
  const anyErrors = byRun.some((x) => x.r.phases.outage.error_rate > 0);
  const totalOutage = byRun.reduce((n, x) => n + x.r.phases.outage.requests, 0);
  return {
    id: "chaos",
    label: "Chaos",
    headline: "During the outage window, with and without circuit breakers",
    ready: true,
    legend: [
      { series: "base", label: "breaker off" },
      { series: "subject", label: "breaker on" },
    ],
    groups: [
      {
        title: "p50 latency during the outage",
        bars: byRun.map((x) => ({
          label: x.label,
          value: x.r.phases.outage.p50_ms ?? 0,
          display: ms(x.r.phases.outage.p50_ms),
          series: x.series,
          href: x.href,
        })),
      },
      {
        title: "p99 latency during the outage",
        bars: byRun.map((x) => ({
          label: x.label,
          value: x.r.phases.outage.p99_ms ?? 0,
          display: ms(x.r.phases.outage.p99_ms),
          series: x.series,
          href: x.href,
        })),
      },
      ...(anyErrors
        ? [
            {
              title: "Errors seen by clients during the outage",
              bars: byRun.map((x) => ({
                label: x.label,
                value: x.r.phases.outage.error_rate,
                display: pct(x.r.phases.outage.error_rate, 2),
                series: x.series,
                href: x.href,
              })),
            },
          ]
        : []),
    ],
    footnote: anyErrors
      ? undefined
      : `No client saw an error in any of the ${byRun.length} runs: ${int(totalOutage)} requests were sent during outages, and every one that hit the failing primary was retried or failed over.`,
    runs,
    pendingText: "",
  };
}

export function benchTabs(): BenchTab[] {
  return [overheadTab(), cacheTab(), chaosTab()];
}

function newest(): Environment | null {
  const envs = [overhead?.environment, cache?.environment, chaos?.environment].filter(Boolean) as Environment[];
  return envs.sort((a, b) => b.date.localeCompare(a.date))[0] ?? null;
}

export function methodology(): Methodology | null {
  const env = newest();
  if (!env) return null;
  const candidates: [string, Environment | undefined][] = [
    ["Overhead", overhead?.environment],
    ["Cache", cache?.environment],
    ["Chaos", chaos?.environment],
  ];
  const suites = candidates.flatMap(([suite, e]) => (e ? [{ suite, date: e.date, commit: e.commit }] : []));
  return {
    ...env,
    suites,
    upstreamLatencyMs: overhead?.upstream_latency_ms ?? null,
    rawFiles: (["overhead", "cache", "chaos"] as const).map((k) => ({
      label: files[k].split("/").pop()!,
      href: blob(files[k]),
      exists: exists(files[k]),
    })),
  };
}
