import type { ReactNode } from "react";
import { Breakable } from "@/components/breakable";
import { Badge } from "@/components/ui/badge";
import type { Comparison } from "@/lib/claims";
import { int, pct } from "@/lib/format";

/* The claim check on the homepage: recorded cases, the comparison, and how to turn it on. */

export type Case = {
  title: string;
  tone: "good" | "bad";
  rows: { label: string; text: ReactNode }[];
  href: string;
};

export function Cases({ items }: { items: Case[] }) {
  return (
    <div className="grid gap-px border border-line bg-line sm:grid-cols-2">
      {items.map((c) => (
        <article key={c.title} className="flex flex-col bg-surface">
          <h3 className="flex items-center gap-2.5 border-b border-line px-4 py-3 text-[14px] font-medium leading-6 text-ink sm:px-5">
            <span className={`size-2 ${c.tone === "good" ? "bg-good" : "bg-bad"}`} aria-hidden />
            {c.title}
          </h3>
          <dl className="grid grow content-start gap-y-3 px-4 py-4 text-[14px] leading-6 sm:px-5">
            {c.rows.map((r) => (
              <div key={r.label} className="grid grid-cols-[84px_1fr] gap-x-3">
                <dt className="text-[13px] text-muted">{r.label}</dt>
                <dd className="min-w-0 text-ink [overflow-wrap:anywhere]">{r.text}</dd>
              </div>
            ))}
          </dl>
          <a
            href={c.href}
            className="border-t border-line px-4 py-2.5 text-[12.5px] leading-5 text-muted underline decoration-line-strong underline-offset-4 hover:text-ink sm:px-5"
          >
            The recorded run
          </a>
        </article>
      ))}
    </div>
  );
}

/** Three measured results. A missing one is marked, and only a draft build gets this far. */
export function ComparisonCards({ values: v }: { values: Comparison }) {
  const known = (...parts: (number | null)[]) => parts.every((p) => p !== null);
  const cards = [
    {
      value: known(v.false_done_without, v.false_done_with) ? `${int(v.false_done_without)} to ${int(v.false_done_with)}` : null,
      text: `false “done” reports, without and with the check${v.runs === null ? "" : `, in ${int(v.runs)} runs each`}`,
    },
    {
      value: known(v.correct_made_worse) ? int(v.correct_made_worse) : null,
      text: "runs that were right without the check and wrong with it",
    },
    {
      value: v.extra_cost_percent === null ? null : pct(v.extra_cost_percent / 100, 0),
      text: "added to the AI bill by the extra questions",
    },
  ];
  return (
    <ul className="grid gap-px border border-line bg-line sm:grid-cols-3">
      {cards.map((c) => (
        <li key={c.text} className="bg-surface px-4 py-4 sm:px-5">
          {c.value === null ? (
            <Badge tone="warning">Not measured yet</Badge>
          ) : (
            <span className="tabular block text-[24px] leading-8 tracking-[-0.02em] text-accent-ink">{c.value}</span>
          )}
          <span className="mt-1.5 block text-balance text-[13.5px] leading-5 text-ink-2">{c.text}</span>
        </li>
      ))}
    </ul>
  );
}

const WAY_IN = [
  {
    title: "Watch",
    code: "x-switchyard-verify: observe",
    text: "Your app adds this line to its requests. Your users get the same answers as before. Each answer only gets a label.",
  },
  {
    title: "Read what it found",
    code: "x-switchyard-claim: conflict_found",
    text: "Look at your own traffic: the answers with this label, and some without it. You see how often it is right for you.",
  },
  {
    title: "Act where it matters",
    code: "x-switchyard-verify: enforce",
    text: "If it is right often enough, turn this on where a false “done” is expensive, such as refunds or emails. The AI gets one chance to correct itself. If it can’t, the answer says “not confirmed”.",
  },
];

export function WayIn() {
  return (
    <ol className="grid gap-px border border-line bg-line sm:grid-cols-3">
      {WAY_IN.map((s, i) => (
        <li key={s.title} className="flex flex-col bg-surface p-4 sm:p-5">
          <p className="text-[15px] font-medium leading-6 tracking-[-0.01em] text-ink">
            <span className="mr-2 font-mono text-[12px] font-normal text-accent-ink">{i + 1}</span>
            {s.title}
          </p>
          <p className="mt-1.5 grow text-[14px] leading-6 text-muted">{s.text}</p>
          <code className="mt-4 block bg-tray px-2.5 py-2 font-mono text-[11.5px] leading-4 text-ink [overflow-wrap:anywhere]">{s.code}</code>
        </li>
      ))}
    </ol>
  );
}

/** The lines of an app that change, as a diff. */
export function ChangedLines({ lines }: { lines: { before: string; after: string }[] }) {
  const row = (sign: "-" | "+", text: string) => (
    <span key={sign + text} className={`grid grid-cols-[2ch_1fr] px-4 ${sign === "+" ? "bg-accent-wash text-ink" : "text-muted"}`}>
      <span className={sign === "+" ? "text-accent-ink" : ""}>{sign}</span>
      <span className="[overflow-wrap:anywhere]"><Breakable text={text} /></span>
    </span>
  );
  return (
    <pre className="m-0 grid gap-y-2.5 whitespace-pre-wrap border border-line-strong bg-surface py-3.5 font-mono text-[12.5px] leading-6">
      {lines.map((l) => (
        <code key={l.before} className="block">
          {row("-", l.before)}
          {row("+", l.after)}
        </code>
      ))}
    </pre>
  );
}
