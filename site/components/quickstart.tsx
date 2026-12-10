"use client";

import { useEffect, useId, useState } from "react";
import { Check, Copy } from "@phosphor-icons/react/dist/ssr";
import { SegmentedControl } from "@/components/ui/segmented-control";

/*
 * Quickstart: three ways to use Switchyard right now, each one copy block.
 * Long lines wrap inside the box so the page never scrolls sideways.
 */

const GATEWAY = (process.env.NEXT_PUBLIC_GATEWAY_URL || "https://switchyard-gateway.vercel.app").replace(/\/+$/, "");

type TabId = "try" | "hosted" | "app";

const TABS: { id: TabId; label: string; lang: string; code: string; note: string }[] = [
  {
    id: "try",
    label: "Try it",
    lang: "bash",
    code: [
      "uvx --from git+https://github.com/sriram369/switchyard switchyard serve --mock &",
      "until curl -sf localhost:8080/healthz >/dev/null; do sleep 1; done",
      `for i in 1 2; do curl -s localhost:8080/v1/chat/completions -H 'content-type: application/json' -d '{"model":"fast","temperature":0,"messages":[{"role":"user","content":"hi"}]}' -D - -o /dev/null | grep -iE 'x-switchyard-(target|cache|cost-usd)'; done`,
      "kill %1",
    ].join("\n"),
    note: "Paste it whole: it starts a gateway with mock upstreams in the background (no key, no spend), sends the same request twice (a miss, then a cache hit at $0) and stops it.",
  },
  {
    id: "hosted",
    label: "Hosted demo",
    lang: "bash",
    code: `curl -s ${GATEWAY}/demo/chat -H 'content-type: application/json' -d '{"prompt":"Say hi in five words","route":"auto"}'`,
    note: "The live gateway: real models, rate-limited and spend-capped.",
  },
  {
    id: "app",
    label: "Point your app",
    lang: "python",
    code: [
      "from openai import OpenAI",
      'client = OpenAI(base_url="http://localhost:8080/v1", api_key="<your switchyard key>")',
    ].join("\n"),
    note: 'Then use model "fast", "smart" or "auto". Everything else passes through.',
  },
];

export function Quickstart({ className }: { className?: string }) {
  const [active, setActive] = useState<TabId>("try");
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");
  const uid = useId();
  const tab = TABS.find((t) => t.id === active) ?? TABS[0];

  useEffect(() => {
    if (copied === "idle") return;
    const t = window.setTimeout(() => setCopied("idle"), 1600);
    return () => window.clearTimeout(t);
  }, [copied]);

  const copy = () => {
    setCopied("copied");
    navigator.clipboard?.writeText(tab.code).catch(() => setCopied("failed"));
  };

  return (
    <div className={["min-w-0 border border-line-strong bg-surface text-left", className].filter(Boolean).join(" ")}>
      <div className="flex items-center justify-between gap-2 border-b border-line px-1.5 py-2 sm:gap-3 sm:px-3">
        <div className="min-w-0 overflow-x-auto">
          <SegmentedControl<TabId>
            kind="tabs"
            size="sm"
            aria-label="Quickstart"
            value={active}
            onChange={(v) => {
              setActive(v);
              setCopied("idle");
            }}
            options={TABS.map((t) => ({ value: t.id, label: t.label, controls: `${uid}-${t.id}` }))}
          />
        </div>
        <button
          type="button"
          onClick={copy}
          className="flex h-8 min-w-8 shrink-0 items-center justify-center gap-1.5 border border-line-strong px-2 text-[12px] sm:px-2.5 text-ink-2 transition-colors duration-150 hover:bg-tray hover:text-ink active:scale-[0.97]"
          aria-label={`Copy the ${tab.label} ${tab.lang === "python" ? "code" : "commands"}`}
        >
          {copied === "copied" ? <Check size={14} weight="bold" aria-hidden /> : <Copy size={14} aria-hidden />}
          <span aria-live="polite" className="sr-only sm:not-sr-only">{copied === "copied" ? "Copied" : copied === "failed" ? "Copy failed" : "Copy"}</span>
        </button>
      </div>
      <div id={`${uid}-${tab.id}`} role="tabpanel" aria-label={tab.label}>
        <pre className="m-0 whitespace-pre-wrap bg-tray px-4 py-3 font-mono text-[12.5px] leading-5 text-ink [overflow-wrap:anywhere]">
          <code>
            {tab.code.split("\n").map((line, i) => (
              <span key={i} className={tab.lang === "bash" ? "block pl-[2ch] [text-indent:-2ch]" : "block"}>
                {tab.lang === "bash" && (
                  <span className="select-none text-faint" aria-hidden="true">
                    ${" "}
                  </span>
                )}
                {line}
              </span>
            ))}
          </code>
        </pre>
        <p className="border-t border-line px-4 py-2.5 text-[12.5px] leading-5 text-muted">{tab.note}</p>
      </div>
    </div>
  );
}
