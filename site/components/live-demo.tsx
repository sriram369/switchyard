"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { ArrowCounterClockwise, CloudSlash, PaperPlaneRight } from "@phosphor-icons/react/dist/ssr";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { TextArea } from "@/components/ui/text-area";
import { ReplyText } from "@/components/reply-text";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { plural, usd } from "@/lib/format";
import { SlashBreak } from "@/components/slash-break";

/*
 * The live demo talks to the real gateway (POST {NEXT_PUBLIC_GATEWAY_URL}/demo/chat).
 * Nothing here is simulated in the browser: route, attempts, cache status, cost and latency are
 * exactly what the gateway returned. When it cannot be reached the panel says so.
 */

const GATEWAY = (process.env.NEXT_PUBLIC_GATEWAY_URL ?? "").replace(/\/+$/, "");
const MAX = 500;

type Route = "auto" | "fast" | "smart";
type Attempt = {
  target: string;
  outcome: "ok" | "error" | "circuit_open";
  status: number | null;
  latency_ms: number;
  error: string | null;
};
type Reply = {
  request_id: string;
  reply: string;
  route: string;
  route_reason: string;
  target: string;
  attempts: Attempt[];
  cache: "hit" | "miss" | "skip";
  cost_usd: number;
  cost_source: "provider" | "price_table" | "cache";
  latency_ms: number;
  budget: { spent_today_usd: number; cap_usd: number; requests_left_this_minute: number };
  /** Which serverless instance answered, and whether its state is shared or in memory. */
  instance?: string;
  state?: "memory" | "shared";
};
type Failure = { kind: "offline" } | { kind: "error"; status: number; code: string; message: string; attempts: Attempt[] };
type Run = { id: number; prompt: string; options: string; result: Reply };
type Stats = {
  requests_today: number;
  cache_hits_today: number;
  spent_today_usd: number;
  cap_usd: number;
  routes?: Route[];
  instance?: string;
  state?: "memory" | "shared";
};

const EXAMPLES: { label: string; prompt: string }[] = [
  { label: "Classify a ticket", prompt: "Classify this support ticket as billing, bug or feature request: \"I was charged twice this month.\"" },
  {
    label: "Debug some code",
    prompt: "Why does this loop never exit, and how would you fix it?\n\ndef drain(q):\n    while q:\n        item = q[0]\n        handle(item)",
  },
];

/** Parses an x-switchyard-attempts header: "target=error:503, target=ok" */
function parseAttemptsHeader(value: string | null): Attempt[] {
  if (!value) return [];
  return value.split(/,\s*/).flatMap((part) => {
    const eq = part.lastIndexOf("=");
    if (eq < 0) return [];
    const [outcome, status] = part.slice(eq + 1).split(":");
    return [
      {
        target: part.slice(0, eq),
        outcome: (outcome as Attempt["outcome"]) ?? "error",
        status: status ? Number(status) : null,
        latency_ms: NaN,
        error: null,
      },
    ];
  });
}

const ERROR_COPY: Record<string, string> = {
  rate_limited: "Too many requests from here in the last minute. Wait a moment and send again.",
  demo_budget_exhausted: "The demo has spent its daily budget on real model calls. It resets at 00:00 UTC.",
  invalid_request: "The gateway rejected the request.",
};

export function LiveDemo() {
  const [prompt, setPrompt] = useState(EXAMPLES[0].prompt);
  const [chosenRoute, setRoute] = useState<Route>("auto");
  const [outage, setOutage] = useState(false);
  const [useCache, setUseCache] = useState(true);
  const [pending, setPending] = useState(false);
  const [runs, setRuns] = useState<Run[]>([]);
  const [failure, setFailure] = useState<Failure | null>(GATEWAY ? null : { kind: "offline" });
  const [stats, setStats] = useState<Stats | null>(null);
  // Routes the gateway actually allows; until /demo/stats answers, offer only "auto", which every
  // deployment allows, so a visitor can't pick a route that is then rejected.
  const allowedRoutes: Route[] = stats?.routes ?? ["auto"];
  // Derived, not synced in an effect: a choice the gateway doesn't allow falls back to the first
  // allowed route, so what's shown is always what gets sent.
  const route: Route = allowedRoutes.includes(chosenRoute) ? chosenRoute : (allowedRoutes[0] ?? "auto");
  const seq = useRef(0);
  const reduce = useReducedMotion();
  const resultsId = useId();

  // Today's totals, optional: the send path is what reports whether the gateway is reachable.
  useEffect(() => {
    if (!GATEWAY) return;
    let live = true;
    fetch(`${GATEWAY}/demo/stats`, { cache: "no-store" })
      .then((r) => (r.ok ? (r.json() as Promise<Stats>) : null))
      .then((s) => {
        if (live && s) setStats(s);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  const send = useCallback(async () => {
    const text = prompt.trim();
    if (!text || pending) return;
    if (!GATEWAY) {
      setFailure({ kind: "offline" });
      return;
    }
    setPending(true);
    setFailure(null);
    try {
      const res = await fetch(`${GATEWAY}/demo/chat`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ prompt: text.slice(0, MAX), route, simulate_outage: outage, use_cache: useCache }),
      });
      if (!res.ok) {
        let code = "upstream_error";
        let message = `The gateway answered ${res.status}.`;
        let attempts: Attempt[] | undefined;
        try {
          const body = (await res.json()) as {
            error?: { code?: string; message?: string; attempts?: Attempt[] };
          };
          code = body.error?.code ?? code;
          message = body.error?.message ?? message;
          // The body carries each attempt's latency and error text; the header only has outcomes.
          attempts = body.error?.attempts;
        } catch {
          // Non-JSON error body: keep the status line.
        }
        setFailure({
          kind: "error",
          status: res.status,
          code,
          message,
          attempts: attempts ?? parseAttemptsHeader(res.headers.get("x-switchyard-attempts")),
        });
        return;
      }
      const result = (await res.json()) as Reply;
      seq.current += 1;
      const options = [route, outage ? "outage" : null, useCache ? "cache on" : "cache off"].filter(Boolean).join(", ");
      setRuns((prev) => [{ id: seq.current, prompt: text, options, result }, ...prev].slice(0, 6));
      setStats((s) =>
        s
          ? {
              ...s,
              requests_today: s.requests_today + 1,
              cache_hits_today: s.cache_hits_today + (result.cache === "hit" ? 1 : 0),
              spent_today_usd: result.budget.spent_today_usd,
            }
          : s,
      );
    } catch {
      setFailure({ kind: "offline" });
    } finally {
      setPending(false);
    }
  }, [prompt, route, outage, useCache, pending]);

  const latest = runs[0];
  // On an error the latest success is no longer shown above, so it belongs in the history too.
  const earlier = failure ? runs : runs.slice(1);

  return (
    <div className="border border-line bg-surface">
      {/* Composer */}
      <form
        className="space-y-5 p-4 sm:p-6"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <div className="flex flex-wrap gap-2" aria-label="Example prompts">
          {EXAMPLES.map((ex) => (
            <button
              key={ex.label}
              type="button"
              onClick={() => setPrompt(ex.prompt)}
              aria-pressed={prompt === ex.prompt}
              className="h-8 border border-line-strong px-3 text-[13px] text-ink-2 transition-colors duration-150 hover:bg-tray aria-pressed:border-ink aria-pressed:text-ink"
            >
              {ex.label}
            </button>
          ))}
        </div>
        <TextArea
          label="Prompt"
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          maxLength={MAX}
          counter
          minRows={3}
          maxRows={8}
          onSubmitShortcut={() => send()}
          hint="Sent with temperature 0 to real models through OpenRouter. Cmd or Ctrl + Enter sends."
        />
        <div className="grid gap-5 sm:grid-cols-[auto_1fr] sm:items-start sm:gap-8">
          <div>
            <p id="route-label" className="mb-2 text-[13px] font-medium text-ink">
              Route
            </p>
            <SegmentedControl<Route>
              aria-labelledby="route-label"
              value={route}
              onChange={setRoute}
              options={allowedRoutes.map((v) => ({ value: v, label: v }))}
            />
          </div>
          <div className="space-y-3">
            <Switch
              checked={outage}
              onChange={(e) => setOutage(e.target.checked)}
              label="Simulate primary outage"
              description="The first target fails, so you can watch the retry and failover."
            />
            <Switch
              checked={useCache}
              onChange={(e) => setUseCache(e.target.checked)}
              label="Use cache"
              description="Repeat a prompt and the second answer comes from the cache at $0."
            />
          </div>
        </div>
        <div className="flex flex-col-reverse gap-3 border-t border-line pt-5 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-[12.5px] text-muted" aria-live="polite">
            {stats
              ? `${stats.state === "memory" ? "This instance today" : "Today"}: ${plural(stats.requests_today, "request")}, ${plural(stats.cache_hits_today, "cache hit")}, ${usd(stats.spent_today_usd)} of a ${usd(stats.cap_usd)} daily cap.`
              : "Every response shows its route, attempts, cache status, cost and latency."}
          </p>
          <Button
            type="submit"
            loading={pending}
            disabled={!prompt.trim()}
            icon={<PaperPlaneRight weight="fill" />}
            className="w-full sm:w-auto"
          >
            {pending ? "Sending" : "Send request"}
          </Button>
        </div>
      </form>

      {/* Result */}
      <div id={resultsId} className="border-t border-line bg-tray p-4 sm:p-6" aria-live="polite" aria-busy={pending}>
        {pending && !latest ? (
          <ResultSkeleton />
        ) : failure?.kind === "offline" ? (
          <EmptyState
            bare
            icon={<CloudSlash />}
            title="The live demo is offline right now"
            text="The demo gateway could not be reached from this page. The benchmarks below are static and still current."
            action={
              GATEWAY ? (
                <Button variant="secondary" size="sm" icon={<ArrowCounterClockwise />} onClick={() => send()}>
                  Try again
                </Button>
              ) : undefined
            }
          />
        ) : failure?.kind === "error" ? (
          <ErrorPanel failure={failure} />
        ) : latest ? (
          <ResultView run={latest} reduce={Boolean(reduce)} pending={pending} />
        ) : (
          <p className="py-6 text-center text-[13.5px] text-muted">
            Send a request to see which route it took, every attempt, the cache status and what it cost.
          </p>
        )}

        {earlier.length > 0 && (
          <div className="mt-6 border-t border-line pt-4">
            <h4 className="text-[13px] font-medium text-ink">Earlier in this session</h4>
            <ul className="mt-2 divide-y divide-line">
              {earlier.map((r) => (
                <li key={r.id} className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 py-2.5 text-[12.5px] sm:grid-cols-[1fr_auto_auto_auto]">
                  <span className="min-w-0 truncate text-ink-2" title={r.prompt}>
                    {r.prompt}
                  </span>
                  <span className="font-mono text-muted sm:order-none">{r.result.route}</span>
                  <span className="font-mono text-muted">{r.result.cache}</span>
                  <span className="tabular text-right font-mono text-ink">{usd(r.result.cost_usd)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

const latency = (v: number) => (v < 1 ? "under 1 ms" : `${Math.round(v).toLocaleString("en-US")} ms`);

function ResultSkeleton() {
  return (
    <div className="space-y-4" aria-label="Waiting for the gateway">
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-2">
            <Skeleton width="45%" height={10} />
            <Skeleton width="70%" height={18} />
          </div>
        ))}
      </div>
      <Skeleton height={36} />
      <Skeleton height={60} />
    </div>
  );
}

function outcomeBadge(a: Attempt) {
  if (a.outcome === "ok") return <Badge tone="success">ok</Badge>;
  if (a.outcome === "circuit_open") return <Badge tone="warning">circuit open</Badge>;
  return <Badge tone="danger">{a.status ? `error ${a.status}` : "error"}</Badge>;
}

function Attempts({ attempts, reduce }: { attempts: Attempt[]; reduce: boolean }) {
  return (
    <ol className="divide-y divide-line border border-line bg-surface" aria-label="Attempts, in order">
      <AnimatePresence initial={!reduce}>
        {attempts.map((a, i) => (
          <motion.li
            key={`${i}-${a.target}`}
            initial={reduce ? false : { opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.24, delay: reduce ? 0 : i * 0.14, ease: [0.23, 1, 0.32, 1] }}
            className="grid grid-cols-[auto_1fr] gap-3 px-3 py-2.5 sm:px-4"
          >
            <span className="mt-0.5 font-mono text-[12px] text-faint">{i + 1}</span>
            <span className="min-w-0">
              <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
                <span className="min-w-0 font-mono text-[12px] text-ink">
                  <SlashBreak text={a.target} />
                </span>
                <span className="flex items-center gap-2">
                  {Number.isFinite(a.latency_ms) && (
                    <span className="tabular font-mono text-[11.5px] text-muted">{latency(a.latency_ms)}</span>
                  )}
                  {outcomeBadge(a)}
                </span>
              </span>
              {a.error && <span className="mt-0.5 block break-words text-[12px] text-muted">{a.error}</span>}
            </span>
          </motion.li>
        ))}
      </AnimatePresence>
    </ol>
  );
}

function ResultView({ run, reduce, pending }: { run: Run; reduce: boolean; pending: boolean }) {
  const r = run.result;
  const cells: { k: string; v: React.ReactNode }[] = [
    { k: "Route", v: r.route },
    {
      k: "Cache",
      v: <Badge tone={r.cache === "hit" ? "success" : "neutral"}>{r.cache}</Badge>,
    },
    { k: "Cost", v: usd(r.cost_usd) },
    { k: "Latency", v: latency(r.latency_ms) },
  ];
  return (
    <div className={pending ? "opacity-60 transition-opacity" : "transition-opacity"}>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-4 sm:grid-cols-4">
        {cells.map((c) => (
          <div key={c.k}>
            <dt className="text-[12px] text-muted">{c.k}</dt>
            <dd className="tabular mt-1 text-[18px] leading-6 tracking-[-0.01em] text-ink">{c.v}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-4 font-mono text-[12px] leading-5 text-muted">
        <span className="text-faint">route-reason:</span> <span className="text-ink-2">{r.route_reason}</span>
      </p>
      <div className="mt-4">
        <h4 className="mb-2 text-[13px] font-medium text-ink">
          Attempts {r.cache === "hit" && <span className="font-normal text-muted">(none: served from cache)</span>}
        </h4>
        {r.attempts.length > 0 && <Attempts key={run.id} attempts={r.attempts} reduce={reduce} />}
      </div>
      <div className="mt-4">
        <h4 className="mb-2 text-[13px] font-medium text-ink">Reply from {r.target}</h4>
        <div className="max-h-56 overflow-y-auto break-words border border-line bg-surface p-3 text-[14px] leading-6 text-ink-2 sm:p-4">
          {r.reply ? <ReplyText text={r.reply} /> : <span className="text-muted">(empty reply)</span>}
        </div>
      </div>
      <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11.5px] text-muted">
        <span>cost source: {r.cost_source}</span>
        {r.instance && (
          <span>
            instance {r.instance}
            {r.state === "memory" ? " (in-memory state)" : ""}
          </span>
        )}
        <span>
          spent today: {usd(r.budget.spent_today_usd)} of {usd(r.budget.cap_usd)}
        </span>
        <span>{plural(r.budget.requests_left_this_minute, "request")} left this minute</span>
      </p>
    </div>
  );
}

function ErrorPanel({ failure }: { failure: Extract<Failure, { kind: "error" }> }) {
  const lead = ERROR_COPY[failure.code];
  return (
    <div role="alert">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={failure.status >= 500 ? "danger" : "warning"}>{failure.status}</Badge>
        <span className="font-mono text-[12px] text-muted">{failure.code}</span>
      </div>
      <p className="mt-3 text-[14px] leading-6 text-ink">{lead ?? failure.message}</p>
      {lead && failure.message && <p className="mt-1 text-[13px] text-muted">{failure.message}</p>}
      {failure.attempts.length > 0 && (
        <div className="mt-4">
          <h4 className="mb-2 text-[13px] font-medium text-ink">
            {failure.attempts.some((a) => a.outcome === "circuit_open")
              ? "Every target was tried or skipped by an open breaker"
              : "Every target was tried"}
          </h4>
          <Attempts attempts={failure.attempts} reduce />
        </div>
      )}
    </div>
  );
}
