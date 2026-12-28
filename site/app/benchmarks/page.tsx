import type { Metadata } from "next";
import Link from "next/link";
import { Benchmarks } from "@/components/benchmarks";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { figure, note, text } from "@/components/type";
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
      <PageHead title="Benchmarks">
        Every number is read from a result file when this site is built. Click a value for its test, the raw data and the command that repeats it.
      </PageHead>
      <Section id="results">
        <Summary />
      </Section>
      <Section id="charts" title="Every test" band>
        <div className="mt-10">
          <Benchmarks tabs={tabs} />
        </div>
      </Section>
      <div className="h-20 sm:h-28" />
      <Section id="method" title="How we measured">
        <div className="mt-6 grid gap-x-16 gap-y-6 md:grid-cols-2">
        {inMemory != null && shared != null && (
          <p className={text}>
            At the median, the gateway adds up to {inMemory.toFixed(1)} ms with the default in-memory storage and up to{" "}
            {shared.toFixed(1)} ms with Redis and Postgres, which several gateways can share.
          </p>
        )}
        <p className={text}>
          These runs also found a bug: a slow connection pool that cost most of the speed at 128 requests at once.{" "}
          <ExtLink href={blob("docs/adr/0003-aiohttp-for-upstream-calls.md")}>What it was and how we fixed it</ExtLink>
        </p>
        </div>
        {method && (
          <p className={`mt-10 max-w-[100ch] ${note}`}>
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
      value: hang ? int(hang.phases.outage.ok) : "pending",
      text: hang ? `of ${int(hang.phases.outage.requests)} questions answered while the main model was frozen` : "",
      href: runHref("chaos", "hang-breaker"),
    },
    {
      value: cache ? pct(cache.saved_fraction, 0) : "pending",
      text: "lower AI bill when most questions are exact repeats",
      href: runHref("cache", "zipf"),
    },
    {
      value: added != null ? `${(added / 1000).toFixed(3)} s` : "pending",
      text: "is about the extra wait for a typical answer, in the default setup",
      href: runHref("overhead", "memory-state"),
    },
  ];
  return (
    <>
      <ul className="grid gap-x-16 gap-y-10 md:grid-cols-3">
        {results.map((r) => (
          <li key={r.text}>
            <Link href={r.href} className="group block">
              <span className={`block whitespace-nowrap text-[56px] lg:text-[72px] ${figure}`}>{r.value}</span>
              <span className={`mt-4 block text-balance underline decoration-line-strong underline-offset-4 group-hover:decoration-ink ${text}`}>{r.text}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className={`mt-10 max-w-[80ch] ${note}`}>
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
