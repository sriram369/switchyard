import { RAIL, TrackPiece } from "@/components/track";
import { h3, text } from "@/components/type";

/*
 * Three stops on one track. At each stop a siding leads back out: what to remove to undo the step.
 * The lines come from examples/rollout, where a test loads every step.
 */

export function Rollout({ lines }: { lines: { watch: string[]; backup: string[]; limit: string[] } }) {
  const stops = [
    {
      title: "Only watch",
      text: "List the one model that you use today. Nothing can switch yet. You see what each answer costs and what fails.",
      code: outdent(lines.watch),
      undo: "put the two old lines back in your app.",
    },
    {
      title: "Give one feature a backup",
      text: "Add a second model to that feature’s list. The rest of your app keeps its own list and doesn’t notice.",
      code: outdent(lines.backup),
      undo: "delete these lines and restart Switchyard.",
    },
    {
      title: "Set a spending limit",
      text: "Give the app a daily limit in dollars. When it is used up, new questions are refused until the next day.",
      code: outdent(lines.limit),
      undo: "delete these lines and restart Switchyard.",
    },
  ];
  return <Stages stops={stops} />;
}

/** Steps on a track from left to right, each with what to write and how to take it back. */
export function Stages({ stops }: { stops: { title: string; text: string; code: string; undo?: string }[] }) {
  const sidings = stops.some((s) => s.undo);
  return (
    <ol className="mt-10 grid gap-y-14 lg:grid-cols-3 lg:grid-rows-[auto_auto_auto_auto] lg:gap-y-0">
      {stops.map((s, i) => (
        <li key={s.title} className="grid min-w-0 content-start lg:row-span-4 lg:grid-rows-subgrid">
          <h3 className={`lg:pr-10 ${h3}`}>{s.title}</h3>
          <p className={`mt-2 lg:pr-10 ${text}`}>{s.text}</p>
          <div className="mt-5 min-w-0 lg:pr-10">
            <pre className="m-0 h-full overflow-x-auto bg-tray px-4 py-3 font-mono text-[13px] leading-[21px] text-ink">
              <code>{s.code}</code>
            </pre>
          </div>
          <div className={`relative mt-8 ${sidings ? "h-[124px]" : "h-8"}`}>
            {s.undo && (
              <svg width="104" height="124" className="absolute left-0 top-0" fill="none" aria-hidden>
                <path d="M16 16L56 96H104" className="stroke-line-strong" strokeWidth={RAIL} />
              </svg>
            )}
            <TrackPiece end={i === stops.length - 1} />
            {s.undo && (
              <p className="absolute left-[120px] right-4 top-[62px] text-[15px] leading-[22px] text-ink-2">
                <span className="font-medium text-ink">To undo:</span> {s.undo}
              </p>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

const outdent = (lines: string[]) => {
  const spaces = Math.min(...lines.map((l) => l.search(/\S/)));
  return lines.map((l) => l.slice(spaces)).join("\n");
};
