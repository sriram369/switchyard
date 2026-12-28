/*
 * Three stops on one track. At each stop a siding leads back out: what to remove to undo the step.
 * The lines come from examples/rollout, where a test loads every step.
 */

export function Rollout({ lines }: { lines: { watch: string[]; backup: string[]; limit: string[] } }) {
  const stops = [
    {
      title: "Only watch",
      text: "List the one model that you use today. Nothing can switch yet. You see what each answer costs and what fails.",
      code: lines.watch,
      undo: "Put the two old lines back in your app.",
    },
    {
      title: "Give one feature a backup",
      text: "Add a second model to that feature’s list. The rest of your app keeps its own list and doesn’t notice.",
      code: lines.backup,
      undo: "Delete these lines and restart Switchyard.",
    },
    {
      title: "Set a spending limit",
      text: "Give the app a daily limit in dollars. When it is used up, new questions are refused until the next day.",
      code: lines.limit,
      undo: "Delete these lines and restart Switchyard.",
    },
  ];
  return (
    <ol className="mt-10 grid gap-y-14 lg:grid-cols-3 lg:grid-rows-[auto_auto_auto_auto] lg:gap-y-0">
      {stops.map((s, i) => (
        <li key={s.title} className="grid content-start lg:row-span-4 lg:grid-rows-subgrid">
          <h3 className="text-[24px] font-medium leading-8 tracking-[-0.03em] text-ink lg:pr-10">{s.title}</h3>
          <p className="mt-2 text-[17px] leading-[27px] text-ink-2 lg:pr-10">{s.text}</p>
          <div className="mt-5 lg:pr-10">
            <pre className="m-0 h-full overflow-x-auto bg-tray px-4 py-3 font-mono text-[13px] leading-[21px] text-ink">
              <code>{outdent(s.code)}</code>
            </pre>
          </div>
          <Stop last={i === stops.length - 1} undo={s.undo} />
        </li>
      ))}
    </ol>
  );
}

const outdent = (lines: string[]) => {
  const spaces = Math.min(...lines.map((l) => l.search(/\S/)));
  return lines.map((l) => l.slice(spaces)).join("\n");
};

const RAIL = 11;

/** A piece of the main track with a siding, at the angle of the logo. */
function Stop({ last, undo }: { last: boolean; undo: string }) {
  return (
    <div className="relative mt-8 h-[124px]">
      <div
        className="absolute inset-x-0 top-0 h-8"
        style={{ background: "repeating-linear-gradient(90deg, var(--line) 0 5px, transparent 5px 19px)" }}
        aria-hidden
      />
      <svg width="104" height="124" className="absolute left-0 top-0" fill="none" aria-hidden>
        <path d="M16 16L56 96H104" className="stroke-line-strong" strokeWidth={RAIL} />
      </svg>
      <div className="absolute inset-x-0 top-[10.5px] h-[11px] bg-accent" aria-hidden />
      <span className="absolute left-0 top-0 size-8 border-[6px] border-accent bg-page" aria-hidden />
      {last && <span className="absolute right-0 top-[2px] size-7 bg-ink" aria-hidden />}
      <p className="absolute left-[120px] right-4 top-[62px] text-[15px] leading-[22px] text-ink-2">
        <span className="font-medium text-ink">To undo:</span> {undo.charAt(0).toLowerCase() + undo.slice(1)}
      </p>
    </div>
  );
}
