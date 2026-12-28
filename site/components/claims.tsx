import type { ReactNode } from "react";
import { Stages } from "@/components/home/rollout";
import { figure, h3, link, text } from "@/components/type";
import type { Comparison } from "@/lib/claims";
import { int, pct } from "@/lib/format";

/* The claim check: recorded cases, the measured result, and how to turn it on. */

export type Case = {
  title: string;
  tone: "good" | "bad";
  rows: { label: string; text: ReactNode }[];
  href: string;
};

export function Cases({ items }: { items: Case[] }) {
  return (
    <div className="grid gap-x-16 gap-y-14 lg:grid-cols-2">
      {items.map((c) => (
        <article key={c.title} className="min-w-0">
          <h2 className={`${h3} ${c.tone === "good" ? "text-good!" : "text-bad!"} text-[34px]! leading-10!`}>{c.title}</h2>
          <dl className="mt-5 grid gap-y-4">
            {c.rows.map((r) => (
              <div key={r.label} className="grid gap-x-5 sm:grid-cols-[96px_1fr]">
                <dt className="text-[15px] leading-[27px] text-muted">{r.label}</dt>
                <dd className={`min-w-0 text-ink! [overflow-wrap:anywhere] ${text}`}>{r.text}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-5 text-[16px]">
            <a href={c.href} className={link}>
              The recorded run
            </a>
          </p>
        </article>
      ))}
    </div>
  );
}

/** Three measured results, shown only when the result file is filled in. */
export function ComparisonResults({ values: v }: { values: Comparison }) {
  const results = [
    { value: `${int(v.false_done_without)} to ${int(v.false_done_with)}`, text: `false “done” reports, without and with the check, in ${int(v.runs)} runs each` },
    { value: int(v.correct_made_worse), text: "runs that were right without the check and wrong with it" },
    { value: pct(v.extra_cost_percent / 100, 0), text: "added to the AI bill by the extra questions" },
  ];
  return (
    <dl className="mt-10 grid gap-x-16 gap-y-10 md:grid-cols-3">
      {results.map((r) => (
        <div key={r.text} className="flex flex-col-reverse justify-end gap-3">
          <dt className={text}>{r.text}</dt>
          <dd className={`text-[56px] sm:text-[72px] ${figure}`}>{r.value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function WayIn() {
  return (
    <Stages
      stops={[
        {
          title: "Watch",
          text: "Your app adds this line to its requests. Your users get the same answers as before. Each answer only gets a label.",
          code: "x-switchyard-verify: observe",
        },
        {
          title: "Read what it found",
          text: "Look at your own traffic: the answers with this label, and some without it. You see how often it is right for you.",
          code: "x-switchyard-claim: conflict_found",
        },
        {
          title: "Act where it matters",
          text: "If it is right often enough, turn this on where a false “done” is expensive, such as refunds. The AI gets one chance to correct itself. If it can’t, the answer says “not confirmed”.",
          code: "x-switchyard-verify: enforce",
        },
      ]}
    />
  );
}
