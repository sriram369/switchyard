"use client";

import { useState } from "react";
import { ArrowClockwise, ArrowRight } from "@phosphor-icons/react/dist/ssr";
import { ReplyText } from "@/components/reply-text";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { date, ms, usd } from "@/lib/format";
import { h3, link, text } from "@/components/type";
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
    <li className="grid grid-cols-[1fr_auto] items-center gap-x-6 gap-y-2 py-3 sm:grid-cols-[170px_1fr_84px]">
      <span className="min-w-0 text-[17px] leading-6">
        <span className="text-ink">{step.name}</span>
        <span className={`ml-2 text-[15px] sm:ml-0 sm:block ${noteTone[step.tone]}`}>{step.note}</span>
      </span>
      <span className="tabular text-right text-[17px] text-ink sm:order-last">{step.tone === "skipped" ? "no wait" : ms(step.ms)}</span>
      <span className="relative col-span-2 block h-[11px] bg-line sm:col-span-1" aria-hidden>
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
    <section>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className={h3}>{run.title}</h3>
        <p className="tabular text-[16px] text-ink-2">
          Answered in <span className="text-ink">{ms(run.totalMs)}</span>, {simulated ? "simulated cost" : "cost"}{" "}
          <span className="text-ink">{usd(run.costUsd)}</span>
        </p>
      </div>
      <ol className="mt-3">
        {run.steps.map((s) => (
          <Step key={`${s.id}-${s.startMs}`} step={s} scale={scale} />
        ))}
      </ol>
      {run.reply && (
        <div className="mt-6 max-w-[80ch] bg-tray px-5 py-4 text-[16px] leading-[26px] text-ink-2">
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
    <div>
      <div className="max-w-[420px]">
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
        <div className="mt-10 flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          <div className="max-w-[66ch]">
            {replay.question && <p className="mb-3 text-[24px] leading-8 tracking-[-0.02em] text-ink">“{replay.question}”</p>}
            <p className={text}>{replay.summary}</p>
          </div>
          <button
            type="button"
            onClick={() => setTake((t) => t + 1)}
            className="flex h-10 shrink-0 items-center gap-2 self-start border border-line-strong px-4 text-[15px] text-ink transition-colors duration-150 hover:bg-tray active:scale-[0.97]"
          >
            <ArrowClockwise size={14} aria-hidden />
            Play again
          </button>
        </div>
        {/* A new key restarts the bars */}
        <div key={`${replay.id}-${take}`} className="mt-10 grid gap-12">
          {replay.runs.map((r) => (
            <Run key={r.title} run={r} scale={scale} simulated={replay.models === "simulated"} />
          ))}
        </div>
        <div className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-[14px] leading-[22px] text-muted">
          <p>
            Recorded {date(replay.recorded)} with {replay.models === "real" ? "a real AI model" : "simulated AI models"}, at commit{" "}
            <span className="font-mono">{replay.commit}</span>. Not live.
            {replay.models === "simulated" && " No money was spent."}
          </p>
          <a href={replay.source.href} className={`inline-flex items-center gap-1 ${link}`}>
            {replay.source.label}
            <ArrowRight size={12} aria-hidden />
          </a>
        </div>
      </div>
    </div>
  );
}
