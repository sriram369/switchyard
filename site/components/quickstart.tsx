"use client";

import { useEffect, useId, useState } from "react";
import { Check, Copy } from "@phosphor-icons/react/dist/ssr";
import { SegmentedControl } from "@/components/ui/segmented-control";

/*
 * Quickstart: three steps, each one copy block.
 * Long lines wrap inside the box so the page never scrolls sideways.
 */

type TabId = "start" | "ask" | "app";

const TABS: { id: TabId; label: string; lang: string; code: string; note: string }[] = [
  {
    id: "start",
    label: "1. Start it",
    lang: "bash",
    code: "uv tool install git+https://github.com/sriram369/switchyard\nswitchyard start",
    note: "Needs uv, a free Python tool. It asks for your OpenRouter key and keeps it in your computer's keychain. No key? Press Enter for simulated models, for free. Ctrl+C stops it.",
  },
  {
    id: "ask",
    label: "2. Ask it",
    lang: "bash",
    code: `curl -i localhost:8080/v1/chat/completions -H 'content-type: application/json' -d '{"model":"fast","temperature":0,"messages":[{"role":"user","content":"hi"}]}'`,
    note: "In a second terminal. Lines starting with x-switchyard say which model answered and the cost. Send it twice to see a saved reply. With simulated models, change hi a few times to see one fail and the backup answer.",
  },
  {
    id: "app",
    label: "3. Use it",
    lang: "python",
    code: [
      "from openai import OpenAI",
      'client = OpenAI(base_url="http://localhost:8080/v1", api_key="not-needed")',
      'client.chat.completions.create(model="fast", messages=[{"role": "user", "content": "hi"}])',
    ].join("\n"),
    note: "An app that already uses OpenAI's library changes its address, key and model name, and nothing else.",
  },
];

export function Quickstart({ className }: { className?: string }) {
  const [active, setActive] = useState<TabId>("start");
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
          aria-label={`Copy the ${tab.label.slice(3)} ${tab.lang === "python" ? "code" : "commands"}`}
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
