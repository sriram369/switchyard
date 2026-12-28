"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { h3, link, note, text } from "@/components/type";
import type { BarGroup, BenchTab, LegendItem, SeriesKey } from "@/lib/bench-view";

export const seriesColor: Record<SeriesKey, string> = {
  base: "var(--series-base)",
  subject: "var(--accent)",
  third: "var(--series-third)",
};

export function Legend({ items }: { items: LegendItem[] }) {
  if (items.length < 2) return null;
  return (
    <ul className="flex flex-wrap gap-x-6 gap-y-2 text-[15px] text-ink-2" aria-label="Legend">
      {items.map((l) => (
        <li key={l.label} className="flex items-center gap-2">
          <span className="inline-block size-2.5" style={{ background: seriesColor[l.series] }} aria-hidden />
          {l.label}
        </li>
      ))}
    </ul>
  );
}

/** Horizontal bars, one scale per group, exact value at each bar's tip. Every value is a link. */
export function BarChart({ group }: { group: BarGroup }) {
  const max = Math.max(...group.bars.map((b) => b.value), 0) || 1;
  return (
    <figure className="m-0">
      <figcaption className="text-[17px] font-medium leading-6 tracking-[-0.01em] text-ink">{group.title}</figcaption>
      {group.note && <p className={`mt-1 ${note}`}>{group.note}</p>}
      <ul className="mt-5 space-y-4">
        {group.bars.map((b) => (
          <li
            key={b.label}
            className="group grid gap-1.5"
          >
            <span className="text-[14px] leading-5 text-ink-2 transition-colors duration-150 group-hover:text-ink">
              {b.label}
            </span>
            <span className="flex min-w-0 items-center gap-3">
              <span
                className="h-[11px] shrink-0 transition-opacity duration-150 group-hover:opacity-80"
                style={{
                  width: `calc((100% - 92px) * ${Math.max(b.value / max, 0.004)})`,
                  background: seriesColor[b.series],
                }}
                aria-hidden
              />
              <Link
                href={b.href}
                className="tabular shrink-0 text-[15px] leading-5 text-ink underline decoration-line-strong underline-offset-[3px] hover:decoration-ink"
                aria-label={`${b.label}: ${b.display}. Open the run details`}
              >
                {b.display}
              </Link>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

export function Benchmarks({ tabs }: { tabs: BenchTab[] }) {
  const [active, setActive] = useState<BenchTab["id"]>(tabs.find((t) => t.ready)?.id ?? tabs[0].id);
  const tab = tabs.find((t) => t.id === active) ?? tabs[0];
  return (
    <div>
      <div className="max-w-[420px]">
        <SegmentedControl<BenchTab["id"]>
          kind="tabs"
          aria-label="Benchmark"
          value={active}
          onChange={setActive}
          fullWidth
          options={tabs.map((t) => ({ value: t.id, label: t.label, controls: `bench-${t.id}` }))}
        />
      </div>
      <div id={`bench-${tab.id}`} role="tabpanel" aria-label={tab.label} className="mt-10">
        <h3 className={h3}>{tab.headline}</h3>
        {tab.ready ? (
          <>
            <div className="mt-4">
              <Legend items={tab.legend} />
            </div>
            <div className={`mt-10 grid gap-x-12 gap-y-12 ${tab.groups.length === 2 ? "lg:grid-cols-2" : "lg:grid-cols-3"}`}>
              {tab.groups.map((g) => (
                <BarChart key={g.title} group={g} />
              ))}
            </div>
            {tab.footnote && <p className={`mt-10 max-w-[70ch] ${text}`}>{tab.footnote}</p>}
          </>
        ) : (
          <p className={`mt-4 max-w-[56ch] ${text}`}>{tab.pendingText}</p>
        )}
        <ul className="mt-12 grid gap-3">
          {tab.runs.map((r) => (
            <li key={r.href}>
              <Link href={r.href} className={`group text-[16px] leading-6 ${link}`}>
                {r.title}
                {r.ready ? (tab.id === "chaos" ? ": every second, phases and traces" : ": every row, settings and raw files") : ": not published yet"}
                <ArrowRight size={14} className="ml-1.5 inline transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
