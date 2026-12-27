import Image from "next/image";
import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight, ArrowUpRight, GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { Frame, gutter } from "@/components/frame";
import { ButtonLink } from "@/components/ui/button";
import { CopyCommand } from "@/components/copy-command";
import { AgentPrompt } from "@/components/agent-prompt";
import { Quickstart } from "@/components/quickstart";
import { RequestPath } from "@/components/request-path";
import { FailoverScene } from "@/components/failover-scene";
import { BreakerCard, LedgerCard, RouteCard } from "@/components/feature-cards";
import { Replays } from "@/components/replays";
import { Benchmarks } from "@/components/benchmarks";
import {
  CLAIMBENCH,
  CLAIMBENCH_SITE,
  GITHUB,
  SITE,
  blob,
  cache,
  chaos,
  engineering,
  exists,
  gatewayConfig,
  overhead,
  reproduceCommand,
  routerEval,
  routerWeights,
  runHref,
  tree,
} from "@/lib/data";
import { benchTabs, methodology } from "@/lib/bench-build";
import { outageWaits, replays } from "@/lib/replays";
import { date, int, ms, pct, rps } from "@/lib/format";
import { prettyModel } from "@/lib/models";
import firstScreenV1 from "@/public/story/v1.png";
import firstScreenV2 from "@/public/story/v2.png";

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
  const targetId = (t?: { provider: string; model: string }) => (t ? `${t.provider}/${t.model}` : "openrouter/model");
  const tabs = benchTabs();
  const method = methodology();
  const eng = engineering();
  const inMemory = addedMs("gateway (memory state)");
  const shared = addedMs("gateway (Redis + Postgres state)");

  return (
    <Frame>
      <Hero />

      {/* How it works */}
      <Section id="how">
        <SectionTitle id="how-title" lead="Your app sends its questions to Switchyard instead of straight to one AI company.">
          How it works
        </SectionTitle>
        <ol className="mt-10 grid gap-px border border-line bg-line sm:grid-cols-2">
          {STEPS.map((step, i) => (
            <li key={step.title} className="bg-surface p-5 sm:p-6">
              <span className="font-mono text-[12px] text-accent-ink">{i + 1}</span>
              <p className="mt-2 text-balance text-[16px] font-medium leading-6 tracking-[-0.01em] text-ink">{step.title}</p>
              <p className="mt-1.5 text-[14px] leading-6 text-muted">{step.text}</p>
            </li>
          ))}
        </ol>
      </Section>

      {/* Recorded requests */}
      <Section id="replays">
        <SectionTitle
          id="replays-title"
          lead="These are recordings of requests that really went through Switchyard."
          rest="Nothing on this page calls an AI model, so it costs nobody anything."
        >
          Watch it happen
        </SectionTitle>
        <div className="mt-10">
          <Replays items={replays()} />
        </div>
      </Section>

      {/* Run it */}
      <Section id="run">
        <SectionTitle
          id="run-title"
          lead="Switchyard runs on your computer or your server, with your own key for the AI models."
          rest="On your computer it stops at $1 a day until you change that. Without a key it uses simulated models, for free."
        >
          Run it yourself
        </SectionTitle>
        <Quickstart className="mt-10" />
        <AgentPrompt site={SITE} className="mt-3" />
      </Section>

      {/* Under the hood */}
      <Section id="internals">
        <SectionTitle id="internals-title" lead="For engineers: the path of one request, and the exact rule each part follows.">
          Under the hood
        </SectionTitle>
        <div className="mt-10">
          <RequestPath models={fast.map((t) => t.model)} />
        </div>
        <div className="mt-12 divide-y divide-line border-y border-line sm:mt-14">
          <Part
            title="Retry, switch, then skip"
            lead="Errors that may pass (429, 5xx, dropped connections) are retried with a random, growing delay, then the next model in the list is asked. A timeout moves on at once."
            rest={`After ${cfg.breakerThreshold ?? 5} failures in a row a model is skipped for ${cfg.breakerResetS ?? 30} seconds. This is called a circuit breaker.`}
          >
            <BreakerCard target={targetId(fast[0])} threshold={cfg.breakerThreshold ?? 5} resetS={cfg.breakerResetS ?? 30} />
          </Part>
          <Part
            title="Saved replies and the cost record"
            lead="A reply is saved only when the request asks for no randomness (temperature 0), and reused only when the whole request matches."
            rest="Every request is charged to the app and feature that sent it, at the price the provider billed. Reuse is recorded with what it would have cost."
          >
            <LedgerCard result={cache} />
          </Part>
          <Part
            title="Choosing a model"
            lead="Name a route, fast or smart, and you get its list of models in order. Or ask for auto, and a simple rule picks the route."
            rest={routerVerdict()}
          >
            <RouteCard weights={routerWeights()} threshold={cfg.threshold} />
          </Part>
        </div>
        <h3 className="mt-12 text-[14px] leading-6 text-ink">
          The models in the starter setup <span className="text-muted">(edit one file to change them)</span>
        </h3>
        <ul className="mt-4 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-3">
          {cfg.targets.map((t) => {
            const m = prettyModel(t.model);
            return (
              <li key={`${t.route}-${t.model}`} className="bg-surface px-4 py-3.5 sm:px-5">
                <span className="block text-[15px] font-medium tracking-[-0.01em] text-ink">{m.name}</span>
                <span className="mt-0.5 block text-[12.5px] text-muted">
                  {m.vendor}, {t.route}
                </span>
              </li>
            );
          })}
        </ul>
      </Section>

      {/* Benchmarks */}
      <Section id="benchmarks">
        <SectionTitle
          id="benchmarks-title"
          lead="Every number here is read from a result file in the repository when the site is built."
          rest="Click any value for its timeline, phase table, config and the command that reproduces it."
        >
          Benchmarks
        </SectionTitle>
        <div className="mt-10">
          <Benchmarks tabs={tabs} />
        </div>
        {inMemory != null && shared != null && (
          <p className="mt-5 text-[14.5px] leading-6 text-ink-2">
            At the median, the gateway adds up to {inMemory.toFixed(1)} ms with the default in-memory storage and up to{" "}
            {shared.toFixed(1)} ms with Redis and Postgres, which several gateways can share.
          </p>
        )}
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
        <PoolStory />
      </Section>

      {/* From v1 to v2 */}
      <Section id="story">
        <SectionTitle
          id="story-title"
          lead="v1 is release 0.1.0, from December 10, 2026. v2 is the work happening now, planned as release 2.0.0."
        >
          From v1 to v2
        </SectionTitle>
        <VersionStory />
      </Section>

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
            text="What the server does, why each choice was made, and what it deliberately does not do."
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

      {/* Sibling project */}
      <Section id="claimbench">
        <SectionTitle
          id="claimbench-title"
          lead="ClaimBench tests whether AI agents, which are AIs that take actions, really did what they say they did."
          rest="It is the sibling of this project: Switchyard keeps the answers coming, ClaimBench checks if you can believe them."
        >
          The other half: ClaimBench
        </SectionTitle>
        <div className="mt-7 flex flex-wrap gap-3">
          <ButtonLink href={CLAIMBENCH_SITE} variant="secondary" iconRight={<ArrowUpRight />}>
            Visit ClaimBench
          </ButtonLink>
          <ButtonLink href={CLAIMBENCH} variant="secondary" icon={<GithubLogo />}>
            Its code
          </ButtonLink>
        </div>
      </Section>
    </Frame>
  );

}

const STEPS = [
  {
    title: "Your app sends a question",
    text: "It goes to Switchyard, which holds your keys for the AI companies so your app never has to.",
  },
  {
    title: "Asked before? The saved answer comes back for $0",
    text: "Only for an exact repeat, and only when your app asks for repeatable answers.",
  },
  {
    title: "New? It asks a model, and a backup if that fails",
    text: "It retries short glitches first. A model that keeps failing is skipped for a while, so nobody waits on it.",
  },
  {
    title: "Your app gets the answer, and you get the cost",
    text: "Each cost is filed under the app and feature that asked, so you can explain the bill.",
  },
];

/** The most the gateway added to the median answer at any tested load, for one kind of storage. */
function addedMs(variant: string): number | null {
  const rows = overhead?.rows.filter((r) => r.variant === variant) ?? [];
  if (!rows.length) return null;
  return Math.max(
    ...rows.map((r) => {
      const direct = overhead?.rows.find((d) => d.variant === "direct" && d.concurrency === r.concurrency);
      return (r.p50_ms ?? 0) - (direct?.p50_ms ?? 0);
    }),
  );
}

/** The first screen: problem, what this is, results. Plain words only; every number is read from a result file. */
function Hero() {
  const hang = chaos?.runs.find((r) => r.shape === "hang" && r.breaker);
  const waited = outageWaits();
  const added = addedMs("gateway (memory state)");
  const results = [
    {
      value: hang ? `${int(hang.phases.outage.ok)} of ${int(hang.phases.outage.requests)}` : "pending",
      text: "questions answered while the main model was frozen",
      href: runHref("chaos", "hang-breaker"),
    },
    {
      value: cache ? pct(cache.saved_fraction, 0) : "pending",
      text: "lower AI bill when most questions are exact repeats",
      href: runHref("cache", "zipf"),
    },
    {
      value: added != null ? `about ${(added / 1000).toFixed(3)} s` : "pending",
      text: "extra wait for a typical answer, in the default setup",
      href: runHref("overhead", "memory-state"),
    },
  ];
  return (
    <section aria-labelledby="hero-title" className={`pb-12 pt-7 sm:pb-16 sm:pt-12 ${gutter}`}>
      <h1
        id="hero-title"
        className="text-balance font-serif text-[31px] font-normal leading-[1.12] tracking-[-0.025em] text-ink sm:text-[40px]"
      >
        When one AI model fails, your app still answers.
      </h1>
      <p className="mt-3.5 max-w-[66ch] text-pretty text-[15px] leading-6 text-ink-2 sm:mt-4 sm:text-[16px] sm:leading-7">
        AI models get overloaded, and your customers see the error. Switchyard is a small server you start with one
        command. It sits between your app and models such as Claude and GPT. When one fails, it asks another.
      </p>
      <div className="mt-5 sm:mt-7">
        <FailoverScene />
      </div>
      <h2 className="sr-only">Results</h2>
      <ul className="grid gap-px border border-t-0 border-line bg-line sm:grid-cols-3">
        {results.map((r) => (
          <li key={r.text}>
            <Link
              href={r.href}
              className="grid h-full grid-cols-[128px_1fr] items-center gap-x-3 bg-surface px-3 py-2.5 transition-colors duration-150 hover:bg-tray sm:block sm:px-5 sm:py-4"
            >
              <span className="tabular block whitespace-nowrap text-[19px] leading-7 tracking-[-0.02em] text-accent-ink sm:text-[24px] sm:leading-8">
                {r.value}
              </span>
              <span className="block text-balance text-[13px] leading-[18px] text-ink-2 sm:mt-0.5 sm:text-[13.5px] sm:leading-5">{r.text}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-2.5 text-[12.5px] leading-5 text-muted">
        {waited && hang && (
          <>
            During the freeze, {int(waited)} of the {int(hang.phases.outage.requests)} questions reached the frozen model
            first and waited about 1 second for the backup.{" "}
          </>
        )}
        Measured on one laptop with simulated AI models, not real customers.
      </p>
      <div className="mt-6 flex flex-wrap gap-3">
        <ButtonLink href="#replays" size="md" iconRight={<ArrowRight weight="bold" />}>
          Watch it happen
        </ButtonLink>
        <ButtonLink href="#run" variant="secondary" size="md">
          Run it yourself
        </ButtonLink>
      </div>
    </section>
  );
}

/** One part of the gateway: what it does on the left, the real shape of its output on the right. */
function Part({ title, lead, rest, children }: { title: string; lead: string; rest: string; children: ReactNode }) {
  return (
    <section className="grid gap-6 py-8 sm:grid-cols-[1fr_400px] sm:items-start sm:gap-8 sm:py-10">
      <div>
        <h3 className="text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">{title}</h3>
        <p className="mt-2.5 text-[14.5px] leading-6 text-ink">
          {lead} <span className="text-muted">{rest}</span>
        </p>
      </div>
      {children}
    </section>
  );
}

const FIRST_SCREENS = [
  {
    version: "v1",
    image: firstScreenV1,
    note: "Opened with shell commands",
    alt: "The v1 website: a headline, a paragraph of technical terms and a block of shell commands",
  },
  {
    version: "v2",
    image: firstScreenV2,
    note: "Opens with the problem",
    alt: "The v2 website: a picture of one question answered by a backup model, above three measured results",
  },
];

/** Before and after. A row says "Not yet" until the change works and is measured. */
function VersionStory() {
  const router = routerSummary();
  const matched = (p: { quality: number }) => Math.round(p.quality * (router?.scored ?? 0));
  const rows = [
    {
      topic: "Trying it",
      v1: "A live demo that spent the author's key.",
      v2: "Recorded requests here, and your own key on your computer.",
    },
    {
      topic: "Cheap or expensive model",
      v1: router
        ? `The automatic choice was as good as the expensive model on ${matched(router.policies.auto)} of ${router.scored} prompts. Always using the cheap one: ${matched(router.policies.always_fast)}, at ${pct(router.policies.always_fast.cost_usd / router.policies.auto.cost_usd, 0)} of the cost.`
        : "An automatic choice that was not measured.",
      v2: "The same rule, now described as weak.",
    },
    {
      topic: "Answers sent piece by piece",
      v1: "No.",
      v2: "Yes. A backup model can take over until the first words arrive. Tested with simulated models only.",
    },
    {
      topic: "Different from other gateways",
      v1: "No. Backup models and saved answers already existed elsewhere.",
      v2: "Not yet.",
    },
  ];
  return (
    <>
      <div className="mt-10 grid gap-6 sm:grid-cols-2 sm:gap-4">
        {FIRST_SCREENS.map((s) => (
          <figure key={s.version}>
            <Image
              src={s.image}
              alt={s.alt}
              sizes="(min-width: 640px) 420px, 100vw"
              className="h-auto w-full border border-line"
            />
            <figcaption className="mt-2.5 text-[13.5px] leading-5 text-muted">
              <span className="font-medium text-ink">{s.version}</span> {s.note}
            </figcaption>
          </figure>
        ))}
      </div>
      <dl className="mt-10 divide-y divide-line border-y border-line">
        {rows.map((r) => (
          <div key={r.topic} className="grid gap-x-4 gap-y-2 py-5 sm:grid-cols-[180px_1fr_1fr]">
            <dt className="text-[14.5px] font-medium leading-6 text-ink">{r.topic}</dt>
            <dd className="text-[14.5px] leading-6 text-muted">
              <span className="mr-2 font-mono text-[12px]">v1</span>
              {r.v1}
            </dd>
            <dd className="text-[14.5px] leading-6 text-ink">
              <span className="mr-2 font-mono text-[12px] text-accent-ink">v2</span>
              {r.v2}
            </dd>
          </div>
        ))}
      </dl>
      <p className="mt-5 flex flex-wrap gap-x-5 gap-y-2">
        <ExtLink href={blob("docs/v1-to-v2.md")}>The full story</ExtLink>
        <ExtLink href={`${GITHUB}/tree/v0.1.0`}>The v1 code</ExtLink>
      </p>
    </>
  );
}

function routerSummary() {
  return routerEval?.summary as
    | {
        scored: number;
        needs_smart: number;
        router: { confusion: { tp: number; fp: number } };
        policies: Record<"always_fast" | "auto", { quality: number; cost_usd: number }>;
      }
    | undefined;
}

/** What the router eval found, stated as counts so a weak result reads as one. */
function routerVerdict(): string {
  const summary = routerSummary();
  if (!summary) return "The score and its reasons come back in a response header.";
  const { tp, fp } = summary.router.confusion;
  const { always_fast: cheap, auto } = summary.policies;
  return `The rule is weak: of the ${tp + fp} times it paid for the expensive model, only ${tp} needed it. On ${summary.scored} test prompts, always using the cheap model matched the expensive one ${pct(cheap.quality, 0)} of the time, against ${pct(auto.quality, 0)} for the rule, at ${pct(cheap.cost_usd / auto.cost_usd, 0)} of the rule's cost.`;
}

/** The bug the overhead benchmark found: the before and after runs saved with ADR 0003. */
function PoolStory() {
  const adr = "docs/adr/0003-aiohttp-for-upstream-calls.md";
  // Recorded in ADR 0003 and its README, next to the raw output of both runs.
  const before = { rps: 284, p99Ms: 2848 };
  const after = { rps: 2429, p99Ms: 63 };
  const upstreamRps = 2424;
  return (
      <div className="mt-10 border border-line bg-surface p-5 sm:p-7">
        <h3 className="text-[17px] font-medium tracking-[-0.02em] text-ink">
          The bug this found: a connection pool that cost {pct(1 - before.rps / after.rps, 0)} of throughput
        </h3>
        <p className="mt-2 max-w-[64ch] text-[14.5px] leading-6 text-ink-2">
          At 128 concurrent requests the first version was slow because of httpx&apos;s connection pool, not the
          gateway&apos;s own work. Moving upstream calls to aiohttp fixed it.{" "}
          <span className="text-muted">These are separate 25-second runs with another load tool, so they differ slightly from the chart above.</span>
        </p>
        <dl className="mt-6 grid grid-cols-1 gap-px border border-line bg-line sm:grid-cols-3">
          {[
            { k: "httpx, before", v: rps(before.rps), s: `p99 ${ms(before.p99Ms)}` },
            { k: "aiohttp, after", v: rps(after.rps), s: `p99 ${ms(after.p99Ms)}`, accent: true },
            { k: "upstream, direct", v: rps(upstreamRps), s: "no gateway" },
          ].map((c) => (
            <div key={c.k} className="bg-surface px-4 py-4">
              <dt className="text-[12px] text-muted">{c.k}</dt>
              <dd className={`tabular mt-1 text-[22px] leading-7 tracking-[-0.02em] ${c.accent ? "text-accent-ink" : "text-ink"}`}>{c.v}</dd>
              <dd className="font-mono text-[11.5px] text-muted">{c.s}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-4 flex flex-wrap gap-x-5 gap-y-2">
          <ExtLink href={blob(adr)}>ADR 0003: aiohttp for upstream calls</ExtLink>
          <ExtLink href={tree("bench/results/adr-0003")}>Both raw runs</ExtLink>
        </p>
      </div>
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
