import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { SlashBreak } from "@/components/slash-break";
import { usd, int, pct, date } from "@/lib/format";
import type { CacheResult } from "@/lib/data";

/*
 * The crisp cards that float on the dither panels. Each shows one real behavior in the exact
 * shape the gateway emits it: response headers (DESIGN.md section 6), the attempts list, breaker
 * keys, and GET /v1/usage. Weights, thresholds and targets come from the repo at build time.
 */

export function FloatCard({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div
      role="group"
      aria-label={label}
      className="w-full max-w-[520px] border border-line bg-surface text-left shadow-card"
    >
      {children}
    </div>
  );
}

function CardHead({ left, right }: { left: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex min-h-11 items-center justify-between gap-3 border-b border-line px-4 py-2 sm:px-5">
      <span className="min-w-0 font-mono text-[11.5px] leading-5 text-muted">{left}</span>
      {right}
    </div>
  );
}

function Header({ name, value, accent }: { name: string; value: ReactNode; accent?: boolean }) {
  return (
    <div className="flex min-w-0 flex-wrap gap-x-2 font-mono text-[11.5px] leading-5 sm:text-[12px]">
      <span className="text-muted">{name}:</span>
      <span className={accent ? "[overflow-wrap:anywhere] text-accent-ink" : "[overflow-wrap:anywhere] text-ink"}>{value}</span>
    </div>
  );
}

function Headers({ children }: { children: ReactNode }) {
  return <div className="space-y-1 border-t border-line bg-tray px-4 py-3 sm:px-5">{children}</div>;
}

/* ---------- 1. Routing ---------- */

export function RouteCard({ weights, threshold }: { weights: Record<string, number>; threshold: number | null }) {
  const matched = ["code", "reasoning"];
  const score = matched.reduce((s, k) => s + (weights[k] ?? 0), 0);
  const limit = threshold ?? 0.5;
  const route = score >= limit ? "smart" : "fast";
  const order = Object.keys(weights);
  return (
    <FloatCard label="Auto routing decision">
      <CardHead left="POST /v1/chat/completions" right={<Badge tone="neutral">model: auto</Badge>} />
      <div className="px-4 py-4 sm:px-5">
        <p className="truncate font-mono text-[12px] text-ink-2">
          &quot;Why does this loop never exit? def drain(q): while q: ...&quot;
        </p>
        <ul className="mt-4 grid grid-cols-1 gap-x-6 gap-y-1.5 sm:grid-cols-2" aria-label="Routing signals">
          {order.map((k) => {
            const on = matched.includes(k);
            return (
              <li key={k} className="flex items-center justify-between gap-3 font-mono text-[12px]">
                <span className={on ? "text-ink" : "text-faint"}>{k}</span>
                <span className={on ? "tabular text-ink" : "tabular text-faint"}>
                  {on ? "+" : ""}
                  {(weights[k] ?? 0).toFixed(2)}
                  <span className="sr-only">{on ? " matched" : " not matched"}</span>
                </span>
              </li>
            );
          })}
        </ul>
        <p className="mt-4 flex items-baseline justify-between border-t border-dashed border-line pt-3 font-mono text-[12px]">
          <span className="text-muted">score vs threshold</span>
          <span className="tabular text-ink">
            {score.toFixed(2)} &ge; {limit.toFixed(2)}
          </span>
        </p>
      </div>
      <Headers>
        <Header name="x-switchyard-route" value={route} />
        <Header
          name="x-switchyard-route-reason"
          value={`auto score=${score.toFixed(2)} (${matched.join("+")})`}
          accent
        />
      </Headers>
    </FloatCard>
  );
}

/* ---------- 2. Cache ---------- */

export function CacheCard({ target }: { target: string }) {
  // Cost and target as documented in DESIGN.md section 6.
  const cost = 0.00065934;
  const rows = [
    { n: 1, cache: "miss", cost: usd(cost), note: "provider-billed" },
    { n: 2, cache: "hit", cost: "$0", note: `saved ${usd(cost)}` },
  ];
  return (
    <FloatCard label="Exact cache hit">
      <CardHead left="Same request, sent twice, temperature 0" />
      <ol className="divide-y divide-line">
        {rows.map((r) => (
          <li key={r.n} className="grid grid-cols-[auto_1fr_auto] items-center gap-3 px-4 py-3 sm:px-5">
            <span className="font-mono text-[12px] text-faint">#{r.n}</span>
            <span className="flex min-w-0 items-center gap-2">
              <Badge tone={r.cache === "hit" ? "success" : "neutral"}>{r.cache}</Badge>
              <span className="truncate font-mono text-[12px] text-muted">{r.note}</span>
            </span>
            <span className="tabular font-mono text-[13px] text-ink">{r.cost}</span>
          </li>
        ))}
      </ol>
      <Headers>
        <Header name="x-switchyard-cache" value="hit" accent />
        <Header name="x-switchyard-target" value={target} />
        <Header name="x-switchyard-cost-usd" value="0" />
      </Headers>
    </FloatCard>
  );
}

/* ---------- 3. Failover ---------- */

export function FailoverCard({ first, second, perTarget }: { first: string; second: string; perTarget: number }) {
  const attempts = [
    ...Array.from({ length: perTarget }, (_, i) => ({
      target: first,
      outcome: "error",
      status: 503,
      action: i < perTarget - 1 ? "retry after backoff" : "fail over",
    })),
    { target: second, outcome: "ok", status: 200, action: "answered" },
  ];
  const header = attempts
    .map((a) => `${a.target}=${a.outcome}${a.outcome !== "ok" ? `:${a.status}` : ""}`)
    .join(", ");
  return (
    <FloatCard label="Failover after an upstream 503">
      <CardHead left="Route fast, upstream returns 503" right={<Badge tone="success">200 to client</Badge>} />
      <ol className="divide-y divide-line">
        {attempts.map((a, i) => (
          <li key={i} className="grid grid-cols-[auto_1fr] items-start gap-3 px-4 py-2.5 sm:px-5">
            <span className="mt-0.5 font-mono text-[12px] text-faint">{i + 1}</span>
            <span className="min-w-0">
              <span className="flex items-start justify-between gap-3">
                <span className="min-w-0 font-mono text-[12px] text-ink">
                  <SlashBreak text={a.target} />
                </span>
                <Badge tone={a.outcome === "ok" ? "success" : "danger"}>
                  {a.outcome === "ok" ? "ok" : `error ${a.status}`}
                </Badge>
              </span>
              <span className="text-[12px] text-muted">{a.action}</span>
            </span>
          </li>
        ))}
      </ol>
      <Headers>
        <Header name="x-switchyard-attempts" value={header} />
      </Headers>
    </FloatCard>
  );
}

/* ---------- 4. Circuit breaker ---------- */

export function BreakerCard({
  target,
  threshold,
  resetS,
}: {
  target: string;
  threshold: number;
  resetS: number;
}) {
  const steps = [
    { state: "closed", tone: "success" as const, when: "requests flow", key: `fails < ${threshold}` },
    {
      state: "open",
      tone: "danger" as const,
      when: `${threshold} failures in a row: skipped for ${resetS} s, no timeout paid`,
      key: `open  PX ${resetS * 1000}`,
    },
    { state: "half-open", tone: "warning" as const, when: "exactly one probe across every instance", key: "probe  SET NX" },
    { state: "closed", tone: "success" as const, when: "probe succeeded", key: "fails = 0" },
  ];
  return (
    <FloatCard label="Circuit breaker opening and closing">
      <CardHead left={`breaker ${target}`} right={<span className="font-mono text-[11px] text-faint">Redis keys</span>} />
      <ol className="relative px-4 py-3 sm:px-5">
        {steps.map((s, i) => (
          <li key={i} className="grid grid-cols-[88px_1fr] items-start gap-3 py-2 sm:grid-cols-[96px_1fr_auto]">
            <span>
              <Badge tone={s.tone}>{s.state}</Badge>
            </span>
            <span className="text-[12.5px] leading-5 text-ink-2">{s.when}</span>
            <span className="col-start-2 font-mono text-[11.5px] text-muted sm:col-start-auto sm:text-right">{s.key}</span>
          </li>
        ))}
      </ol>
    </FloatCard>
  );
}

/* ---------- 5. Ledger ---------- */

export function LedgerCard({ result }: { result: CacheResult | null }) {
  if (!result) {
    return (
      <FloatCard label="Cost ledger">
        <CardHead left="GET /v1/usage?group_by=route" right={<Badge tone="neutral">pending</Badge>} />
        <p className="px-4 py-6 text-[13px] text-muted sm:px-5">
          This card shows a real ledger row from the cache benchmark once its result file is published.
        </p>
      </FloatCard>
    );
  }
  const hits = Math.round(result.hit_rate * result.requests);
  const saved = result.cost_without_cache_usd - result.cost_with_cache_usd;
  const row: [string, string][] = [
    ["requests", int(result.requests)],
    ["cache_hits", int(hits)],
    ["cost_usd", usd(result.cost_with_cache_usd)],
    ["saved_usd", usd(saved)],
  ];
  return (
    <FloatCard label="Cost ledger row">
      <CardHead left="GET /v1/usage?group_by=route" right={<Badge tone="neutral">route: fast</Badge>} />
      <dl className="grid grid-cols-2 gap-px bg-line">
        {row.map(([k, v]) => (
          <div key={k} className="bg-surface px-4 py-3 sm:px-5">
            <dt className="font-mono text-[11.5px] text-muted">{k}</dt>
            <dd className="tabular mt-1 text-[20px] leading-7 tracking-[-0.01em] text-ink">{v}</dd>
          </div>
        ))}
      </dl>
      <p className="border-t border-line bg-tray px-4 py-2.5 text-[12px] text-muted sm:px-5">
        From the cache benchmark of {date(result.environment.date)}: {pct(result.saved_fraction)} of spend saved.
      </p>
    </FloatCard>
  );
}
