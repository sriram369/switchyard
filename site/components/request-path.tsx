/*
 * The request path as line art: client, auth, router, exact cache, executor (retry, failover,
 * per-target circuit breakers), upstream models, cost ledger. Mirrors DESIGN.md section 3.
 * The drawn scenario is one real behavior: the first target's breaker is open, so the call
 * skips it and the next target answers. Packets move along that live path.
 */

type Box = { x: number; y: number; w: number; h: number; label: string; sub?: string };

function Node({ b, strong, large }: { b: Box; strong?: boolean; large?: boolean }) {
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
        className={`fill-ink font-sans ${large ? "text-[14px]" : "text-[12px]"}`}
      >
        {b.label}
      </text>
      {b.sub && (
        <text x={b.x + b.w / 2} y={b.y + b.h / 2 + (large ? 14 : 11)} textAnchor="middle" className={`fill-muted font-mono ${large ? "text-[11.5px]" : "text-[10px]"}`}>
          {b.sub}
        </text>
      )}
    </g>
  );
}

function Model({ b, open, large }: { b: Box; open?: boolean; large?: boolean }) {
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
        className={`font-mono ${large ? "text-[11.5px]" : "text-[10px]"} ${open ? "fill-faint" : "fill-ink-2"}`}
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

  // ---- Wide layout (sm and up). Captions keep at least 10 px to the box edge. ----
  const H = { client: { x: 0, y: 78, w: 62, h: 40, label: "client", sub: "any SDK" } } as Record<string, Box>;
  H.auth = { x: 80, y: 78, w: 82, h: 40, label: "auth", sub: "app's key" };
  H.router = { x: 180, y: 78, w: 98, h: 40, label: "router", sub: "named or auto" };
  H.cache = { x: 296, y: 78, w: 88, h: 40, label: "cache", sub: "exact match" };
  H.exec = { x: 402, y: 78, w: 104, h: 40, label: "executor", sub: "retry, backup" };
  H.ledger = { x: 395, y: 170, w: 118, h: 40, label: "cost ledger", sub: "client + feature" };
  const mx = 568;
  const ms: Box[] = [
    { x: mx, y: 32, w: 192, h: 30, label: m1 },
    { x: mx, y: 83, w: 192, h: 30, label: m2 },
    { x: mx, y: 134, w: 192, h: 30, label: m3 },
  ];
  const cy = 98;
  const chain = `M62 ${cy} H80 M162 ${cy} H180 M278 ${cy} H296 M384 ${cy} H402`;
  const fan = (yc: number) => `M506 ${cy} H514 C534 ${cy} 530 ${yc} 552 ${yc} H${mx}`;

  // ---- Narrow layout (phones): drawn at about 1:1, so the type is set larger ----
  const cx = 16;
  const bw = 168;
  const V: Box[] = [
    { x: cx, y: 0, w: bw, h: 46, label: "client", sub: "any OpenAI SDK" },
    { x: cx, y: 68, w: bw, h: 46, label: "auth", sub: "app's key" },
    { x: cx, y: 136, w: bw, h: 46, label: "router", sub: "named or auto" },
    { x: cx, y: 204, w: bw, h: 46, label: "cache", sub: "exact match" },
    { x: cx, y: 272, w: bw, h: 46, label: "executor", sub: "retry, backup" },
  ];
  const vm: Box[] = [
    { x: 92, y: 344, w: 248, h: 34, label: m1 },
    { x: 92, y: 390, w: 248, h: 34, label: m2 },
    { x: 92, y: 436, w: 248, h: 34, label: m3 },
  ];
  const ledgerV: Box = { x: 200, y: 272, w: 140, h: 46, label: "cost ledger", sub: "client + feature" };
  const vx = cx + bw / 2;
  const vchain = `M${vx} 46 V68 M${vx} 114 V136 M${vx} 182 V204 M${vx} 250 V272`;
  const vfan = (yc: number) => `M${vx} 318 V${yc - 12} Q${vx} ${yc} ${vx + 12} ${yc} H92`;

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
        <path d={`M340 78 V58 Q340 20 298 20 H73 Q31 20 31 58 V78`} className={wire} strokeDasharray="2 4" />
        <rect x={146} y={12} width={78} height={16} className="fill-page" />
        <text x={185} y={24} textAnchor="middle" className="fill-muted font-mono text-[10px]">
          hit, $0
        </text>
        {/* main chain */}
        <path d={chain} className={wire} />
        <path d={chain} className={live} strokeWidth={1.6} />
        {/* fan out to targets */}
        <path d={fan(47)} className={wire} strokeDasharray="3 3" />
        <path d={fan(98)} className={wire} />
        <path d={fan(98)} className={live} strokeWidth={1.6} />
        <path d={fan(149)} className={wire} />
        <Breaker x={558} y={47} open />
        <Breaker x={558} y={98} />
        <Breaker x={558} y={149} />
        <text x={mx} y={24} className="fill-faint font-mono text-[9.5px]">
          models, in backup order
        </text>
        {/* ledger */}
        <path d={`M454 118 V170`} className={wire} />
        <path d={`M454 118 V170`} className={live} strokeWidth={1.6} />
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

      <svg viewBox="0 0 344 502" className="block h-auto w-full sm:hidden" role="img" aria-labelledby="rpm-title rpm-desc">
        <title id="rpm-title">The request path through Switchyard</title>
        <desc id="rpm-desc">
          Client, auth, router, exact cache and executor in a column. The executor tries three upstream models in
          order; the first target&apos;s breaker is open, so the second answers. A cache hit returns to the client at zero
          cost, and every request is written to the cost ledger.
        </desc>
        <path d={`M${cx} 227 H6 V23 H${cx}`} className={wire} strokeDasharray="2 4" />
        <path d={vchain} className={wire} />
        <path
          d={vchain}
          className={live}
          strokeWidth={1.6}
        />
        <text x={cx + bw + 10} y={231} className="fill-muted font-mono text-[11.5px]">
          hit returns, $0
        </text>
        <path d={vfan(361)} className={wire} strokeDasharray="3 3" />
        <path d={vfan(407)} className={wire} />
        <path d={vfan(407)} className={live} strokeWidth={1.6} />
        <path d={vfan(453)} className={wire} />
        <path d={`M${cx + bw} 295 H200`} className={wire} />
        <path d={`M${cx + bw} 295 H200`} className={live} strokeWidth={1.6} />
        <Breaker x={82} y={361} open />
        <Breaker x={82} y={407} />
        <Breaker x={82} y={453} />
        {V.map((b) => (
          <Node key={b.label} b={b} strong={b.label === "executor"} large />
        ))}
        <Node b={ledgerV} large />
        {vm.map((b, i) => (
          <Model key={b.label} b={b} open={i === 0} large />
        ))}
        <text x={92} y={492} className="fill-muted font-mono text-[11.5px]">
          open breaker: skipped, no wait
        </text>
      </svg>
    </figure>
  );
}
