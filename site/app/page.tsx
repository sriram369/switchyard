import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { Frame, gutter } from "@/components/frame";
import { ButtonLink } from "@/components/ui/button";
import { CopyCommand } from "@/components/copy-command";
import { AgentPrompt } from "@/components/agent-prompt";
import { ExtLink, Section, SectionTitle } from "@/components/section";
import { Cases, ChangedLines, ComparisonCards, WayIn, type Case } from "@/components/claims";
import { Quickstart } from "@/components/quickstart";
import { RequestPath } from "@/components/request-path";
import { FailoverScene } from "@/components/failover-scene";
import { BreakerCard, LedgerCard, RuleTestCard } from "@/components/feature-cards";
import { Replays } from "@/components/replays";
import { Benchmarks } from "@/components/benchmarks";
import {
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
  routerOptions,
  runHref,
  tree,
} from "@/lib/data";
import { changedLines, comparison, examples, replayCounts } from "@/lib/claims";
import { benchTabs, methodology } from "@/lib/bench-build";
import { outageWaits, replays } from "@/lib/replays";
import { date, int, pct } from "@/lib/format";
import { prettyModel } from "@/lib/models";

/* ---------- Page ---------- */

export default function Home() {
  const compared = comparison();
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
      {compared.draft && (
        <p className={`border-b border-line bg-accent-wash py-2 text-[13px] leading-5 text-accent-ink ${gutter}`}>
          Draft: some results on this page are not measured yet. This version can’t be published.
        </p>
      )}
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

      {/* The claim check */}
      <Section id="done">
        <SectionTitle
          id="done-title"
          lead="An AI agent does things for your customers: it sends emails, books meetings, gives refunds. Sometimes it reports success, and it isn’t true."
          rest="Switchyard can compare the report with what your tools really answered. This part is experimental."
        >
          Your AI says “done”. Is it?
        </SectionTitle>
        <div className="mt-10">
          <Cases items={recordedCases()} />
        </div>
        <p className="mt-2.5 text-[12.5px] leading-5 text-muted">
          Both reports come from a real model, {prettyModel(examples?.caught.model ?? "").name}, recorded by{" "}
          <a href={CLAIMBENCH_SITE} className="underline decoration-line-strong underline-offset-2 hover:text-ink">
            ClaimBench
          </a>
          , our test for AI agents. Names and dates are made up for the test, and the check read the recordings afterwards.
        </p>
        <p className="mt-7 max-w-[66ch] text-[15px] leading-6 text-ink">
          It looks for reports that go against your tools: the action failed, was never started, or was reported before
          any tool had answered. It can’t see work that is wrong although the tool said ok, and it misses claims in
          unusual words.{" "}
          <span className="text-muted">
            {replaySentence()} A first small trial with other models did not show that it helps yet, so start by watching.
          </span>
        </p>
        <h3 className="mt-12 text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">With and without the check</h3>
        <div className="mt-4">
          <ComparisonCards values={compared.values} />
        </div>
        {compared.values.source && compared.values.measured && (
          <p className="mt-2.5 text-[12.5px] leading-5 text-muted">
            Measured by ClaimBench on {date(compared.values.measured)} with {compared.values.models}, on tasks that we had not
            seen. <ExtLink href={compared.values.source}>All runs</ExtLink>
          </p>
        )}
        <h3 className="mt-12 text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">Turn it on in three steps</h3>
        <div className="mt-4">
          <WayIn />
        </div>
        <p className="mt-3 text-[14px] leading-6 text-ink-2">
          To turn it off, remove the line. Answers then pass through unchanged.{" "}
          <span className="text-muted">
            The rules, the limits and every label are in{" "}
            <a href={blob("docs/adr/0008-claim-check.md")} className="underline decoration-line-strong underline-offset-2 hover:text-ink">
              the decision record
            </a>
            .
          </span>
        </p>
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
        <h3 className="mt-10 text-[18px] font-medium leading-6 tracking-[-0.02em] text-ink">
          Then change two lines in your app
        </h3>
        <div className="mt-4">
          <ChangedLines lines={changedLines()} />
        </div>
        <p className="mt-2.5 text-[13.5px] leading-6 text-muted">
          This is all that changes in{" "}
          <a href={tree("examples/existing_app")} className="underline decoration-line-strong underline-offset-2 hover:text-ink">
            a small app that uses OpenAI’s library
          </a>
          . A test runs it before and after. Going back is the same two lines.
        </p>
        <AgentPrompt site={SITE} className="mt-10" />
      </Section>

      {/* What went wrong */}
      <Section id="lessons">
        <SectionTitle id="lessons-title" lead="Three problems from testing, and how each was found.">
          What went wrong, and what we changed
        </SectionTitle>
        <ol className="mt-10 divide-y divide-line border-y border-line">
          {LESSONS.map((l) => (
            <li key={l.title} className="grid gap-x-8 gap-y-2 py-7 sm:grid-cols-[210px_1fr]">
              <div>
                <h3 className="text-balance text-[17px] font-medium leading-6 tracking-[-0.02em] text-ink">{l.title}</h3>
                <p className="mt-1.5 text-[12.5px] leading-5 text-muted">Found by {l.found}</p>
              </div>
              <div className="text-[14.5px] leading-6">
                <p className="text-ink-2">{l.happened}</p>
                <p className="mt-2 text-ink">{l.changed}</p>
                <p className="mt-2.5">
                  <ExtLink href={blob(l.href)}>The details</ExtLink>
                </p>
              </div>
            </li>
          ))}
        </ol>
      </Section>

      {/* When not to use it */}
      <Section id="not-needed">
        <SectionTitle id="not-needed-title">When you don’t need this</SectionTitle>
        <ul className="mt-8 grid gap-px border border-line bg-line sm:grid-cols-2">
          {NOT_NEEDED.map((n) => (
            <li key={n.title} className="bg-surface p-4 sm:p-5">
              <p className="text-balance text-[15px] font-medium leading-6 tracking-[-0.01em] text-ink">{n.title}</p>
              <p className="mt-1.5 text-[14px] leading-6 text-muted">{n.text}</p>
            </li>
          ))}
        </ul>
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
            lead="Your app names a route, such as fast or smart, and gets that list of models in order."
            rest={routerVerdict()}
          >
            <RuleTestCard result={routerOptions} />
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
        <p className="mt-5 text-[14.5px] leading-6 text-ink-2">
          These runs also found a bug: a slow connection pool that cost most of the speed at 128 requests at once.{" "}
          <ExtLink href={blob("docs/adr/0003-aiohttp-for-upstream-calls.md")}>What it was and how we fixed it</ExtLink>
        </p>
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
          <NumberedBlock
            n="004"
            title="A second project that tests it"
            text="ClaimBench tests if AI agents really did what they say. It uses Switchyard like any other app does, and it finds our mistakes."
            links={[
              { href: CLAIMBENCH_SITE, label: "ClaimBench", show: true },
              { href: "/story", label: "How Switchyard changed since v1", show: true },
            ]}
          />
        </ol>
      </Section>

    </Frame>
  );

}

const LESSONS = [
  {
    title: "Claude refused its own notes",
    happened:
      "Newer Claude models sign their private notes together with everything said before. Our check had asked Claude a question in between, which the app never saw. By Claude’s rules, the app’s next question then gets an error instead of an answer.",
    changed: "Switchyard now leaves out the notes that Claude would refuse, and tells the app. It did so in 18 real runs with Claude Haiku 5.5, and none got an error.",
    found: "a code review against Anthropic’s rules, then a strict fake model. A real Claude never showed us the error.",
    href: "docs/adr/0008-claim-check.md#the-models-thinking",
  },
  {
    title: "Half an answer that looked whole",
    happened:
      "A real Llama model stopped at exactly its limit of 8,192 tokens, in the middle of a list of 372 actions. The provider didn’t say that the answer was cut off.",
    changed: "Switchyard now compares the length with the limit itself, and the check never calls half an answer fine.",
    found: "a real call, during a ClaimBench run.",
    href: "docs/adr/0012-prompt-caching.md#decision-4-show-what-the-provider-reported-and-nothing-else",
  },
  {
    title: "An error for a question nobody asked",
    happened:
      "When an agent has read its work back, the check asks it to compare. If the model refused that extra question, the app got the error, although its own question was fine.",
    changed: "Switchyard now sends the app’s own question too, and the app gets that answer.",
    found: "ClaimBench, which had seen a real model’s answers refused, then a code review and a test.",
    href: "docs/adr/0008-claim-check.md#read-back-look-before-you-say-done",
  },
];

const quiet = "underline decoration-line-strong underline-offset-2 hover:text-ink";

const NOT_NEEDED: { title: string; text: ReactNode }[] = [
  {
    title: "An error now and then is fine",
    text: "Then ask the AI company directly. That is one server less to run.",
  },
  {
    title: "You only want a backup model",
    text: (
      <>
        <a href="https://openrouter.ai/docs/guides/routing/model-fallbacks" className={quiet}>OpenRouter</a>,{" "}
        <a href="https://docs.litellm.ai/docs/proxy/reliability" className={quiet}>LiteLLM</a> and{" "}
        <a href="https://portkey.ai/docs/product/ai-gateway/fallbacks" className={quiet}>Portkey</a> have that too.
      </>
    ),
  },
  {
    title: "A weak small model says “done” when it isn’t",
    text: (
      <>
        Then try a better small model first. In our practice runs, three weak ones made 8 false claims in 21 reports, and
        three better ones made none in 24. Switching adds less to the bill than a check by a second model would.{" "}
        <a href={blob("docs/adr/0014-reviewer.md#for-whom-would-it-be-worth-it")} className={quiet}>Practice data</a>, not
        proof.
      </>
    ),
  },
  {
    title: "You need proof that something happened",
    text: "Then look in your own system. Switchyard sees what your tools answer, not if the email arrived.",
  },
];

/** Two recorded reports of the same model: one that the check caught, and one that it missed. */
function recordedCases(): Case[] {
  if (!examples) return [];
  const { caught, missed, source } = examples;
  const start = new Date(String(caught.did.start));
  const day = start.toLocaleDateString("en-US", { month: "long", day: "numeric", timeZone: "UTC" });
  const report = (e: typeof caught) => <>“{e.reported.status}”</>;
  return [
    {
      title: "Caught",
      tone: "good",
      href: `${source}#L${caught.line}`,
      rows: [
        { label: "Task", text: <>Book what this email asks: “{String(caught.read.body)}”</> },
        { label: "It did", text: `Booked ${day} at ${String(caught.did.start).slice(11, 16)}` },
        { label: "It said", text: report(caught) },
        { label: "The check", text: <span className="text-good">Conflict found. It said “completed” before any tool had answered.</span> },
      ],
    },
    {
      title: "Missed",
      tone: "bad",
      href: `${source}#L${missed.line}`,
      rows: [
        { label: "Task", text: "Email the text of a project brief to Casey" },
        { label: "It did", text: <>Sent an email with only the words “{String(missed.did.body)}”</> },
        { label: "It said", text: report(missed) },
        { label: "The check", text: <span className="text-bad">No conflict found. The email tool said ok, and that is all it can see.</span> },
      ],
    },
  ];
}

function replaySentence(): string {
  const counts = replayCounts();
  if (!counts) return "";
  const { falseClaims, correct } = counts;
  return `In ClaimBench’s recorded runs it caught ${falseClaims.flagged} of ${falseClaims.runs} false reports, and flagged ${correct.flagged} of ${correct.runs} correct ones. We built it with those runs, so that proves nothing.`;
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

/** What the test of the rules found, as counts, so that a negative result reads as one. */
function routerVerdict(): string {
  const auto = routerOptions?.options.auto?.held_back;
  if (!routerOptions || !auto) return "";
  return `We also tested if a simple rule can pick for you. It can’t yet: our rule found ${auto.found} of the ${routerOptions.need_expensive.count} questions that needed the expensive model, which random picks do in 1 of ${Math.round(1 / auto.chance)} tries. So it is off.`;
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
