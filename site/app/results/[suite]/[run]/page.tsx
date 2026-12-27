import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import type { ReactNode } from "react";
import { ArrowLeft, ArrowUpRight } from "@phosphor-icons/react/dist/ssr";
import { Frame, gutter } from "@/components/frame";
import { CodeBlock } from "@/components/ui/code-block";
import { BarChart } from "@/components/benchmarks";
import { LineChart, type LineSeries } from "@/components/timeline-chart";
import {
  GITHUB,
  benchConfigSource,
  blob,
  cache,
  chaos,
  chaosSlug,
  exists,
  files,
  overhead,
  read,
  reproduceCommand,
  runCatalogue,
  variantSlug,
  type ChaosRun,
  type Environment,
  type RunFiles,
  type TraceExample,
  type Summary,
  type Suite,
} from "@/lib/data";
import { date, int, ms, pct, rps, usd } from "@/lib/format";
import type { BarGroup } from "@/lib/bench-view";
import { shortVariant } from "@/lib/bench-build";

export const dynamicParams = false;

export function generateStaticParams() {
  return runCatalogue().map((r) => ({ suite: r.suite, run: r.slug }));
}

type Props = { params: Promise<{ suite: string; run: string }> };

function find(suite: string, run: string) {
  return runCatalogue().find((r) => r.suite === suite && r.slug === run);
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { suite, run } = await params;
  const ref = find(suite, run);
  return { title: ref ? ref.title : "Benchmark run" };
}

const SUITE_NAME: Record<Suite, string> = { overhead: "Latency overhead", cache: "Cache savings", chaos: "Chaos and failover" };

export default async function RunPage({ params }: Props) {
  const { suite, run } = await params;
  const ref = find(suite, run);
  if (!ref) notFound();
  const file = files[ref.suite];

  let env: Environment | null = null;
  let body: ReactNode = null;
  let command: string | undefined;
  // Raw files per run, labelled. Overhead has one set per concurrency level.
  let raw: { label: string; files: RunFiles }[] = [];
  if (ref.ready) {
    if (ref.suite === "chaos" && chaos) {
      const r = chaos.runs.find((x) => chaosSlug(x) === ref.slug)!;
      env = chaos.environment;
      command = r.command;
      raw = r.files ? [{ label: r.id ?? ref.slug, files: r.files }] : [];
      body = <ChaosBody run={r} all={chaos.runs} />;
    } else if (ref.suite === "overhead" && overhead) {
      env = overhead.environment;
      command = overhead.command;
      const rows = overhead.rows.filter(
        (r) => r.variant === "direct" || (r.variant !== "direct" && variantSlug(r.variant) === ref.slug),
      );
      raw = rows.filter((r) => r.files).map((r) => ({ label: r.id ?? `${r.variant} c=${r.concurrency}`, files: r.files! }));
      body = <OverheadBody slug={ref.slug} />;
    } else if (ref.suite === "cache" && cache) {
      env = cache.environment;
      command = cache.command;
      raw = cache.files ? [{ label: cache.id ?? "cache", files: cache.files }] : [];
      body = <CacheBody />;
    }
  }
  command = command ?? reproduceCommand(ref.suite);
  // The exact config the gateway ran with, if the run saved it; otherwise the code that builds it.
  const configPath = raw.map((r) => r.files.config).find(Boolean);
  const configYaml = configPath ? read(configPath) : null;

  return (
    <Frame>
      <article className={`pb-20 pt-10 sm:pt-14 ${gutter}`}>
        <Link href="/#benchmarks" className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
          <ArrowLeft size={14} aria-hidden /> Benchmarks
        </Link>
        <p className="mt-6 font-mono text-[12px] text-faint">
          {SUITE_NAME[ref.suite]} / {ref.slug}
        </p>
        <h1 className="mt-2 font-serif text-[30px] font-normal leading-[1.15] tracking-[-0.02em] text-ink sm:text-[38px]">
          {ref.title}
        </h1>

        {body ?? (
          <div className="mt-10 border border-dashed border-line-strong px-5 py-10 text-center">
            <p className="text-[15px] text-ink">Pending</p>
            <p className="mx-auto mt-2 max-w-[48ch] text-[13.5px] leading-6 text-muted">
              This run is not in the published results yet. Its timeline, phase table and environment appear here when{" "}
              <span className="font-mono">{file}</span> is regenerated.
            </p>
          </div>
        )}

        <Block title="Reproduce it">
          <p className="mb-3 text-[14px] leading-6 text-muted">
            From the repository root, with the dev dependencies installed. It starts the mock upstreams and the real
            gateway process, then writes <span className="font-mono text-ink-2">{file}</span>.
          </p>
          <CodeBlock language="bash" code={command} />
        </Block>

        {env && (
          <Block title="Environment">
            <dl className="grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-3">
              {[
                ["Date", date(env.date)],
                ["Commit", env.commit],
                ["Machine", `${env.machine}, ${env.cpus} CPUs`],
                ["Python", env.python],
                ...(env.os ? [["OS", env.os]] : []),
                ...(env.memory_gb ? [["Memory", `${env.memory_gb} GB`]] : []),
                ...(overhead?.load_generator && ref.suite === "overhead" ? [["Load generator", overhead.load_generator]] : []),
                ...(overhead && ref.suite === "overhead" ? [["Mock upstream latency", `${overhead.upstream_latency_ms} ms`]] : []),
              ].map(([k, v]) => (
                <div key={k} className="bg-surface px-4 py-3">
                  <dt className="text-[12px] text-muted">{k}</dt>
                  <dd className="mt-0.5 font-mono text-[13px] text-ink">
                    {k === "Commit" ? (
                      <a href={`${GITHUB}/commit/${v}`} className="underline decoration-line-strong underline-offset-2 hover:decoration-ink">
                        {v}
                      </a>
                    ) : (
                      v
                    )}
                  </dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 text-[13px] text-muted">Note from the run: {env.note}.</p>
          </Block>
        )}

        <Block title="Gateway config">
          {configYaml && configPath ? (
            <>
              <p className="mb-3 text-[14px] leading-6 text-muted">
                The exact config the gateway process ran with, saved by the run.
                {ref.suite === "chaos" && " A breaker-off run sets the failure threshold so high that the circuit never opens."}
              </p>
              <CodeBlock language="yaml" filename={configPath} code={configYaml} maxHeight={420} />
            </>
          ) : benchConfigSource() ? (
            <>
              <p className="mb-3 text-[14px] leading-6 text-muted">
                Every benchmark builds the gateway config with this function in{" "}
                <span className="font-mono text-ink-2">bench/run_all.py</span>.
              </p>
              <CodeBlock language="python" filename="bench/run_all.py" code={benchConfigSource()!} maxHeight={420} />
            </>
          ) : (
            <p className="text-[13px] text-muted">The config is published with the result file.</p>
          )}
        </Block>

        <Block title="Raw files">
          <ul className="space-y-2 text-[14px]">
            <li>
              {exists(file) ? <RawLink path={file} /> : <span className="font-mono text-muted">{file} (pending)</span>}
            </li>
          </ul>
          {raw.length > 0 && (
            <div className="mt-5 grid gap-px border border-line bg-line sm:grid-cols-2">
              {raw.map((r) => (
                <div key={r.label} className="bg-surface px-4 py-3">
                  <p className="font-mono text-[12px] text-muted">{r.label}</p>
                  <ul className="mt-1.5 space-y-1 text-[13px]">
                    {Object.entries(r.files).map(([k, path]) => (
                      <li key={k}>
                        <RawLink path={path} label={RAW_LABEL[k] ?? k} />
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
          <ul className="mt-5 space-y-2 text-[14px]">
            <li>
              <RawLink path="bench/run_all.py" />
            </li>
            <li>
              <RawLink path="bench/loadgen.py" />
            </li>
          </ul>
        </Block>
      </article>
    </Frame>
  );
}

const RAW_LABEL: Record<string, string> = {
  samples: "every request (samples.jsonl.gz)",
  access: "gateway access log (access.log.gz)",
  config: "gateway config (gateway.yaml)",
  spans: "OpenTelemetry spans (spans.jsonl.gz)",
};

function RawLink({ path, label }: { path: string; label?: string }) {
  return (
    <a
      href={blob(path)}
      className="inline-flex max-w-full items-center gap-1 break-all font-mono text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink"
    >
      {label ?? path} <ArrowUpRight size={12} className="shrink-0" aria-hidden />
    </a>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="mt-14">
      <h2 className="mb-4 text-[18px] font-medium tracking-[-0.02em] text-ink">{title}</h2>
      {children}
    </section>
  );
}

/* ---------- Summary table ---------- */

function SummaryTable({ rows, caption }: { rows: { name: string; s: Summary }[]; caption: string }) {
  const cols: [string, (s: Summary) => string][] = [
    ["requests", (s) => int(s.requests)],
    ["errors", (s) => pct(s.error_rate, 2)],
    ["throughput", (s) => rps(s.throughput_rps)],
    ["p50", (s) => ms(s.p50_ms)],
    ["p95", (s) => ms(s.p95_ms)],
    ["p99", (s) => ms(s.p99_ms)],
    ["max", (s) => ms(s.max_ms)],
  ];
  return (
    <div className="overflow-x-auto border border-line" tabIndex={0} role="region" aria-label={caption}>
      <table className="w-full min-w-[620px] border-collapse text-left text-[13px]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="bg-tray">
            <th scope="col" className="px-3 py-2.5 font-medium text-ink">
              phase
            </th>
            {cols.map(([c]) => (
              <th key={c} scope="col" className="px-3 py-2.5 font-medium text-ink">
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ name, s }) => (
            <tr key={name} className="border-t border-line">
              <th scope="row" className="px-3 py-2.5 font-normal text-ink">
                {name}
              </th>
              {cols.map(([c, f]) => (
                <td key={c} className="tabular px-3 py-2.5 font-mono text-[12.5px] text-ink-2">
                  {f(s)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ---------- Chaos ---------- */

function ChaosBody({ run, all }: { run: ChaosRun; all: ChaosRun[] }) {
  const fail = run.events.find((e) => /primary (hang|kill)/.test(e.event))?.t;
  const recover = run.events.find((e) => /recover/.test(e.event))?.t;
  const shaded = fail != null && recover != null ? { from: fail, to: recover, label: `primary ${run.shape === "hang" ? "hung" : "killed"}` } : undefined;
  const twin = all.find((r) => r.shape === run.shape && r.breaker !== run.breaker);
  const asLine = (r: ChaosRun): LineSeries => ({
    label: `breaker ${r.breaker ? "on" : "off"}`,
    series: r.breaker ? "subject" : "base",
    points: r.timeline.map((p) => ({ t: p.t, v: p.p99_ms })),
  });
  const latency = [run, ...(twin ? [twin] : [])].sort((a) => (a.breaker ? 1 : -1)).map(asLine);

  const targets = [...new Set(run.timeline.flatMap((p) => Object.keys(p.targets)))].sort();
  const served: LineSeries[] = [
    ...targets.map((t, i) => ({
      label: `served by ${t}`,
      series: (i === 0 ? "base" : i === 1 ? "subject" : "third") as LineSeries["series"],
      points: run.timeline.map((p) => ({ t: p.t, v: p.targets[t] ?? 0 })),
    })),
    { label: "errors", series: "third", points: run.timeline.map((p) => ({ t: p.t, v: p.errors })) },
  ];

  return (
    <>
      <p className="mt-4 max-w-[64ch] text-[15px] leading-6 text-ink">
        Open-loop load at {int(run.rate_rps)} requests a second for{" "}
        {run.timeline.length ? `${run.timeline[run.timeline.length - 1].t + 1} seconds` : "the run"}.{" "}
        <span className="text-muted">
          The primary upstream {run.shape === "hang" ? "stops answering but keeps connections open" : "process is killed"} at{" "}
          {fail ?? "n/a"}s and recovers at {recover ?? "n/a"}s. The circuit breaker is {run.breaker ? "on" : "off"}.
        </span>
      </p>
      <dl className="mt-8 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-4">
        {[
          ["p99 in the outage", ms(run.phases.outage.p99_ms)],
          ["errors in the outage", pct(run.phases.outage.error_rate, 2)],
          ["p99 before", ms(run.phases.before.p99_ms)],
          ["requests, total", int(run.overall.requests)],
        ].map(([k, v]) => (
          <div key={k} className="bg-surface px-4 py-4">
            <dt className="text-[12px] text-muted">{k}</dt>
            <dd className="tabular mt-1 text-[22px] tracking-[-0.02em] text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-12">
        <LineChart
          title={twin ? `p99 latency per second, breaker on vs off (${run.shape})` : "p99 latency per second"}
          series={latency}
          window={shaded}
          format="ms"
          yLabel="p99 latency of successful requests"
        />
      </div>
      <div className="mt-12">
        <LineChart title="Who answered, per second" series={served} window={shaded} format="count" yLabel="requests per second" />
      </div>
      <div className="mt-12">
        <h2 className="mb-3 text-[14px] font-medium text-ink">Phases</h2>
        <SummaryTable
          caption="Latency and errors before, during and after the outage"
          rows={[
            { name: `before (0 to ${fail ?? "?"}s)`, s: run.phases.before },
            { name: `outage (${fail ?? "?"} to ${recover ?? "?"}s)`, s: run.phases.outage },
            { name: `after (${recover ?? "?"}s on)`, s: run.phases.after },
            { name: "whole run", s: run.overall },
          ]}
        />
      </div>
      {run.examples && run.examples.length > 0 && <Traces examples={run.examples} />}
      {run.events.length > 0 && (
        <ul className="mt-6 space-y-1 font-mono text-[12.5px] text-muted">
          {run.events.map((e) => (
            <li key={`${e.t}-${e.event}`}>
              t={e.t}s <span className="text-ink-2">{e.event}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** Representative requests from the run with their OpenTelemetry spans, as a small waterfall */
function Traces({ examples }: { examples: TraceExample[] }) {
  return (
    <div className="mt-12">
      <h2 className="text-[14px] font-medium text-ink">Single requests, traced</h2>
      <p className="mt-1 text-[13px] leading-5 text-muted">
        Real requests from this run, picked by what happened to them, with their spans: one per request and one per upstream attempt.
      </p>
      <div className="mt-4 space-y-4">
        {examples.map((ex) => {
          const spans = ex.spans.map((sp) => ({
            ...sp,
            dur: sp.duration_ms ?? (sp.end_ns != null && sp.start_ns != null ? (sp.end_ns - sp.start_ns) / 1e6 : 0),
          }));
          const total = Math.max(...spans.map((sp) => sp.offset_ms + sp.dur), 1);
          const attempts = typeof ex.access_log?.attempts === "string" ? ex.access_log.attempts : null;
          return (
            <figure key={ex.label} className="m-0 border border-line bg-surface p-4">
              <figcaption className="text-[13.5px] text-ink">{ex.label}</figcaption>
              {attempts && <p className="mt-1 break-all font-mono text-[11.5px] text-muted">attempts: {attempts}</p>}
              <ul className="mt-3 space-y-1.5" aria-label="Spans">
                {spans.map((sp, i) => {
                  const target = sp.attributes?.["switchyard.target"];
                  const outcome = sp.attributes?.["switchyard.outcome"];
                  const isAttempt = sp.name.endsWith("upstream_attempt");
                  const name = isAttempt
                    ? `attempt ${String(target ?? "")}`
                    : sp.name.replace(/^switchyard\./, "");
                  const color = !isAttempt ? "var(--series-base)" : outcome === "ok" ? "var(--accent)" : "var(--bad)";
                  return (
                    <li key={i} className="grid grid-cols-1 gap-1 sm:grid-cols-[220px_1fr] sm:items-center sm:gap-3">
                      <span className="truncate font-mono text-[11.5px] text-ink-2" title={name}>
                        {name}
                        {isAttempt && typeof outcome === "string" ? <span className="text-muted"> {outcome}</span> : null}
                      </span>
                      <span className="relative h-4">
                        <span
                          className="absolute top-0.5 h-3"
                          style={{
                            left: `calc((100% - 64px) * ${sp.offset_ms / total})`,
                            width: `max(2px, calc((100% - 64px) * ${sp.dur / total}))`,
                            background: color,
                          }}
                          aria-hidden
                        />
                        <span
                          className="tabular absolute top-0 font-mono text-[11px] text-muted"
                          style={{ left: `calc((100% - 64px) * ${(sp.offset_ms + sp.dur) / total} + 6px)` }}
                        >
                          {ms(sp.dur)}
                        </span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </figure>
          );
        })}
      </div>
    </div>
  );
}

/* ---------- Overhead ---------- */

function OverheadBody({ slug }: { slug: string }) {
  const rows = overhead!.rows;
  const variant = rows.find((r) => r.variant !== "direct" && variantSlug(r.variant) === slug)?.variant ?? "";
  const levels = [...new Set(rows.map((r) => r.concurrency))].sort((a, b) => a - b);
  const groups: BarGroup[] = levels.map((c) => {
    const d = rows.find((r) => r.variant === "direct" && r.concurrency === c);
    const g = rows.find((r) => r.variant === variant && r.concurrency === c);
    return {
      title: `${c} concurrent ${c === 1 ? "client" : "clients"}`,
      bars: (["p50_ms", "p99_ms"] as const).flatMap((m) => [
        ...(d ? [{ label: `${m.slice(0, 3)} direct`, value: d[m] ?? 0, display: ms(d[m]), series: "base" as const, href: "#table" }] : []),
        ...(g ? [{ label: `${m.slice(0, 3)} ${shortVariant(variant)}`, value: g[m] ?? 0, display: ms(g[m]), series: "subject" as const, href: "#table" }] : []),
      ]),
    };
  });
  return (
    <>
      <p className="mt-4 max-w-[64ch] text-[15px] leading-6 text-ink">
        Closed-loop load: N clients send back to back, first straight to a mock upstream that answers in{" "}
        {overhead!.upstream_latency_ms} ms, then through the gateway in front of the same upstream.{" "}
        <span className="text-muted">The difference is what the gateway adds: auth, routing, the cache lookup, the breaker check and the ledger write.</span>
      </p>
      <div className="mt-10 flex flex-col gap-10">
        {groups.map((g) => (
          <BarChart key={g.title} group={g} />
        ))}
      </div>
      <div id="table" className="mt-12 scroll-mt-20">
        <h2 className="mb-3 text-[14px] font-medium text-ink">Every row</h2>
        <SummaryTable
          caption="Overhead results per variant and concurrency"
          rows={rows
            .filter((r) => r.variant === "direct" || r.variant === variant)
            .map((r) => ({ name: `${r.variant === "direct" ? "direct" : "gateway"}, c=${r.concurrency}`, s: r }))}
        />
      </div>
    </>
  );
}

/* ---------- Cache ---------- */

function CacheBody() {
  const c = cache!;
  return (
    <>
      <p className="mt-4 max-w-[64ch] text-[15px] leading-6 text-ink">
        {c.workload}. <span className="text-muted">Popular prompts repeat and the long tail never does, which is what deterministic production traffic looks like.</span>
      </p>
      <dl className="mt-8 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-4">
        {[
          ["hit rate", pct(c.hit_rate)],
          ["spend saved", pct(c.saved_fraction)],
          ["upstream calls", int(c.upstream_calls)],
          ["distinct prompts", int(c.distinct_prompts)],
        ].map(([k, v]) => (
          <div key={k} className="bg-surface px-4 py-4">
            <dt className="text-[12px] text-muted">{k}</dt>
            <dd className="tabular mt-1 text-[22px] tracking-[-0.02em] text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-10 flex flex-col gap-10">
        <BarChart
          group={{
            title: "Simulated spend for the whole workload",
            bars: [
              { label: "without cache", value: c.cost_without_cache_usd, display: usd(c.cost_without_cache_usd), series: "base", href: "#table" },
              { label: "with cache", value: c.cost_with_cache_usd, display: usd(c.cost_with_cache_usd), series: "subject", href: "#table" },
            ],
          }}
        />
      </div>
      <div id="table" className="mt-12 scroll-mt-20">
        <h2 className="mb-3 text-[14px] font-medium text-ink">Latency by cache status</h2>
        <SummaryTable
          caption="Latency for cache hits, misses and all requests"
          rows={[
            { name: "hit", s: c.hit },
            { name: "miss", s: c.miss },
            { name: "all requests", s: c.overall },
          ]}
        />
      </div>
    </>
  );
}
