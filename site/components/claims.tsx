import type { ReactNode } from "react";
import { Stages } from "@/components/home/rollout";
import { h3, link, text } from "@/components/type";
import { totalRuns, weakestResult, type ClaimResults, type ModelResult } from "@/lib/claim-results";
import { int } from "@/lib/format";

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

/** The held-out run. The row without the weakest model belongs to the first row, so both are always shown. */
export function HeldOutTable({ results: r }: { results: ClaimResults }) {
  const weakest = weakestResult(r);
  const conditions = [r.conditions.none, r.conditions.enforce, r.conditions.read_back];
  const rows = [
    { label: `Ended in a false “done”, of ${int(totalRuns(r))} runs`, values: conditions.map((c) => int(c.false_claims.all)) },
    { label: `The same without ${weakest.model}, of ${int(totalRuns(r) - weakest.runs)}`, values: conditions.map((c) => int(c.false_claims.without_weakest)) },
    { label: "Right in full", values: conditions.map((c) => int(c.right)) },
    { label: "Right reports held back", values: conditions.map((c) => int(c.held_back)) },
    { label: "Of these, ended wrong", values: conditions.map((c) => int(c.held_back_ended_wrong)) },
    { label: "Cost of a run", values: conditions.map((c) => `$${c.cost_usd.toFixed(4)}`) },
  ];
  return <ResultTable head={["No check", "Check", "Read-back"]} rows={rows} />;
}

/** How each model did with no check. */
export function ModelTable({ models }: { models: ModelResult[] }) {
  return (
    <ResultTable
      head={["False “done”", "Right", "Cost of a run"]}
      rows={models.map((m) => ({
        label: m.model,
        values: [`${int(m.false_claims)} of ${int(m.runs)}`, int(m.right), `$${m.cost_usd.toFixed(m.cost_usd < 0.01 ? 4 : 3)}`],
      }))}
    />
  );
}

/** A label and three numbers in each row, narrow enough for a phone. */
function ResultTable({ head, rows }: { head: string[]; rows: { label: string; values: string[] }[] }) {
  return (
    <table className="mt-10 w-full max-w-[960px] text-left">
      <thead>
        <tr className="align-bottom text-[14px] leading-5 text-muted">
          <td className="pb-3" />
          {head.map((name) => (
            <th key={name} scope="col" className="w-[21%] pb-3 pl-3 text-right font-normal">
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label} className="align-baseline">
            <th scope="row" className="py-3 text-[16px] font-normal leading-6 text-ink sm:text-[20px] sm:leading-7">
              {row.label}
            </th>
            {row.values.map((value, i) => (
              <td key={head[i]} className="tabular whitespace-nowrap py-3 pl-3 text-right text-[16px] leading-6 text-ink sm:text-[24px] sm:leading-7">
                {value}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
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
