"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { Play, Snowflake } from "@phosphor-icons/react/dist/ssr";
import { date, int, ms } from "@/lib/format";
import type { SwitchTest } from "@/lib/home-view";

/*
 * The logo as a working switch: a straight track to the main model, and a branch to the backup.
 * The visitor freezes the main model and sees recorded requests take the branch. Times come from the
 * recording. The wait runs at real speed; the trips, which took about 50 ms, are slowed down.
 * Under reduced motion nothing moves, and the results are simply there.
 */

/** The branch rises 2 for every 1 to the right, like the one in the logo. */
type Shape = { w: number; h: number; start: number; end: number; main: number; branch: number; at: number; rail: number; box: number };
const WIDE: Shape = { w: 1200, h: 268, start: 14, end: 1186, main: 190, branch: 30, at: 470, rail: 11, box: 28 };
const NARROW: Shape = { w: 358, h: 232, start: 11, end: 347, main: 164, branch: 24, at: 126, rail: 8, box: 22 };

const straight = (s: Shape, from: number) => `M${from} ${s.main}H${s.end}`;
const branch = (s: Shape, from: number) => `M${from} ${s.main}H${s.at}l${(s.main - s.branch) / 2} ${s.branch - s.main}H${s.end}`;

type Trip = "main" | "backup" | "rest";
type Result = { time: string; text: string };

export function Switch({ test }: { test: SwitchTest }) {
  const second = test.secondsBetween === 1 ? "One second" : `${test.secondsBetween} seconds`;
  const results = {
    healthy: { time: ms(test.healthy.totalMs), text: "Answered by the main model." },
    first: {
      time: ms(test.first.totalMs),
      text: `No reply for ${ms(Math.round(test.first.waitedMs / 100) * 100)}, so the switch moved and the backup answered.`,
    },
    later: { time: ms(test.later.totalMs), text: `${second} later, the next question skips the frozen model. No more waiting.` },
    recovered: { time: ms(test.recovered.totalMs), text: "The main model is back. Switchyard noticed by itself." },
  };

  const [frozen, setFrozen] = useState(false);
  const [route, setRoute] = useState<"main" | "backup">("main");
  const [shown, setShown] = useState<Result[]>([results.healthy]);
  const scene = useRef<HTMLDivElement>(null);
  const clock = useRef<HTMLSpanElement>(null);
  const turn = useRef(0);

  /** Sends the dash along a track. `stopsAt` keeps it in front of a model that doesn't answer. */
  const send = useCallback((trip: Trip, duration: number, stops = false) => {
    const trains = scene.current?.querySelectorAll<SVGPathElement>(`[data-trip="${trip}"]`) ?? [];
    return Array.from(trains).map((train) => {
      const length = train.getTotalLength();
      const car = Number(train.dataset.car);
      const end = stops ? -(length - car * 1.7) : -length;
      return train.animate(
        [
          { strokeDashoffset: car, opacity: 1 },
          { strokeDashoffset: end, opacity: 1 },
        ],
        { duration, easing: stops ? "cubic-bezier(0.3, 0, 0.2, 1)" : "cubic-bezier(0.45, 0, 0.55, 1)", fill: stops ? "forwards" : "none" },
      );
    });
  }, []);

  const clear = useCallback(() => {
    turn.current += 1;
    scene.current?.getAnimations({ subtree: true }).forEach((a) => {
      if (!(a instanceof CSSTransition)) a.cancel();
    });
    return turn.current;
  }, []);

  // One ride when the page opens, so that it is clear what the line is.
  useEffect(() => {
    if (still()) return;
    const wait = window.setTimeout(() => send("main", 1100), 500);
    return () => {
      window.clearTimeout(wait);
      clear();
    };
  }, [send, clear]);

  const freeze = async () => {
    const me = clear();
    const stopped = () => turn.current !== me;
    setFrozen(true);
    if (still()) {
      setRoute("backup");
      setShown([results.first, results.later]);
      return;
    }
    setShown([]);
    send("main", 600, true);
    const began = performance.now();
    const tick = () => {
      const passed = performance.now() - began;
      if (stopped() || passed >= test.first.waitedMs) return;
      if (clock.current) clock.current.textContent = `${(passed / 1000).toFixed(2)} s`;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    await pause(test.first.waitedMs);
    if (stopped()) return;
    clear();
    turn.current = me;
    setRoute("backup");
    await pause(260);
    if (stopped()) return;
    send("rest", 800);
    await pause(800);
    if (stopped()) return;
    setShown([results.first]);
    await pause(1500);
    if (stopped()) return;
    setShown([results.first, results.later]);
    send("backup", 1100);
  };

  const unfreeze = () => {
    clear();
    setFrozen(false);
    setRoute("main");
    setShown([results.recovered]);
    if (!still()) send("main", 1100);
  };

  return (
    <div>
      <div ref={scene} className="relative" aria-hidden>
        <Track shape={WIDE} route={route} frozen={frozen} className="hidden md:block" />
        <Track shape={NARROW} route={route} frozen={frozen} className="md:hidden" />
      </div>

      <div className="mt-5 grid gap-x-10 gap-y-6 md:grid-cols-[auto_1fr_1fr] md:items-start lg:mt-6">
        <button
          type="button"
          onClick={frozen ? unfreeze : freeze}
          className="flex h-14 w-full items-center justify-center gap-2.5 whitespace-nowrap bg-accent-fill px-6 text-[17px] font-medium tracking-[-0.01em] text-(--accent-on) transition-[background-color,scale] duration-150 hover:bg-(--accent-fill-hover) active:scale-[0.98] md:w-[252px]"
        >
          {frozen ? <Play size={19} weight="fill" aria-hidden /> : <Snowflake size={20} weight="bold" aria-hidden />}
          {frozen ? "Unfreeze it" : "Freeze the main model"}
        </button>
        {/* Room for two results, so that nothing below moves when the second one arrives. On a phone the room opens on the click. */}
        <div
          className={`grid content-start gap-6 md:col-span-2 md:min-h-[118px] md:grid-cols-2 md:gap-10 ${frozen ? "min-h-[212px]" : "min-h-[104px]"}`}
        >
          {shown.length === 0 && (
            <div>
              <span ref={clock} className={big}>
                0.00 s
              </span>
              <p className={small}>{route === "main" ? "Waiting for the main model." : "No reply. Asking the backup."}</p>
            </div>
          )}
          {shown.map((r) => (
            <div key={r.text}>
              <span className={big}>{r.time}</span>
              <p className={small}>{r.text}</p>
            </div>
          ))}
        </div>
      </div>
      <p className="sr-only" aria-live="polite">
        {frozen ? "The main model is frozen. " : ""}
        {shown.map((r) => `${r.time}. ${r.text}`).join(" ")}
      </p>

      <p className="mt-5 max-w-[92ch] text-[14px] leading-[22px] text-muted">
        A recording, not live: a test from {date(test.date)} with simulated models. The times are real, only the trips are
        slowed down. All {int(test.answered)} questions asked during the freeze were answered, and {int(test.waited)} of them had to wait
        that second first.{" "}
        <Link href={test.href} className="text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
          See the test
        </Link>
      </p>
    </div>
  );
}

const big = "tabular block text-[44px] font-medium leading-none tracking-[-0.045em] text-ink lg:text-[56px]";
const small = "mt-2.5 max-w-[36ch] text-[16px] leading-6 text-ink-2";

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const pause = (duration: number) => new Promise<void>((done) => window.setTimeout(done, duration));

function Track({ shape: s, route, frozen, className }: { shape: Shape; route: "main" | "backup"; frozen: boolean; className: string }) {
  const corner = s.at + (s.main - s.branch) / 2;
  const tail = `M${s.at} ${s.main}H${s.end}`;
  const rise = `M${s.at} ${s.main}L${corner} ${s.branch}H${s.end}`;
  const car = s.box * 1.7;
  // pathLength 1, so that a rail is drawn or taken away with one number.
  const rail = "stroke-accent [stroke-dasharray:1_1] motion-safe:transition-[stroke-dashoffset] motion-safe:duration-[420ms]";
  const at = (x: number, y: number) => ({ left: `${(x / s.w) * 100}%`, top: `${(y / s.h) * 100}%` });
  const below = s.box / 2 + 14;

  return (
    <div className={`relative ${className}`}>
      <svg viewBox={`0 0 ${s.w} ${s.h}`} className="block h-auto w-full overflow-visible" fill="none">
        <g className="stroke-line" strokeWidth={s.rail * 2.9} strokeDasharray={`${s.rail * 0.45} ${s.rail * 1.25}`}>
          <path d={straight(s, s.start)} />
          <path d={rise} />
        </g>
        <g className="stroke-line-strong" strokeWidth={s.rail}>
          <path d={tail} />
          <path d={rise} />
        </g>
        <g strokeWidth={s.rail}>
          <path d={`M${s.start} ${s.main}H${s.at}`} className="stroke-accent" />
          <path d={tail} pathLength={1} className={rail} style={{ strokeDashoffset: route === "main" ? 0 : 1 }} />
          <path d={rise} pathLength={1} className={rail} style={{ strokeDashoffset: route === "backup" ? 0 : 1 }} />
        </g>
        <g className="stroke-ink" strokeWidth={s.rail}>
          {([["main", straight(s, s.start)], ["backup", branch(s, s.start)], ["rest", rise]] as const).map(([trip, d]) => (
            <path key={trip} d={d} data-trip={trip} data-car={car} strokeDasharray={`${car} 9999`} opacity={0} />
          ))}
        </g>
        <Station x={s.start} y={s.main} size={s.box} className="fill-ink" />
        <Station x={s.at} y={s.main} size={s.box * 1.2} className="fill-page stroke-accent" stroke={s.rail * 0.55} />
        <Station
          x={s.end}
          y={s.main}
          size={s.box}
          className={`motion-safe:transition-[fill] motion-safe:duration-200 ${frozen ? "fill-bad" : "fill-ink"}`}
        />
        <Station x={s.end} y={s.branch} size={s.box} className="fill-ink" />
      </svg>
      <Label style={at(s.start - s.box / 2, s.main + below)}>Your app</Label>
      <Label style={at(s.at, s.main + below)} className="-translate-x-1/2">
        Switchyard
      </Label>
      <Label style={at(s.end + s.box / 2, s.main + below)} className={`-translate-x-full text-right ${frozen ? "text-bad" : ""}`}>
        {frozen ? "Main model, frozen" : "Main model"}
      </Label>
      <Label style={at(s.end + s.box / 2, s.branch + below)} className="-translate-x-full text-right">
        Backup model
      </Label>
    </div>
  );
}

function Station({ x, y, size, className, stroke }: { x: number; y: number; size: number; className: string; stroke?: number }) {
  return <rect x={x - size / 2} y={y - size / 2} width={size} height={size} strokeWidth={stroke} className={className} />;
}

function Label({ children, style, className = "" }: { children: string; style: React.CSSProperties; className?: string }) {
  return (
    <span style={style} className={`absolute whitespace-nowrap text-[15px] font-medium leading-5 tracking-[-0.01em] md:text-[17px] ${className}`}>
      {children}
    </span>
  );
}
