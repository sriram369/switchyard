import type { ReactNode } from "react";

/*
 * Pieces of railway track, the one picture that runs through the site. A stop is a square on the
 * line. Orange is the way a request takes; grey is a way that is there but not taken.
 */

export const RAIL = 11;
const SLEEPERS = "var(--line) 0 5px, transparent 5px 19px";

/** A piece of track from left to right with a stop at its start. `end` closes the line. */
export function TrackPiece({ live = true, end = false, stop = true, className = "" }: { live?: boolean; end?: boolean; stop?: boolean; className?: string }) {
  return (
    <div className={`relative h-8 ${className}`} aria-hidden>
      <div className="absolute inset-0" style={{ background: `repeating-linear-gradient(90deg, ${SLEEPERS})` }} />
      <div className={`absolute inset-x-0 top-[10.5px] h-[11px] ${live ? "bg-accent" : "bg-line-strong"}`} />
      {stop && <span className={`absolute left-0 top-0 size-8 border-[6px] bg-page ${live ? "border-accent" : "border-line-strong"}`} />}
      {end && <span className="absolute right-0 top-[2px] size-7 bg-ink" />}
    </div>
  );
}

/**
 * Steps down a vertical track. With `wideText`, the track is only there on small screens: next to
 * it, on a large one, stands a drawing that shows the same way.
 */
export function Stops({ items, wideText = false }: { items: { title: string; body: ReactNode }[]; wideText?: boolean }) {
  return (
    <ol className={wideText ? "lg:grid lg:grid-cols-4 lg:gap-x-10" : ""}>
      {items.map((s, i) => {
        const last = i === items.length - 1;
        return (
          <li key={s.title} className={`relative pl-14 sm:pl-20 ${last ? "" : "pb-12 sm:pb-14"} ${wideText ? "lg:p-0" : ""}`}>
            <div className={wideText ? "lg:hidden" : ""} aria-hidden>
              {!last && (
                <>
                  <div className="absolute inset-y-0 left-0 w-8" style={{ background: `repeating-linear-gradient(180deg, ${SLEEPERS})` }} />
                  <div className="absolute inset-y-0 left-[10.5px] w-[11px] bg-accent" />
                </>
              )}
              <span className="absolute left-0 top-0 size-8 border-[6px] border-accent bg-page" />
            </div>
            <h3 className="text-balance text-[24px] font-medium leading-8 tracking-[-0.03em] text-ink">{s.title}</h3>
            {s.body}
          </li>
        );
      })}
    </ol>
  );
}
