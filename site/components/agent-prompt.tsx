"use client";

import { useEffect, useState } from "react";
import { Check, Copy } from "@phosphor-icons/react/dist/ssr";
import { Breakable } from "@/components/breakable";

/*
 * "For your agent": one prompt a visitor pastes into Claude Code, Cursor or Codex. The wording is
 * the same for every agent, so there is one prompt and no per-agent tabs.
 * It always prints the public address, so it is right in the server's HTML and in a local build too.
 */

export function AgentPrompt({ site, className }: { site: string; className?: string }) {
  const prompt = `Set up Switchyard in this project: read ${site}/agents.md and follow it step by step.`;
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (state === "idle") return;
    const t = window.setTimeout(() => setState("idle"), 1600);
    return () => window.clearTimeout(t);
  }, [state]);

  const copy = () => {
    setState("copied");
    navigator.clipboard?.writeText(prompt).catch(() => setState("failed"));
  };

  return (
    <div className={["border border-line-strong bg-surface", className].filter(Boolean).join(" ")}>
      <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2">
        <h3 className="text-[13px] font-medium text-ink">Or ask your AI coding tool</h3>
        <button
          type="button"
          onClick={copy}
          className="flex h-8 shrink-0 items-center whitespace-nowrap gap-1.5 border border-line-strong px-2.5 text-[12px] text-ink-2 transition-colors duration-150 hover:bg-tray hover:text-ink active:scale-[0.97]"
          aria-label="Copy the setup prompt for your coding agent"
        >
          {state === "copied" ? <Check size={14} weight="bold" aria-hidden /> : <Copy size={14} aria-hidden />}
          <span aria-live="polite">{state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy prompt"}</span>
        </button>
      </div>
      <p className="px-4 pt-3 font-mono text-[12.5px] leading-5 text-ink [overflow-wrap:anywhere]">
        <span className="select-none text-faint" aria-hidden="true">
          &gt;{" "}
        </span>
        <Breakable text={prompt} />
      </p>
      <p className="px-4 pb-3 pt-2 text-[12.5px] leading-5 text-muted">
        Works in Claude Code, Cursor or Codex. The agent installs the gateway, writes a config, points your OpenAI
        client at it and verifies it with a real request.
      </p>
    </div>
  );
}
