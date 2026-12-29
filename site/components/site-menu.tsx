"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { List, X } from "@phosphor-icons/react/dist/ssr";

type Item = { href: string; label: string };

/**
 * The links of the top bar on a phone, where they don't fit in the bar. Closes on Escape, on a tap
 * outside, on a chosen link, and when Tab leaves it.
 */
export function SiteMenu({ items }: { items: Item[] }) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const Icon = open ? X : List;

  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div
      ref={root}
      className="md:hidden"
      // Without a relatedTarget the focus went nowhere, such as a tap on this button in Safari
      onBlur={(e) => {
        if (e.relatedTarget && !root.current?.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={button}
        type="button"
        onClick={() => setOpen(!open)}
        aria-label="Menu"
        aria-expanded={open}
        aria-controls="site-menu"
        className="grid size-10 place-items-center border border-line-strong text-muted transition-colors duration-150 hover:bg-tray hover:text-ink active:scale-[0.97]"
      >
        <Icon size={18} aria-hidden />
      </button>
      <ul
        id="site-menu"
        hidden={!open}
        // Starts below the line of the bar, and the clip keeps its shadow off the bar
        className="absolute inset-x-0 top-[calc(100%+1px)] [clip-path:inset(0_0_-48px)] max-h-[calc(100dvh-61px)] overflow-y-auto border-b border-line bg-page py-2 shadow-card"
      >
        {items.map((l) => (
          <li key={l.href}>
            <Link
              href={l.href}
              onClick={() => setOpen(false)}
              className="flex h-12 items-center px-4 text-[16px] text-ink-2 transition-colors duration-150 hover:bg-tray hover:text-ink -outline-offset-2! sm:px-10"
            >
              {l.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
