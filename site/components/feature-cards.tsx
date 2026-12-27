import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { usd, int, pct, date } from "@/lib/format";
import type { CacheResult, RouterOptions } from "@/lib/data";

/*
 * Cards that show one real behavior each: breaker keys, GET /v1/usage and a test result. Thresholds and targets come from the repo at build time.
 */

export function Card({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div
      role="group"
      aria-label={label}
      className="w-full min-w-0 border border-line bg-surface text-left"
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

/* ---------- Routing ---------- */

/** The rules that we tested, and how often each picked well enough on prompts it had not seen. */
export function RuleTestCard({ result }: { result: RouterOptions | null }) {
  const rows = ["always_cheap", "auto", "kind", "always_expensive"].flatMap((id) => {
    const option = result?.options[id];
    return option ? [{ id, name: RULES[id], ...option.held_back }] : [];
  });
  return (
    <Card label="Test of rules that pick a model">
      <CardHead left={`${result?.prompts ?? 0} test prompts`} right={<Badge tone="neutral">real models</Badge>} />
      <table className="w-full text-[13px] leading-5">
        <thead>
          <tr className="text-left text-[12px] text-muted">
            <th className="py-2.5 pl-4 pr-2 align-bottom font-normal sm:pl-5">Who picks</th>
            <th className="text-balance px-2 py-2.5 text-right font-normal">As good as the expensive one</th>
            <th className="py-2.5 pl-2 pr-4 text-right align-bottom font-normal sm:pr-5">Cost</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line border-t border-line">
          {rows.map((r) => (
            <tr key={r.id} className={r.id === "always_cheap" ? "text-ink" : "text-ink-2"}>
              <th scope="row" className="py-2.5 pl-4 pr-2 text-left font-normal sm:pl-5">
                {r.name}
              </th>
              <td className="tabular px-2 py-2.5 text-right">
                {r.as_good} <span className="text-muted">of {result?.prompts}</span>
              </td>
              <td className={`tabular py-2.5 pl-2 pr-4 text-right sm:pr-5 ${r.id === "always_cheap" ? "text-accent-ink" : ""}`}>
                ${r.cost_usd.toFixed(3)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

const RULES: Record<string, string> = {
  always_cheap: "Always cheap",
  auto: "Our rule from v1",
  kind: "By kind of task",
  always_expensive: "Always expensive",
};

/* ---------- Circuit breaker ---------- */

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
    <Card label="Circuit breaker opening and closing">
      <CardHead left={`Circuit breaker for ${target.split("/").pop()}`} />
      <ol className="relative px-4 py-3 sm:px-5">
        {steps.map((s, i) => (
          <li key={i} className="grid grid-cols-[88px_1fr] items-start gap-x-3 py-2">
            <span>
              <Badge tone={s.tone}>{s.state}</Badge>
            </span>
            <span className="text-[12.5px] leading-5 text-ink-2">{s.when}</span>
            <span className="col-start-2 font-mono text-[11.5px] text-muted">{s.key}</span>
          </li>
        ))}
      </ol>
    </Card>
  );
}

/* ---------- Ledger ---------- */

export function LedgerCard({ result }: { result: CacheResult | null }) {
  if (!result) {
    return (
      <Card label="Cost ledger">
        <CardHead left="GET /v1/usage?group_by=route" right={<Badge tone="neutral">pending</Badge>} />
        <p className="px-4 py-6 text-[13px] text-muted sm:px-5">
          This card shows a real ledger row from the cache benchmark once its result file is published.
        </p>
      </Card>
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
    <Card label="Cost ledger row">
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
        The models and their costs are simulated.
      </p>
    </Card>
  );
}
