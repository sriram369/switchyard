"use client";

import { useState } from "react";
import { ArrowClockwise, ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { ReplyText } from "@/components/reply-text";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { date, ms, usd } from "@/lib/format";
import type { Replay, ReplayRun, ReplayStep } from "@/lib/replay-view";

/*
 * Recorded requests drawn as waterfalls: one bar per model asked, on a time axis shared by the
 * runs being compared. The bars grow in order when a replay starts; under reduced motion they are
 * simply there. Nothing here calls a server.
 */

const PLAY_MS = 1400;

const bar: Record<ReplayStep["tone"], string> = {
  ok: "bg-good",
  failed: "bg-bad",
  skipped: "bg-line-strong",
  saved: "bg-accent",
};
const noteTone: Record<ReplayStep["tone"], string> = {
  ok: "text-good",
  failed: "text-bad",
  skipped: "text-muted",
  saved: "text-accent-ink",
};

function Step({ step, scale }: { step: ReplayStep; scale: number }) {
  const left = (step.startMs / scale) * 100;
  const width = Math.max((step.ms / scale) * 100, 0.6);
  return (
    <li className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 py-2 sm:grid-cols-[148px_1fr_72px]">
      <span className="min-w-0 text-[13.5px] leading-5">
        <span className="text-ink">{step.name}</span>
        <span className={`ml-2 sm:ml-0 sm:block sm:text-[12.5px] ${noteTone[step.tone]}`}>{step.note}</span>
      </span>
      <span className="tabular text-right font-mono text-[12.5px] text-ink sm:order-last">{step.tone === "skipped" ? "no wait" : ms(step.ms)}</span>
      <span className="relative col-span-2 block h-3.5 bg-tray sm:col-span-1" aria-hidden>
        <span
          className={`sy-replay-bar absolute inset-y-0 ${bar[step.tone]}`}
          style={{
            left: `${Math.min(left, 99.4)}%`,
            width: `${width}%`,
            animationDelay: `${(step.startMs / scale) * PLAY_MS}ms`,
            animationDuration: `${Math.max((step.ms / scale) * PLAY_MS, 120)}ms`,
          }}
        />
      </span>
    </li>
  );
}

function Run({ run, scale, simulated }: { run: ReplayRun; scale: number; simulated: boolean }) {
  return (
    <section className="px-4 py-4 sm:px-6 sm:py-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h4 className="text-[14px] font-medium text-ink">{run.title}</h4>
        <p className="tabular text-[13px] text-muted">
          Answered in <span className="text-ink">{ms(run.totalMs)}</span>, {simulated ? "simulated cost" : "cost"}{" "}
          <span className="text-ink">{usd(run.costUsd)}</span>
        </p>
      </div>
      <ol className="mt-2">
        {run.steps.map((s) => (
          <Step key={`${s.id}-${s.startMs}`} step={s} scale={scale} />
        ))}
      </ol>
      {run.reply && (
        <div className="mt-3 border border-line bg-tray px-4 py-3 text-[14px] leading-6 text-ink-2">
          <ReplyText text={run.reply} />
        </div>
      )}
    </section>
  );
}

export function Replays({ items }: { items: Replay[] }) {
  const [active, setActive] = useState(items[0]?.id ?? "");
  const [take, setTake] = useState(0);
  const replay = items.find((r) => r.id === active) ?? items[0];
  if (!replay) return null;
  const scale = Math.max(...replay.runs.map((r) => r.totalMs));

  return (
    <div className="border border-line bg-surface">
      <div className="overflow-x-auto border-b border-line p-3 sm:p-4">
        <SegmentedControl
          kind="tabs"
          aria-label="Recorded requests"
          value={replay.id}
          onChange={setActive}
          fullWidth
          options={items.map((r) => ({ value: r.id, label: r.label, controls: `replay-${r.id}` }))}
        />
      </div>
      <div id={`replay-${replay.id}`} role="tabpanel" aria-label={replay.label}>
        <div className="flex flex-col gap-4 border-b border-line px-4 py-4 sm:flex-row sm:items-start sm:justify-between sm:px-6 sm:py-5">
          <div className="max-w-[58ch]">
            {replay.question && <p className="mb-2 text-[15px] leading-6 text-ink">&quot;{replay.question}&quot;</p>}
            <p className="text-[14px] leading-6 text-ink-2">{replay.summary}</p>
          </div>
          <button
            type="button"
            onClick={() => setTake((t) => t + 1)}
            className="flex h-9 shrink-0 items-center gap-1.5 self-start border border-line-strong px-3 text-[13px] text-ink transition-colors duration-150 hover:bg-tray active:scale-[0.97]"
          >
            <ArrowClockwise size={14} aria-hidden />
            Play again
          </button>
        </div>
        {/* A new key restarts the bars */}
        <div key={`${replay.id}-${take}`} className="divide-y divide-line">
          {replay.runs.map((r) => (
            <Run key={r.title} run={r} scale={scale} simulated={replay.models === "simulated"} />
          ))}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1.5 border-t border-line bg-tray px-4 py-3 text-[12.5px] leading-5 text-muted sm:px-6">
          <p>
            Recorded {date(replay.recorded)} with {replay.models === "real" ? "a real AI model" : "simulated AI models"}, at commit{" "}
            <span className="font-mono">{replay.commit}</span>. Not live.
            {replay.models === "simulated" && " No money was spent."}
          </p>
          <a href={replay.source.href} className="inline-flex items-center gap-1 text-ink-2 hover:text-ink hover:underline">
            {replay.source.label}
            <ArrowRight size={12} aria-hidden />
          </a>
        </div>
      </div>
    </div>
  );
}
