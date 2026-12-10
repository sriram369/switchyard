/*
 * The request path as line art: client, auth, router, exact cache, executor (retry, failover,
 * per-target circuit breakers), upstream models, cost ledger. Mirrors DESIGN.md section 3.
 * The drawn scenario is one real behavior: the first target's breaker is open, so the call
 * skips it and the next target answers. Packets move along that live path.
 */

type Box = { x: number; y: number; w: number; h: number; label: string; sub?: string };

function Node({ b, strong }: { b: Box; strong?: boolean }) {
  return (
    <g>
      <rect
        x={b.x + 0.5}
        y={b.y + 0.5}
        width={b.w - 1}
        height={b.h - 1}
        className={strong ? "fill-surface stroke-ink" : "fill-surface stroke-line-strong"}
        strokeWidth={1}
      />
      <text
        x={b.x + b.w / 2}
        y={b.sub ? b.y + b.h / 2 - 3 : b.y + b.h / 2 + 4}
        textAnchor="middle"
        className="fill-ink font-sans text-[12px]"
      >
        {b.label}
      </text>
      {b.sub && (
        <text x={b.x + b.w / 2} y={b.y + b.h / 2 + 11} textAnchor="middle" className="fill-muted font-mono text-[9.5px]">
          {b.sub}
        </text>
      )}
    </g>
  );
}

function Model({ b, open }: { b: Box; open?: boolean }) {
  return (
    <g>
      <rect
        x={b.x + 0.5}
        y={b.y + 0.5}
        width={b.w - 1}
        height={b.h - 1}
        className="fill-surface stroke-line-strong"
        strokeDasharray={open ? "3 3" : undefined}
      />
      <text
        x={b.x + 10}
        y={b.y + b.h / 2 + 3.5}
        className={`font-mono text-[10px] ${open ? "fill-faint" : "fill-ink-2"}`}
      >
        {b.label}
      </text>
    </g>
  );
}

const wire = "fill-none stroke-line-strong";
const live = "fill-none stroke-accent sy-wire-live";

/** Breaker glyph on a wire: a closed dot, or an open switch (lifted blade) */
function Breaker({ x, y, open }: { x: number; y: number; open?: boolean }) {
  if (!open) return <circle cx={x} cy={y} r={3} className="fill-surface stroke-ink-2" strokeWidth={1.2} />;
  return (
    <g className="stroke-bad" strokeWidth={1.4} fill="none" strokeLinecap="round">
      <circle cx={x - 5} cy={y} r={2} className="fill-surface" />
      <line x1={x - 3.5} y1={y - 1} x2={x + 5} y2={y - 7} />
    </g>
  );
}

export function RequestPath({ models }: { models: string[] }) {
  const [m1 = "model-a", m2 = "model-b", m3 = "model-c"] = models;

  // ---- Wide layout (sm and up) ----
  const H = { client: { x: 0, y: 78, w: 64, h: 40, label: "client", sub: "any SDK" } } as Record<string, Box>;
  H.auth = { x: 84, y: 78, w: 78, h: 40, label: "auth", sub: "key to client" };
  H.router = { x: 182, y: 78, w: 84, h: 40, label: "router", sub: "named or auto" };
  H.cache = { x: 286, y: 78, w: 76, h: 40, label: "cache", sub: "exact match" };
  H.exec = { x: 382, y: 78, w: 100, h: 40, label: "executor", sub: "retry, failover" };
  H.ledger = { x: 382, y: 170, w: 100, h: 40, label: "cost ledger", sub: "client + feature" };
  const mx = 556;
  const ms: Box[] = [
    { x: mx, y: 32, w: 204, h: 30, label: m1 },
    { x: mx, y: 83, w: 204, h: 30, label: m2 },
    { x: mx, y: 134, w: 204, h: 30, label: m3 },
  ];
  const cy = 98;
  const fan = (yc: number) => `M482 ${cy} H496 C520 ${cy} 516 ${yc} 540 ${yc} H${mx}`;

  // ---- Narrow layout (phones) ----
  const cx = 16;
  const bw = 168;
  const V: Box[] = [
    { x: cx, y: 0, w: bw, h: 38, label: "client", sub: "any OpenAI SDK" },
    { x: cx, y: 62, w: bw, h: 38, label: "auth", sub: "key to client" },
    { x: cx, y: 124, w: bw, h: 38, label: "router", sub: "named or auto" },
    { x: cx, y: 186, w: bw, h: 38, label: "cache", sub: "exact match" },
    { x: cx, y: 248, w: bw, h: 38, label: "executor", sub: "retry, failover" },
  ];
  const vm: Box[] = [
    { x: 92, y: 314, w: 248, h: 30, label: m1 },
    { x: 92, y: 356, w: 248, h: 30, label: m2 },
    { x: 92, y: 398, w: 248, h: 30, label: m3 },
  ];
  const ledgerV: Box = { x: 196, y: 248, w: 144, h: 38, label: "cost ledger", sub: "client + feature" };
  const vx = cx + bw / 2;
  const vfan = (yc: number) => `M${vx} 286 V${yc - 12} Q${vx} ${yc} ${vx + 12} ${yc} H92`;

  return (
    <figure className="m-0">
      <svg
        viewBox="0 0 760 222"
        className="hidden h-auto w-full sm:block"
        role="img"
        aria-labelledby="rp-title rp-desc"
      >
        <title id="rp-title">The request path through Switchyard</title>
        <desc id="rp-desc">
          A request goes from the client through auth, the router and the exact cache to the executor. A cache hit
          returns to the client at zero cost. The executor tries targets in order behind circuit breakers: here the
          first target&apos;s breaker is open, so it is skipped and the second answers. Every request is written to the
          cost ledger per client and feature.
        </desc>
        {/* cache hit returns straight to the client */}
        <path d={`M324 78 V58 Q324 20 282 20 H74 Q32 20 32 58 V78`} className={wire} strokeDasharray="2 4" />
        <rect x={140} y={12} width={78} height={16} className="fill-page" />
        <text x={179} y={24} textAnchor="middle" className="fill-muted font-mono text-[10px]">
          hit, $0
        </text>
        {/* main chain */}
        <path d={`M64 ${cy} H84 M162 ${cy} H182 M266 ${cy} H286 M362 ${cy} H382`} className={wire} />
        <path d={`M64 ${cy} H84 M162 ${cy} H182 M266 ${cy} H286 M362 ${cy} H382`} className={live} strokeWidth={1.6} />
        {/* fan out to targets */}
        <path d={fan(47)} className={wire} strokeDasharray="3 3" />
        <path d={fan(98)} className={wire} />
        <path d={fan(98)} className={live} strokeWidth={1.6} />
        <path d={fan(149)} className={wire} />
        <Breaker x={546} y={47} open />
        <Breaker x={546} y={98} />
        <Breaker x={546} y={149} />
        <text x={mx} y={24} className="fill-faint font-mono text-[9.5px]">
          upstream models, in fallback order
        </text>
        {/* ledger */}
        <path d={`M432 118 V170`} className={wire} />
        <path d={`M432 118 V170`} className={live} strokeWidth={1.6} />
        {Object.values(H).map((b) => (
          <Node key={b.label} b={b} strong={b.label === "executor"} />
        ))}
        {ms.map((b, i) => (
          <Model key={b.label} b={b} open={i === 0} />
        ))}
        <g className="stroke-bad" strokeWidth={1.4} fill="none" strokeLinecap="round">
          <circle cx={mx + 3} cy={190} r={2} className="fill-surface" />
          <line x1={mx + 4.5} y1={189} x2={mx + 13} y2={183} />
        </g>
        <text x={mx + 20} y={193} className="fill-muted font-mono text-[9.5px]">
          breaker open: no timeout paid
        </text>
      </svg>

      <svg viewBox="0 0 344 470" className="block h-auto w-full sm:hidden" role="img" aria-labelledby="rpm-title rpm-desc">
        <title id="rpm-title">The request path through Switchyard</title>
        <desc id="rpm-desc">
          Client, auth, router, exact cache and executor in a column. The executor tries three upstream models in
          order; the first target&apos;s breaker is open, so the second answers. A cache hit returns to the client at zero
          cost, and every request is written to the cost ledger.
        </desc>
        <path d={`M${cx} 205 H6 V19 H${cx}`} className={wire} strokeDasharray="2 4" />
        <path d={`M${vx} 38 V62 M${vx} 100 V124 M${vx} 162 V186 M${vx} 224 V248`} className={wire} />
        <path
          d={`M${vx} 38 V62 M${vx} 100 V124 M${vx} 162 V186 M${vx} 224 V248`}
          className={live}
          strokeWidth={1.6}
        />
        <text x={cx + bw + 10} y={209} className="fill-muted font-mono text-[10px]">
          hit returns, $0
        </text>
        <path d={vfan(329)} className={wire} strokeDasharray="3 3" />
        <path d={vfan(371)} className={wire} />
        <path d={vfan(371)} className={live} strokeWidth={1.6} />
        <path d={vfan(413)} className={wire} />
        <path d={`M${cx + bw} 267 H196`} className={wire} />
        <path d={`M${cx + bw} 267 H196`} className={live} strokeWidth={1.6} />
        <Breaker x={82} y={329} open />
        <Breaker x={82} y={371} />
        <Breaker x={82} y={413} />
        {V.map((b) => (
          <Node key={b.label} b={b} strong={b.label === "executor"} />
        ))}
        <Node b={ledgerV} />
        {vm.map((b, i) => (
          <Model key={b.label} b={b} open={i === 0} />
        ))}
        <text x={92} y={450} className="fill-muted font-mono text-[10px]">
          open breaker: skipped, no timeout paid
        </text>
      </svg>
    </figure>
  );
}
