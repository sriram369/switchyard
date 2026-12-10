"use client";

import { useEffect, useState } from "react";
import { Check, Copy } from "@phosphor-icons/react/dist/ssr";

/** A one-line shell command with a copy button. The icon turns to a tick on click. */
export function CopyCommand({ command, className }: { command: string; className?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (state === "idle") return;
    const t = window.setTimeout(() => setState("idle"), 1600);
    return () => window.clearTimeout(t);
  }, [state]);

  const copy = () => {
    setState("copied");
    navigator.clipboard?.writeText(command).catch(() => setState("failed"));
  };

  return (
    <div
      className={[
        "flex h-10 min-w-0 items-center border border-line-strong bg-tray font-mono text-[13px] text-ink-2",
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <span className="select-none pl-3 pr-2 text-faint" aria-hidden="true">
        $
      </span>
      <code className="min-w-0 flex-1 truncate" title={command}>
        {command}
      </code>
      <button
        type="button"
        onClick={copy}
        className="flex h-full shrink-0 items-center gap-1.5 border-l border-line-strong px-3 text-[12px] text-muted transition-colors duration-150 hover:bg-surface hover:text-ink active:scale-[0.97]"
        aria-label={`Copy command: ${command}`}
      >
        {state === "copied" ? <Check size={14} weight="bold" aria-hidden /> : <Copy size={14} aria-hidden />}
        <span aria-live="polite">{state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : "Copy"}</span>
      </button>
    </div>
  );
}
