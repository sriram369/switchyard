import { RAIL } from "@/components/track";

/*
 * The way of one request, drawn as track. It shows one real behavior: the first model kept failing,
 * so its track is closed and the request goes to the next one. Only on large screens; on small ones
 * the steps below it carry their own track. Mirrors DESIGN.md section 3.
 */

const MAIN = 172;
const UP = 60;
const DOWN = 284;
const END = 1186;
const STOPS = [
  { x: 14, name: "Your app", sub: "", anchor: "start" as const },
  { x: 214, name: "Key check", sub: "is it your app?" },
  { x: 402, name: "Route", sub: "“fast”, “smart”" },
  { x: 596, name: "Saved answers", sub: "exact repeats" },
  { x: 800, name: "Ask a model", sub: "retry, then switch" },
];
const [app, , , saved, ask] = STOPS.map((s) => s.x);
const FORK = 900;
/** The branches rise 2 for every 1 to the right, like the one in the logo. */
const fork = (y: number) => `M${FORK} ${MAIN}l${Math.abs(MAIN - y) / 2} ${y - MAIN}H${END}`;
const REPEAT = `M${saved} ${MAIN}l${-(MAIN - UP) / 2} ${UP - MAIN}H${app + (MAIN - UP) / 2}L${app} ${MAIN}`;
const LEDGER = 660;
const RECORD = `M${ask} ${MAIN}l${-(MAIN - UP) / 2} ${UP - MAIN}H${LEDGER}`;

export function RequestPath({ models, failures, seconds }: { models: string[]; failures: number; seconds: number }) {
  const [first, second, third] = models;
  return (
    <svg viewBox="0 0 1200 336" className="hidden h-auto w-full overflow-visible lg:block" role="img" aria-labelledby="path-title path-desc" fill="none">
      <title id="path-title">The way of one request through Switchyard</title>
      <desc id="path-desc">
        {`A request goes from your app through the key check, the route and the saved answers to a model. An exact repeat turns back at the saved answers and costs nothing. Here ${first} has failed ${failures} times in a row, so it is skipped for ${seconds} seconds and ${second} answers. ${third} is the next backup. The cost goes into the record.`}
      </desc>
      <g className="stroke-line" strokeWidth={RAIL * 2.9} strokeDasharray="5 14">
        <path d={`M${app} ${MAIN}H${END}`} />
        <path d={fork(UP)} />
        <path d={fork(DOWN)} />
      </g>
      <g className="stroke-line-strong" strokeWidth={RAIL}>
        <path d={`M${FORK} ${MAIN}H${END}`} />
        <path d={fork(DOWN)} />
      </g>
      <g className="stroke-line-strong" strokeWidth={RAIL / 2}>
        <path d={REPEAT} />
        <path d={RECORD} />
      </g>
      <path d={`M${app} ${MAIN}H${FORK}`} className="stroke-accent" strokeWidth={RAIL} />
      <path d={fork(UP)} className="stroke-accent" strokeWidth={RAIL} />
      <Square x={app} y={MAIN} className="fill-ink" />
      {STOPS.slice(1).map((s) => (
        <Square key={s.name} x={s.x} y={MAIN} size={33} stroke={6} className="fill-page stroke-accent" />
      ))}
      <Square x={END} y={UP} className="fill-ink" />
      <Square x={END} y={MAIN} className="fill-bad" />
      <Square x={END} y={DOWN} className="fill-ink" />
      <Square x={LEDGER} y={UP} className="fill-ink" />

      {STOPS.map((s) => (
        <Name key={s.name} x={s.anchor ? 0 : s.x} y={MAIN + 40} anchor={s.anchor ?? "middle"} sub={s.sub}>
          {s.name}
        </Name>
      ))}
      <Name x={(saved + app) / 2} y={UP - 26} anchor="middle" light>
        A repeat goes straight back, for $0
      </Name>
      <Name x={LEDGER - 14} y={UP - 26} anchor="start" light>
        The cost goes into the record
      </Name>
      <Name x={1200} y={UP + 36} anchor="end" sub="answers">
        {second}
      </Name>
      <Name x={1200} y={MAIN + 36} anchor="end" sub={`failed ${failures} times, skipped for ${seconds} s`} bad>
        {first}
      </Name>
      <Name x={1200} y={DOWN + 36} anchor="end">
        {third}
      </Name>
    </svg>
  );
}

function Square({ x, y, size = 28, stroke, className }: { x: number; y: number; size?: number; stroke?: number; className: string }) {
  const s = size - (stroke ?? 0);
  return <rect x={x - s / 2} y={y - s / 2} width={s} height={s} strokeWidth={stroke} className={className} />;
}

function Name({ x, y, anchor, children, sub, light, bad }: { x: number; y: number; anchor: "start" | "middle" | "end"; children: string; sub?: string; light?: boolean; bad?: boolean }) {
  return (
    <text x={x} y={y} textAnchor={anchor} className={`text-[17px] tracking-[-0.01em] ${light ? "fill-ink-2" : bad ? "fill-bad font-medium" : "fill-ink font-medium"}`}>
      {children}
      {sub && (
        <tspan x={x} dy={20} className="fill-muted text-[14px] font-normal">
          {sub}
        </tspan>
      )}
    </text>
  );
}
