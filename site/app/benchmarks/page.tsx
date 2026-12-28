import type { Metadata } from "next";
import Link from "next/link";
import { Benchmarks } from "@/components/benchmarks";
import { Frame } from "@/components/frame";
import { ExtLink, Section, SectionTitle } from "@/components/section";
import { benchTabs, methodology } from "@/lib/bench-build";
import { GITHUB, blob, cache, chaos, overhead, runHref } from "@/lib/data";
import { date, int, pct } from "@/lib/format";
import { outageWaits } from "@/lib/replays";

export const metadata: Metadata = { title: "Benchmarks" };

export default function Page() {
  const tabs = benchTabs();
  const method = methodology();
  const inMemory = addedMs("gateway (memory state)");
  const shared = addedMs("gateway (Redis + Postgres state)");

  return (
    <Frame>
      {/* Benchmarks */}
      <Section id="benchmarks">
        <SectionTitle
          page
          id="benchmarks-title"
          lead="Every number here is read from a result file in the repository when the site is built."
          rest="Click any value for its timeline, phase table, config and the command that reproduces it."
        >
          Benchmarks
        </SectionTitle>
        <Summary />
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
    </Frame>
  );
}

/** The three results in plain words, before the charts. */
function Summary() {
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
    <>
      <ul className="mt-10 grid gap-px border border-line bg-line sm:grid-cols-3">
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
        {waited > 0 && hang && (
          <>
            During the freeze, {int(waited)} of the {int(hang.phases.outage.requests)} questions reached the frozen model
            first and waited about 1 second for the backup.{" "}
          </>
        )}
        Measured on one laptop with simulated AI models, not real customers.
      </p>
    </>
  );
}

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
