import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight, ArrowUpRight, GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { Frame, gutter } from "@/components/frame";
import { ButtonLink } from "@/components/ui/button";
import { CopyCommand } from "@/components/copy-command";
import { AgentPrompt } from "@/components/agent-prompt";
import { Quickstart } from "@/components/quickstart";
import { RequestPath } from "@/components/request-path";
import { FeatureBlock } from "@/components/feature-block";
import { BreakerCard, CacheCard, FailoverCard, LedgerCard, RouteCard } from "@/components/feature-cards";
import { LiveDemo } from "@/components/live-demo";
import { Benchmarks } from "@/components/benchmarks";
import {
  GITHUB,
  blob,
  cache,
  docs,
  engineering,
  exists,
  gatewayConfig,
  overhead,
  reproduceCommand,
  routerWeights,
  runHref,
  tree,
  variantSlug,
} from "@/lib/data";
import { benchTabs, methodology } from "@/lib/bench-build";
import { date, int, ms, pct, rps, usd } from "@/lib/format";
import { prettyModel } from "@/lib/models";

/* ---------- Building blocks ---------- */

function SectionTitle({ id, children, lead, rest }: { id: string; children: ReactNode; lead?: ReactNode; rest?: ReactNode }) {
  return (
    <div className="max-w-[640px]">
      <h2
        id={id}
        className="font-serif text-[28px] font-normal leading-[1.15] tracking-[-0.02em] text-ink sm:text-[34px]"
      >
        {children}
      </h2>
      {(lead || rest) && (
        <p className="mt-3 text-[15px] leading-6 text-ink">
          {lead} {rest && <span className="text-muted">{rest}</span>}
        </p>
      )}
    </div>
  );
}

function Section({ id, children, className = "" }: { id?: string; children: ReactNode; className?: string }) {
  return (
    <section id={id} aria-labelledby={id ? `${id}-title` : undefined} className={`border-t border-line py-16 sm:py-24 ${gutter} ${className}`}>
      {children}
    </section>
  );
}

function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} className="inline-flex items-center gap-1 text-[14px] text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
      {children}
      <ArrowUpRight size={12} className="text-muted" aria-hidden />
    </a>
  );
}

/* ---------- Page ---------- */

export default function Home() {
  const cfg = gatewayConfig();
  const fast = cfg.targets.filter((t) => t.route === "fast");
  const smart = cfg.targets.filter((t) => t.route === "smart");
  const targetId = (t?: { provider: string; model: string }) => (t ? `${t.provider}/${t.model}` : "openrouter/model");
  const tabs = benchTabs();
  const method = methodology();
  const eng = engineering();
  const writing = docs();

  return (
    <Frame>
      {/* Hero */}
      <section aria-labelledby="hero-title" className={`pb-14 pt-14 sm:pb-20 sm:pt-20 ${gutter}`}>
        <h1
          id="hero-title"
          className="font-serif text-[32px] font-normal leading-[1.12] tracking-[-0.025em] text-ink sm:text-[40px]"
        >
          Keep answering when a model doesn&apos;t.
        </h1>
        <p className="mt-5 max-w-[620px] text-[16px] leading-7 text-ink">
          Switchyard is an OpenAI-compatible gateway that sits between your apps and the models they call.
        </p>
        <p className="mt-2 max-w-[620px] text-[16px] leading-7 text-muted">
          Change one base_url and every request gets routing, an exact cache, retries and failover behind circuit
          breakers, and its real cost per client and feature.
        </p>
        <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
          <ButtonLink href="#demo" size="md" iconRight={<ArrowRight weight="bold" />}>
            Try the live demo
          </ButtonLink>
          <ButtonLink href={GITHUB} variant="secondary" size="md" icon={<GithubLogo />}>
            View on GitHub
          </ButtonLink>
        </div>
        <Quickstart className="mt-5" />
        <AgentPrompt className="mt-3" />
        <div className="mt-14 sm:mt-16">
          <RequestPath models={fast.map((t) => t.model)} />
        </div>
      </section>

      {/* Models strip */}
      <section aria-labelledby="models-title" className={`pb-16 sm:pb-20 ${gutter}`}>
        <h2 id="models-title" className="text-[13px] text-muted">
          Routes to these models today, all through OpenRouter
        </h2>
        <ul className="mt-4 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-3">
          {cfg.targets.map((t) => {
            const m = prettyModel(t.model);
            return (
              <li key={`${t.route}-${t.model}`} className="bg-tray px-4 py-4 sm:px-5">
                <span className="block text-[12px] text-muted">{m.vendor}</span>
                <span className="mt-0.5 block text-[15px] font-medium tracking-[-0.01em] text-ink">{m.name}</span>
                <span className="mt-1 block font-mono text-[11px] text-faint">route: {t.route}</span>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Features */}
      <Section id="features">
        <SectionTitle id="features-title">
          One service for the five problems every LLM feature hits in production.
        </SectionTitle>
        <div className="mt-12 sm:mt-14">
          <FeatureBlock
            id="routing"
            seed={3}
            card={<RouteCard weights={routerWeights()} threshold={cfg.threshold} />}
            title="Cheap requests go to cheap models"
            lead="Ask for model auto and Switchyard scores the request on five visible signals, then sends it to the fast or smart route."
            rest="No second model call decides, and the score and its reasons come back in a response header."
          />
          <FeatureBlock
            id="cache"
            seed={11}
            card={<CacheCard target={targetId(smart[0])} />}
            title="Identical requests are paid for once"
            lead="Deterministic requests are keyed by a SHA-256 of the whole request, so a repeat is answered from the exact cache at $0."
            rest="The ledger still records what the hit would have cost, so the savings are measured rather than claimed."
          />
          <FeatureBlock
            id="failover"
            seed={23}
            card={<FailoverCard first={targetId(fast[0])} second={targetId(fast[1])} perTarget={cfg.attemptsPerTarget ?? 2} />}
            title="Upstream errors stop at the gateway"
            lead="Timeouts, 429s and 5xx responses are retried with full-jitter backoff, then the next target in the route takes over."
            rest="Every attempt is listed in the x-switchyard-attempts header, so you can see each failover without reading logs."
          />
          <FeatureBlock
            id="breakers"
            seed={37}
            card={<BreakerCard target={targetId(fast[0])} threshold={cfg.breakerThreshold ?? 5} resetS={cfg.breakerResetS ?? 30} />}
            title="A dead model stops costing you timeouts"
            lead={`After ${cfg.breakerThreshold ?? 5} failures in a row a target's circuit opens, and the gateway skips it for ${cfg.breakerResetS ?? 30} seconds.`}
            rest="Breaker state lives in Redis, so on serverless every instance learns about an outage at once and exactly one probe tests the recovery."
          />
          <FeatureBlock
            id="ledger"
            seed={51}
            card={<LedgerCard result={cache} />}
            title="Every cent has a client and a feature"
            lead="The bearer key maps to a client name, so spend is charged to the real caller at the provider-billed cost when there is one."
            rest="Provider keys live only in the gateway, and GET /v1/usage groups spend by client, feature, route or target."
          />
        </div>
      </Section>

      {/* Live demo */}
      <Section id="demo">
        <SectionTitle
          id="demo-title"
          lead="This form calls the deployed gateway and real models, with a small daily budget."
          rest="Turn on the outage to watch a failover, then send the same prompt twice to hit the cache."
        >
          Send it a real request.
        </SectionTitle>
        <div className="mt-10">
          <LiveDemo />
        </div>
        <p className="mt-5 text-[12.5px] leading-5 text-muted">
          This gateway runs on serverless instances with in-memory state, so a cache hit lands only on the instance
          that stored the answer, and each response names its instance. Limits and the daily cap are per instance too.
          The benchmarks below measure the shared Redis and Postgres setup.{" "}
          <a
            className="underline decoration-line-strong underline-offset-2 hover:text-ink"
            href={`${GITHUB}/blob/main/DESIGN.md#52-the-hosted-demo-runs-without-shared-state`}
          >
            What changes and why
          </a>
          .
        </p>
      </Section>

      {/* Benchmarks */}
      <Section id="benchmarks">
        <SectionTitle
          id="benchmarks-title"
          lead="Every number here is read from a result file in the repository when the site is built."
          rest="Click any value for its timeline, phase table, config and the command that reproduces it."
        >
          Measured, with the commit attached.
        </SectionTitle>
        <div className="mt-10">
          <Benchmarks tabs={tabs} />
        </div>
        {method && (
          <p className="mt-5 text-[12.5px] leading-5 text-muted">
            Measured on an {method.machine} ({method.cpus} CPUs), Python {method.python}:{" "}
            {method.suites.map((s, i) => (
              <span key={s.suite}>
                {i > 0 && "; "}
                {s.suite.toLowerCase()} {date(s.date)} at commit{" "}
                <a className="font-mono underline decoration-line-strong underline-offset-2 hover:text-ink" href={`${GITHUB}/commit/${s.commit}`}>
                  {s.commit}
                </a>
              </span>
            ))}
            {method.upstreamLatencyMs != null && <>, against a mock OpenAI-compatible upstream that answers in {method.upstreamLatencyMs} ms</>}
            . The {method.note}, so absolute throughput is a floor. Raw files:{" "}
            {method.rawFiles.map((f, i) => (
              <span key={f.label}>
                {i > 0 && ", "}
                {f.exists ? (
                  <a className="font-mono underline decoration-line-strong underline-offset-2 hover:text-ink" href={f.href}>
                    {f.label}
                  </a>
                ) : (
                  <span className="font-mono">{f.label} (pending)</span>
                )}
              </span>
            ))}
            .
          </p>
        )}
      </Section>

      <Proof />

      {/* Engineering */}
      <Section id="engineering">
        <SectionTitle
          id="engineering-title"
          lead="The design, the tests and the benchmarks are in the repository, and so is everything this page claims."
        >
          Built to be checked.
        </SectionTitle>
        <ol className="mt-10 divide-y divide-line border-y border-line">
          <NumberedBlock
            n="001"
            title="A design doc and decision records"
            text="DESIGN.md covers how failures are classified, how retries stay under a deadline, why breakers are per target, and why state moves to Redis and Postgres on serverless."
            links={[
              { href: blob("DESIGN.md"), label: "DESIGN.md", show: eng.hasDesign },
              { href: tree("docs/adr"), label: `${eng.adrs.length} ADRs`, show: eng.adrs.length > 0 },
              { href: blob("src/switchyard/telemetry.py"), label: "OpenTelemetry spans", show: eng.hasTelemetry },
            ]}
          />
          <NumberedBlock
            n="002"
            title={eng.workflows.length ? "Tests and CI" : "Tests"}
            text={`${eng.tests.length} test modules drive a scripted fake provider with an injected clock, so every retry, backoff, breaker transition and deadline is asserted exactly, with no sleeps.`}
            links={[
              { href: tree("tests"), label: "tests/", show: eng.tests.length > 0 },
              {
                href: eng.workflows.length ? blob(`.github/workflows/${eng.workflows[0]}`) : tree(".github/workflows"),
                label: "CI workflow",
                show: eng.workflows.length > 0,
              },
            ]}
          />
          <NumberedBlock
            n="003"
            title="Reproduce every number in one command"
            text="The benchmarks start the real gateway process against a mock upstream, then write the JSON files this page is built from."
            links={[{ href: tree("bench"), label: "bench/", show: exists("bench") }]}
          >
            <CopyCommand command={reproduceCommand()} className="mt-4 w-full sm:max-w-[420px]" />
          </NumberedBlock>
        </ol>
      </Section>

      {/* Writing */}
      {writing.length > 0 && (
        <Section id="writing">
          <SectionTitle id="writing-title" lead="The design doc and the architecture decision records, as they are in the repository.">
            Writing
          </SectionTitle>
          <ul className="mt-8 divide-y divide-line border-y border-line">
            {writing.map((d) => (
              <li key={d.path}>
                <a href={d.href} className="group grid gap-1 py-5 sm:grid-cols-[132px_1fr_auto] sm:gap-6">
                  <time dateTime={d.date} className="font-mono text-[11.5px] uppercase tracking-[0.04em] text-faint sm:pt-1">
                    {d.date}
                  </time>
                  <span className="min-w-0">
                    <span className="block text-[16px] font-medium tracking-[-0.01em] text-ink group-hover:underline group-hover:decoration-line-strong group-hover:underline-offset-4">
                      {d.title}
                    </span>
                    {d.summary && <span className="mt-1 block text-[14px] leading-6 text-muted">{d.summary}</span>}
                  </span>
                  <ArrowUpRight size={16} className="hidden text-muted sm:mt-1 sm:block" aria-hidden />
                </a>
              </li>
            ))}
          </ul>
        </Section>
      )}

      {/* Close */}
      <section aria-labelledby="close-title" className={`border-t border-line py-20 text-center sm:py-28 ${gutter}`}>
        <h2 id="close-title" className="font-serif text-[34px] font-normal leading-[1.12] tracking-[-0.025em] sm:text-[46px]">
          <span className="text-ink">Change one base_url.</span>
          <br />
          <span className="text-muted">Keep every answer.</span>
        </h2>
        <p className="mx-auto mt-5 max-w-[520px] text-[15px] leading-6 text-ink-2">
          Switchyard is open source under the MIT license. Point any OpenAI SDK at it and every call is routed, cached,
          retried and accounted for.
        </p>
        <div className="mx-auto mt-8 flex max-w-[420px] flex-col gap-3 sm:max-w-none sm:flex-row sm:justify-center">
          <ButtonLink href="#demo" iconRight={<ArrowRight weight="bold" />}>
            Try the live demo
          </ButtonLink>
          <ButtonLink href={GITHUB} variant="secondary" icon={<GithubLogo />}>
            View on GitHub
          </ButtonLink>
        </div>
        <Quickstart className="mx-auto mt-4 max-w-[560px]" />
        <AgentPrompt className="mx-auto mt-3 max-w-[420px] text-left sm:max-w-[560px]" />
      </section>
    </Frame>
  );

}

function Proof() {
  const at = (v: string, c: number) => overhead?.rows.find((r) => r.variant === v && r.concurrency === c);
  const top = overhead ? Math.max(...overhead.rows.map((r) => r.concurrency)) : 128;
  const direct = at("direct", top);
  const gwVariant = overhead?.rows.find((r) => r.variant !== "direct")?.variant ?? "gateway (memory state)";
  const gw = at(gwVariant, top);
  const href = runHref("overhead", variantSlug(gwVariant));
  // The httpx numbers predate the current results file; they are recorded in ADR 0003.
  const adr = "docs/adr/0003-aiohttp-for-upstream-calls.md";
  const before = { rps: 284, p99Ms: 2800 };
  const afterReady = Boolean(gw && gw.throughput_rps > before.rps * 2);
  const saved = cache ? cache.cost_without_cache_usd - cache.cost_with_cache_usd : null;

  return (
    <Section id="proof">
      <SectionTitle
        id="proof-title"
        lead="No customer quotes. These are the gateway's own before and after numbers, from the same machine and the same mock upstream."
      >
        Before and after, measured.
      </SectionTitle>

      <div className="mt-10 grid gap-px border border-line bg-line sm:grid-cols-2">
        <ProofTile
          title={`Through the gateway at ${top} concurrent clients`}
          rows={[
            { k: "direct to upstream", v: direct ? `${rps(direct.throughput_rps)}, p99 ${ms(direct.p99_ms)}` : "pending" },
            { k: "through Switchyard", v: gw ? `${rps(gw.throughput_rps)}, p99 ${ms(gw.p99_ms)}` : "pending", strong: true },
          ]}
          href={overhead ? href : undefined}
        />
        <ProofTile
          title="With and without the exact cache"
          rows={[
            { k: "spend without cache", v: cache ? usd(cache.cost_without_cache_usd) : "pending" },
            {
              k: "spend with cache",
              v: cache && saved != null ? `${usd(cache.cost_with_cache_usd)}, ${pct(cache.saved_fraction)} saved` : "pending",
              strong: true,
            },
          ]}
          href={cache ? runHref("cache", "zipf") : undefined}
        />
      </div>

      <div className="mt-10 border border-line bg-surface p-5 sm:p-7">
        <h3 className="text-[17px] font-medium tracking-[-0.02em] text-ink">
            {afterReady && gw
              ? `The connection pool that cost ${pct(1 - before.rps / gw.throughput_rps, 0)} of throughput`
              : "The connection pool that capped throughput"}
          </h3>
        <p className="mt-2 max-w-[64ch] text-[14.5px] leading-6 text-ink-2">
          At 128 concurrent requests the first version did {int(before.rps)} req/s with a {ms(before.p99Ms)} p99. The
          bottleneck was httpx&apos;s connection pool, not the gateway&apos;s own work.{" "}
          {afterReady && gw && direct ? (
            <>
              After moving upstream calls to aiohttp it does {rps(gw.throughput_rps)} with a {ms(gw.p99_ms)} p99, against
              an upstream that does {rps(direct.throughput_rps)} when called directly.
            </>
          ) : (
            <span className="text-muted">The after numbers appear here once the overhead benchmark is re-run on the aiohttp client.</span>
          )}
        </p>
        <dl className="mt-6 grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-3">
          {[
            { k: "httpx, before", v: `${int(before.rps)} req/s`, s: `p99 ${ms(before.p99Ms)}` },
            { k: "aiohttp, after", v: afterReady && gw ? rps(gw.throughput_rps) : "pending", s: afterReady && gw ? `p99 ${ms(gw.p99_ms)}` : "re-run in progress", accent: true },
            { k: "upstream, direct", v: direct ? rps(direct.throughput_rps) : "pending", s: direct ? `p99 ${ms(direct.p99_ms)}` : "" },
          ].map((c) => (
            <div key={c.k} className="bg-surface px-4 py-4">
              <dt className="text-[12px] text-muted">{c.k}</dt>
              <dd className={`tabular mt-1 text-[22px] leading-7 tracking-[-0.02em] ${c.accent ? "text-accent-ink" : "text-ink"}`}>{c.v}</dd>
              <dd className="font-mono text-[11.5px] text-muted">{c.s}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-4 flex flex-wrap gap-x-5 gap-y-2">
          {exists(adr) && <ExtLink href={blob(adr)}>ADR 0003: aiohttp for upstream calls</ExtLink>}
          {overhead && (
            <Link href={href} className="inline-flex items-center gap-1 text-[14px] text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
              Overhead run details
              <ArrowRight size={12} className="text-muted" aria-hidden />
            </Link>
          )}
        </p>
      </div>
    </Section>
  );
}

function ProofTile({
  title,
  rows,
  href,
}: {
  title: string;
  rows: { k: string; v: string; strong?: boolean }[];
  href?: string;
}) {
  const body = (
    <>
      <h3 className="text-[14px] font-medium text-ink">{title}</h3>
      <dl className="mt-4 space-y-3">
        {rows.map((r) => (
          <div key={r.k}>
            <dt className="text-[12px] text-muted">{r.k}</dt>
            <dd className={`tabular mt-0.5 text-[17px] tracking-[-0.01em] ${r.strong ? "text-ink" : "text-ink-2"}`}>{r.v}</dd>
          </div>
        ))}
      </dl>
      {href && (
        <span className="mt-4 inline-flex items-center gap-1 text-[13px] text-muted group-hover:text-ink">
          Run details <ArrowRight size={12} aria-hidden />
        </span>
      )}
    </>
  );
  return href ? (
    <Link href={href} className="group block bg-surface p-5 transition-colors duration-150 hover:bg-tray sm:p-6">
      {body}
    </Link>
  ) : (
    <div className="bg-surface p-5 sm:p-6">{body}</div>
  );
}

function NumberedBlock({
  n,
  title,
  text,
  links,
  children,
}: {
  n: string;
  title: string;
  text: string;
  links: { href: string; label: string; show: boolean }[];
  children?: ReactNode;
}) {
  const shown = links.filter((l) => l.show);
  return (
    <li className="grid gap-2 py-7 sm:grid-cols-[72px_1fr] sm:gap-6">
      <span className="font-mono text-[12px] text-accent-ink">{n}</span>
      <div>
        <h3 className="text-[18px] font-medium tracking-[-0.02em] text-ink">{title}</h3>
        <p className="mt-2 max-w-[62ch] text-[14.5px] leading-6 text-muted">{text}</p>
        {children}
        {shown.length > 0 && (
          <p className="mt-4 flex flex-wrap gap-x-5 gap-y-2">
            {shown.map((l) => (
              <ExtLink key={l.label} href={l.href}>
                {l.label}
              </ExtLink>
            ))}
          </p>
        )}
      </div>
    </li>
  );
}
