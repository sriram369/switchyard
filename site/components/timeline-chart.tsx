"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { SeriesKey } from "@/lib/bench-view";
import { Legend, seriesColor } from "@/components/benchmarks";
import { h3 } from "@/components/type";
import { int, ms } from "@/lib/format";

export type LineSeries = { label: string; series: SeriesKey; points: { t: number; v: number | null }[] };
export type Window = { from: number; to: number; label: string };

const H = 320;
const PAD = { top: 22, right: 16, bottom: 28, left: 58 };

/** A 1-2-5 step that gives about four intervals, so ticks land on round values */
function niceStep(max: number) {
  if (max <= 0) return 1;
  const rough = max / 4;
  const p = 10 ** Math.floor(Math.log10(rough));
  const n = rough / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

/**
 * Lines over time (seconds) on one y-axis, with a shaded window.
 * Hover or focus it and use the arrow keys: a crosshair and tooltip show every series at that second.
 */
export function LineChart({
  series,
  window: shaded,
  format: unit,
  yLabel,
  title,
}: {
  series: LineSeries[];
  window?: Window;
  /** How values print: "ms" for latency, "count" for whole numbers */
  format: "ms" | "count";
  yLabel: string;
  title: string;
}) {
  const format = (v: number) => (unit === "ms" ? ms(v) : int(Math.round(v)));
  // Axis ticks are round numbers, so they print without padding zeros: 500 ms, 1 s, 1.5 s
  const tick = (v: number) =>
    unit !== "ms" ? int(v) : v >= 1000 ? `${parseFloat((v / 1000).toFixed(2))} s` : `${Math.round(v)} ms`;
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(720);
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(280, e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const ts = useMemo(() => [...new Set(series.flatMap((s) => s.points.map((p) => p.t)))].sort((a, b) => a - b), [series]);
  const tMax = ts.length ? ts[ts.length - 1] : 1;
  const dataMax = Math.max(...series.flatMap((s) => s.points.map((p) => p.v ?? 0)), 0);
  const step = niceStep(dataMax);
  const yMax = Math.max(step, Math.ceil(dataMax / step) * step);
  const iw = width - PAD.left - PAD.right;
  const ih = H - PAD.top - PAD.bottom;
  const x = (t: number) => PAD.left + (t / tMax) * iw;
  const y = (v: number) => PAD.top + ih - (v / yMax) * ih;
  const yTicks = Array.from({ length: Math.round(yMax / step) + 1 }, (_, i) => i * step);
  const xStep = tMax > 30 ? 10 : 5;
  const xTicks = Array.from({ length: Math.floor(tMax / xStep) + 1 }, (_, i) => i * xStep);

  const path = (s: LineSeries) => {
    let d = "";
    let pen = false;
    for (const p of s.points) {
      if (p.v == null) {
        pen = false;
        continue;
      }
      d += `${pen ? "L" : "M"}${x(p.t).toFixed(1)} ${y(p.v).toFixed(1)}`;
      pen = true;
    }
    return d;
  };

  const pick = (clientX: number) => {
    const rect = wrap.current!.getBoundingClientRect();
    const t = ((clientX - rect.left - PAD.left) / iw) * tMax;
    let best = ts[0];
    for (const c of ts) if (Math.abs(c - t) < Math.abs(best - t)) best = c;
    setHover(best ?? null);
  };

  const at = hover == null ? null : series.map((s) => ({ s, v: s.points.find((p) => p.t === hover)?.v ?? null }));
  const tipLeft = hover == null ? 0 : Math.min(Math.max(x(hover) + 12, 8), width - 188);

  return (
    <figure className="m-0">
      <figcaption className={h3}>{title}</figcaption>
      <p className="mt-1 text-[14px] leading-[22px] text-muted">{yLabel}</p>
      <div className="mt-2">
        <Legend items={series.map((s) => ({ series: s.series, label: s.label }))} />
      </div>
      <div
        ref={wrap}
        className="relative mt-3 select-none outline-none focus-visible:outline-2 focus-visible:outline-accent"
        tabIndex={0}
        role="img"
        aria-label={`${title}. Use the left and right arrow keys to read values per second.`}
        onPointerMove={(e) => e.pointerType !== "touch" && pick(e.clientX)}
        onPointerDown={(e) => pick(e.clientX)}
        onPointerLeave={(e) => e.pointerType !== "touch" && setHover(null)}
        onBlur={() => setHover(null)}
        onKeyDown={(e) => {
          if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
          e.preventDefault();
          const i = hover == null ? 0 : ts.indexOf(hover) + (e.key === "ArrowRight" ? 1 : -1);
          setHover(ts[Math.min(Math.max(i, 0), ts.length - 1)]);
        }}
      >
        <svg width={width} height={H} className="block" aria-hidden>
          {shaded && (
            <g>
              <rect x={x(shaded.from)} y={PAD.top} width={x(shaded.to) - x(shaded.from)} height={ih} className="fill-accent-wash" />
              <text x={x(shaded.from) + 6} y={PAD.top - 7} className="fill-accent-ink font-mono text-[12px]">
                {shaded.label}
              </text>
            </g>
          )}
          {yTicks.map((v) => (
            <g key={v}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} className="stroke-line" strokeWidth={1} />
              <text x={PAD.left - 8} y={y(v) + 3.5} textAnchor="end" className="tabular fill-muted font-mono text-[12px]">
                {tick(v)}
              </text>
            </g>
          ))}
          {xTicks.map((t) => (
            <text key={t} x={x(t)} y={H - 8} textAnchor="middle" className="tabular fill-muted font-mono text-[12px]">
              {t}s
            </text>
          ))}
          {series.map((s) => (
            <path
              key={s.label}
              d={path(s)}
              fill="none"
              stroke={seriesColor[s.series]}
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          ))}
          {hover != null && (
            <g>
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + ih} className="stroke-ink-2" strokeWidth={1} />
              {at?.map(({ s, v }) =>
                v == null ? null : (
                  <circle key={s.label} cx={x(hover)} cy={y(v)} r={4} fill={seriesColor[s.series]} stroke="var(--surface)" strokeWidth={2} />
                ),
              )}
            </g>
          )}
        </svg>
        {hover != null && at && (
          <div
            className="pointer-events-none absolute top-6 w-[176px] border border-line bg-surface px-3 py-2 shadow-card"
            style={{ left: tipLeft }}
            role="status"
          >
            <p className="font-mono text-[11px] text-muted">t = {hover}s</p>
            <ul className="mt-1 space-y-0.5">
              {at.map(({ s, v }) => (
                <li key={s.label} className="flex items-center justify-between gap-2 text-[12px]">
                  <span className="flex min-w-0 items-center gap-1.5 text-ink-2">
                    <span className="inline-block size-2 shrink-0" style={{ background: seriesColor[s.series] }} />
                    <span className="truncate">{s.label}</span>
                  </span>
                  <span className="tabular font-mono text-ink">{v == null ? "none ok" : format(v)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </figure>
  );
}
