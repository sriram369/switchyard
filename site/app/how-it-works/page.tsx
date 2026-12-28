import type { Metadata } from "next";
import type { ReactNode } from "react";
import { CopyCommand } from "@/components/copy-command";
import { BreakerCard, LedgerCard } from "@/components/feature-cards";
import { FailoverScene } from "@/components/failover-scene";
import { Frame, gutter } from "@/components/frame";
import { Replays } from "@/components/replays";
import { RequestPath } from "@/components/request-path";
import { ExtLink, Section, SectionTitle } from "@/components/section";
import { CLAIMBENCH_SITE, blob, cache, engineering, exists, gatewayConfig, reproduceCommand, tree } from "@/lib/data";
import { replays } from "@/lib/replays";

export const metadata: Metadata = { title: "How it works" };

export default function Page() {
  const cfg = gatewayConfig();
  const fast = cfg.targets.filter((t) => t.route === "fast");
  const targetId = (t?: { provider: string; model: string }) => (t ? `${t.provider}/${t.model}` : "openrouter/model");
  const eng = engineering();

  return (
    <Frame>
      <div className={`py-10 sm:py-14 ${gutter}`}>
        <FailoverScene />
      </div>
      {/* How it works */}
      <Section id="how">
        <SectionTitle page id="how-title" lead="Your app sends its questions to Switchyard instead of straight to one AI company.">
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
        </div>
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
