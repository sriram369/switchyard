"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { SegmentedControl } from "@/components/ui/segmented-control";
import type { BarGroup, BenchTab, LegendItem, SeriesKey } from "@/lib/bench-view";

export const seriesColor: Record<SeriesKey, string> = {
  base: "var(--series-base)",
  subject: "var(--accent)",
  third: "var(--series-third)",
};

export function Legend({ items }: { items: LegendItem[] }) {
  if (items.length < 2) return null;
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1.5 text-[12.5px] text-ink-2" aria-label="Legend">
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
      <figcaption className="text-[13.5px] font-medium text-ink">{group.title}</figcaption>
      {group.note && <p className="mt-0.5 text-[12.5px] leading-5 text-muted">{group.note}</p>}
      <ul className="mt-3 space-y-2">
        {group.bars.map((b) => (
          <li
            key={b.label}
            className="group grid grid-cols-1 gap-1 sm:grid-cols-[172px_1fr] sm:items-center sm:gap-4"
          >
            <span className="font-mono text-[12px] text-muted transition-colors duration-150 group-hover:text-ink">
              {b.label}
            </span>
            <span className="flex min-w-0 items-center gap-2">
              <span
                className="h-3.5 shrink-0 transition-opacity duration-150 group-hover:opacity-80"
                style={{
                  width: `calc((100% - 92px) * ${Math.max(b.value / max, 0.004)})`,
                  background: seriesColor[b.series],
                }}
                aria-hidden
              />
              <Link
                href={b.href}
                className="tabular shrink-0 font-mono text-[12.5px] text-ink underline decoration-line-strong underline-offset-[3px] hover:decoration-ink"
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
    <div className="border border-line bg-surface">
      <div className="overflow-x-auto border-b border-line p-3 sm:p-4">
        <SegmentedControl<BenchTab["id"]>
          kind="tabs"
          aria-label="Benchmark"
          value={active}
          onChange={setActive}
          fullWidth
          options={tabs.map((t) => ({ value: t.id, label: t.label, controls: `bench-${t.id}` }))}
        />
      </div>
      <div id={`bench-${tab.id}`} role="tabpanel" aria-label={tab.label} className="p-4 sm:p-6">
        <h3 className="text-[17px] font-medium tracking-[-0.02em] text-ink">{tab.headline}</h3>
        {tab.ready ? (
          <>
            <div className="mt-3">
              <Legend items={tab.legend} />
            </div>
            <div className="mt-6 flex flex-col gap-9">
              {tab.groups.map((g) => (
                <BarChart key={g.title} group={g} />
              ))}
            </div>
            {tab.footnote && <p className="mt-6 max-w-[64ch] text-[13.5px] leading-6 text-ink-2">{tab.footnote}</p>}
          </>
        ) : (
          <div className="mt-4 border border-dashed border-line-strong px-4 py-8 text-center">
            <p className="text-[14px] text-ink">Pending</p>
            <p className="mx-auto mt-1 max-w-[46ch] text-[13px] leading-5 text-muted">{tab.pendingText}</p>
          </div>
        )}
        <ul className="mt-8 divide-y divide-line border-t border-line">
          {tab.runs.map((r) => (
            <li key={r.href}>
              <Link
                href={r.href}
                className="group flex items-center justify-between gap-3 py-3 text-[13.5px] text-ink-2 transition-colors duration-150 hover:text-ink"
              >
                <span className="min-w-0 truncate">{r.title}</span>
                <span className="flex shrink-0 items-center gap-2 text-[12.5px] text-muted">
                  {r.ready ? (tab.id === "chaos" ? "Timeline, phases, traces" : "Every row, config, raw files") : "Pending"}
                  <ArrowRight size={14} className="transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
