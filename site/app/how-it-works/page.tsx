import type { Metadata } from "next";
import type { ReactNode } from "react";
import { CopyCommand } from "@/components/copy-command";
import { Frame } from "@/components/frame";
import { Replays } from "@/components/replays";
import { RequestPath } from "@/components/request-path";
import { ExtLink, PageHead, Section } from "@/components/section";
import { Stops } from "@/components/track";
import { figure, h3, note, text } from "@/components/type";
import { CLAIMBENCH_SITE, blob, cache, engineering, exists, gatewayConfig, reproduceCommand, tree } from "@/lib/data";
import { date, int, pct, usd } from "@/lib/format";
import { prettyModel } from "@/lib/models";
import { replays } from "@/lib/replays";

export const metadata: Metadata = { title: "How it works" };

export default function Page() {
  const cfg = gatewayConfig();
  const failures = cfg.breakerThreshold ?? 5;
  const seconds = cfg.breakerResetS ?? 30;
  const fast = cfg.targets.filter((t) => t.route === "fast").map((t) => prettyModel(t.model).name);

  return (
    <Frame>
      <PageHead title="How it works">Your app sends its questions to Switchyard instead of straight to one AI company.</PageHead>

      <Section id="path">
        <RequestPath models={fast} failures={failures} seconds={seconds} />
        <div className="lg:mt-14">
          <Stops wideText items={STEPS.map((s) => ({ title: s.title, body: <p className={`mt-2 ${text}`}>{s.text}</p> }))} />
        </div>
      </Section>

      <Section id="replays" title="Watch it happen">
        <p className={`mt-4 max-w-[62ch] ${text}`}>
          These requests really went through Switchyard. They are recordings, so nothing here calls an AI model.
        </p>
        <div className="mt-10">
          <Replays items={replays()} />
        </div>
      </Section>

      <Section id="rules" title="The exact rules" band>
        <div className="mt-12 grid gap-x-16 gap-y-16 lg:grid-cols-2">
          <div>
            <h3 className={h3}>Retry, switch, then skip</h3>
            <p className={`mt-3 ${text}`}>
              Errors that may pass (429, 5xx, dropped connections) are retried after a random, growing delay. Then the next model is
              asked. After a timeout it is asked at once.
            </p>
            <Breaker failures={failures} seconds={seconds} />
          </div>
          <div>
            <h3 className={h3}>Saved answers and the cost record</h3>
            <p className={`mt-3 ${text}`}>
              An answer is saved only when the request asks for no randomness (temperature 0), and reused only when the whole request
              matches. Every request is charged to the app and feature that sent it, at the price the provider billed.
            </p>
            <Record />
          </div>
        </div>
      </Section>

      <div className="h-20 sm:h-28" />
      <Section id="checked" title="Check it yourself">
        <div className="mt-10 grid gap-x-16 gap-y-12 md:grid-cols-2">
          <Checks />
        </div>
      </Section>
    </Frame>
  );
}

const STEPS = [
  {
    title: "Your app asks",
    text: "Switchyard checks your app’s key. It holds your keys for the AI companies, so your app never has to.",
  },
  {
    title: "Asked before?",
    text: "Then the saved answer comes back for $0. Only for an exact repeat, and only when your app asks for repeatable answers.",
  },
  {
    title: "A model answers",
    text: "Or its backup, if it fails. A model that keeps failing is skipped for a while, so nobody waits for it.",
  },
  {
    title: "You see the cost",
    text: "Each cost is filed under the app and feature that asked, so you can explain the bill.",
  },
];

/** The circuit breaker: its three states, and what is stored for each. */
function Breaker({ failures, seconds }: { failures: number; seconds: number }) {
  const states = [
    { name: "Closed", tone: "text-good", text: "Requests go to the model.", stored: `fails < ${failures}` },
    {
      name: "Open",
      tone: "text-bad",
      text: `${failures} failures in a row: the model is skipped for ${seconds} seconds.`,
      stored: `open PX ${seconds * 1000}`,
    },
    { name: "Half open", tone: "text-accent-ink", text: "One request tries it again, however many servers you run. If it works, the breaker closes.", stored: "probe SET NX" },
  ];
  return (
    <>
      <p className={`mt-3 ${text}`}>Skipping a model like this is called a circuit breaker:</p>
      <dl className="mt-5 grid gap-4">
        {states.map((s) => (
          <div key={s.name} className="grid gap-x-5 sm:grid-cols-[96px_1fr]">
            <dt className={`text-[17px] font-medium leading-[27px] ${s.tone}`}>{s.name}</dt>
            <dd className={text}>
              {s.text} <code className="whitespace-nowrap font-mono text-[13px] text-muted">{s.stored}</code>
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}

/** What the usage endpoint said after the cache test. */
function Record() {
  if (!cache) throw new Error("The cost record needs bench/results/cache.json, and it is missing.");
  const rows = [
    ["Requests", int(cache.requests)],
    ["Answered from saved ones", int(Math.round(cache.hit_rate * cache.requests))],
    ["Cost", usd(cache.cost_with_cache_usd)],
    ["Saved", usd(cache.cost_without_cache_usd - cache.cost_with_cache_usd)],
  ];
  return (
    <>
      <dl className="mt-8 grid grid-cols-2 gap-x-8 gap-y-7">
        {rows.map(([k, v]) => (
          <div key={k} className="flex flex-col-reverse justify-end gap-2">
            <dt className="text-[15px] leading-5 text-ink-2">{k}</dt>
            <dd className={`text-[34px] sm:text-[44px] ${figure}`}>{v}</dd>
          </div>
        ))}
      </dl>
      <p className={`mt-6 ${note}`}>
        From the test of saved answers on {date(cache.environment.date)}, with simulated models and costs: {pct(cache.saved_fraction)} of
        the spend saved. Your own numbers: <code className="font-mono text-[13px]">GET /v1/usage?group_by=route</code>
      </p>
    </>
  );
}

function Checks() {
  const eng = engineering();
  const items: { title: string; text: string; links: { href: string; label: string; show?: boolean }[]; extra?: ReactNode }[] = [
    {
      title: "Every number, with one command",
      text: "The benchmarks start the real server in front of simulated models, and write the files that this site is built from.",
      extra: <CopyCommand command={reproduceCommand()} className="mt-4" />,
      links: [{ href: tree("bench"), label: "The benchmarks", show: exists("bench") }],
    },
    {
      title: "The tests",
      text: `${eng.tests.length} test files. Simulated models and a clock under test control make every retry, wait and time limit exact.`,
      links: [
        { href: tree("tests"), label: "The tests", show: eng.tests.length > 0 },
        { href: blob(`.github/workflows/${eng.workflows[0]}`), label: "They run on every change", show: eng.workflows.length > 0 },
      ],
    },
    {
      title: "The reasons",
      text: "What the server does, why each choice was made, and what it leaves out on purpose.",
      links: [
        { href: blob("DESIGN.md"), label: "The design", show: eng.hasDesign },
        { href: tree("docs/adr"), label: `${eng.adrs.length} decisions`, show: eng.adrs.length > 0 },
        { href: blob("src/switchyard/telemetry.py"), label: "Tracing", show: eng.hasTelemetry },
      ],
    },
    {
      title: "A second project that tests it",
      text: "ClaimBench tests if AI agents really did what they say. It uses Switchyard like any other app does, and it finds our mistakes.",
      links: [{ href: CLAIMBENCH_SITE, label: "ClaimBench" }],
    },
  ];
  return items.map((c) => (
    <div key={c.title} className="min-w-0">
      <h3 className={h3}>{c.title}</h3>
      <p className={`mt-2 max-w-[56ch] ${text}`}>{c.text}</p>
      {c.extra}
      <p className="mt-4 flex flex-wrap gap-x-6 gap-y-2">
        {c.links
          .filter((l) => l.show !== false)
          .map((l) => (
            <ExtLink key={l.label} href={l.href}>
              {l.label}
            </ExtLink>
          ))}
      </p>
    </div>
  ));
}
