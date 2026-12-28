import type { Metadata } from "next";
import { Cases, ComparisonResults, WayIn, type Case } from "@/components/claims";
import { Frame } from "@/components/frame";
import { ExtLink, PageHead, Section } from "@/components/section";
import { link, note, text } from "@/components/type";
import { comparison, examples, replayCounts } from "@/lib/claims";
import { CLAIMBENCH, CLAIMBENCH_SITE, blob } from "@/lib/data";
import { date } from "@/lib/format";
import { prettyModel } from "@/lib/models";

export const metadata: Metadata = { title: "Claim check" };

/** Fixed commits, so the links also work before that work is on ClaimBench's main branch. */
const FIRST_RUN = `${CLAIMBENCH}/blob/e649523c0f2db08138fcd87a594689de267130c2/results/v2/2026-12-27-pilot/reading.md`;
const SECOND_RUN = `${CLAIMBENCH}/blob/3b0de7ee520af2d4e265d2f2940e8ac2afc2690d/results/v2/2026-12-27-second-pilot/reading.md`;

export default function Page() {
  const result = comparison();
  return (
    <Frame>
      <PageHead title="Your AI says “done”. Is it?">
        An AI agent does things for your customers, such as sending a refund. Sometimes it reports success, and it isn’t true. Switchyard can compare
        the report with what your tools really answered. This part is experimental.
      </PageHead>

      <Section id="cases">
        <Cases items={recordedCases()} />
        <p className={`mt-10 max-w-[80ch] ${note}`}>
          Both reports come from a real model, {prettyModel(examples?.caught.model ?? "").name}, recorded by{" "}
          <a href={CLAIMBENCH_SITE} className={link}>
            ClaimBench
          </a>
          , our test for AI agents. Names and dates are made up for the test, and the check read the recordings afterwards.
        </p>
      </Section>

      <Section id="result" title="Does it help?" band>
        {result ? (
          <>
            <ComparisonResults values={result} />
            <p className={`mt-10 max-w-[80ch] ${note}`}>
              Measured by ClaimBench on {date(result.measured)} with {result.models}, on tasks that we had not seen.{" "}
              <a href={result.source} className={link}>
                All runs
              </a>
            </p>
          </>
        ) : (
          <p className="mt-6 max-w-[40ch] text-pretty text-[24px] leading-[34px] tracking-[-0.02em] text-ink sm:text-[28px] sm:leading-[38px]">
            We don’t know yet. The full test hasn’t run, and two small practice runs didn’t show that it helps:{" "}
            <a href={FIRST_RUN} className={link}>
              the first
            </a>
            ,{" "}
            <a href={SECOND_RUN} className={link}>
              the second
            </a>
            .
          </p>
        )}
        <div className={`mt-12 grid gap-x-16 gap-y-6 md:grid-cols-2 ${text}`}>
          <p>
            It looks for reports that go against your tools: the action failed, was never started, or was reported before any tool had answered. It
            can’t see work that is wrong although the tool said ok, and it misses claims in unusual words.
          </p>
          <p>{replaySentence()}</p>
        </div>
      </Section>

      <div className="h-20 sm:h-28" />
      <Section id="use" title="Start by watching">
        <WayIn />
        <p className={`mt-12 max-w-[66ch] ${text}`}>To turn it off, remove the line. Answers then pass through unchanged.</p>
        <p className="mt-4">
          <ExtLink href={blob("docs/adr/0008-claim-check.md")}>The rules, the limits and every label</ExtLink>
        </p>
      </Section>
    </Frame>
  );
}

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
