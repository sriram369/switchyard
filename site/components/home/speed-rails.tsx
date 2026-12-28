import { int } from "@/lib/format";

/** Two rails whose lengths are the measured speeds, on the same scale. */
export function SpeedRails({ before, after }: { before: number; after: number }) {
  const rows = [
    { label: "questions a second, before", value: before, rail: "bg-faint", number: "text-muted" },
    { label: "after", value: after, rail: "bg-accent", number: "text-ink" },
  ];
  const most = Math.max(before, after);
  return (
    <dl className="mt-10 grid gap-8">
      {rows.map((r) => (
        <div key={r.label}>
          <div className="flex flex-row-reverse flex-wrap items-baseline justify-end gap-x-4">
            <dt className="text-[17px] leading-6 text-ink-2">{r.label}</dt>
            <dd className={`tabular text-[64px] font-medium leading-none tracking-[-0.055em] sm:text-[104px] ${r.number}`}>{int(Math.round(r.value))}</dd>
          </div>
          <div className={`mt-3 h-[11px] ${r.rail}`} style={{ width: `${(r.value / most) * 100}%` }} aria-hidden />
        </div>
      ))}
    </dl>
  );
}
