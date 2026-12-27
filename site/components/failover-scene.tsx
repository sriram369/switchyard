import type { ReactNode } from "react";
import { Check, X } from "@phosphor-icons/react/dist/ssr";
import { Dither } from "@/components/dither";

/*
 * The hero picture: one question, the main model fails, and what the customer sees with and
 * without Switchyard. An illustration, labelled as an example; measured numbers sit below it.
 */

function Wire({ live, grow }: { live?: boolean; grow?: boolean }) {
  // The svg is absolute so its default 150px height never stretches the lane.
  return (
    <div className={`relative mx-auto w-0.5 ${grow ? "min-h-3.5 flex-1 sm:min-h-5" : "h-3.5 shrink-0 sm:h-5"}`} aria-hidden>
      <svg className="absolute inset-0 h-full w-full">
        <line x1="1" y1="0" x2="1" y2="100%" className="stroke-line-strong" strokeWidth={1} />
        {live && <line x1="1" y1="0" x2="1" y2="100%" className="stroke-accent sy-wire-live" strokeWidth={2} />}
      </svg>
    </div>
  );
}

function Model({ name, status, ok }: { name: string; status: string; ok?: boolean }) {
  const Icon = ok ? Check : X;
  return (
    <div
      className={`flex flex-col gap-x-3 border bg-surface px-3 py-2 sm:flex-row sm:items-center sm:justify-between ${
        ok ? "border-line-strong" : "border-dashed border-line-strong"
      }`}
    >
      <span className={`text-[13px] leading-5 sm:text-[14px] ${ok ? "text-ink" : "text-muted"}`}>{name}</span>
      <span className={`flex items-center gap-1 text-[12px] leading-5 sm:text-[13px] ${ok ? "text-good" : "text-bad"}`}>
        <Icon size={12} weight="bold" aria-hidden />
        {status}
      </span>
    </div>
  );
}

function Lane({ title, children, strong }: { title: string; children: ReactNode; strong?: boolean }) {
  return (
    <div className="flex min-w-0 flex-col px-2.5 pb-3 pt-2.5 sm:px-5 sm:pb-5 sm:pt-4">
      <p className={`mb-2.5 text-[13px] leading-5 sm:text-[14px] ${strong ? "font-medium text-accent-ink" : "text-muted"}`}>{title}</p>
      {children}
    </div>
  );
}

function Seen({ children, ok }: { children: ReactNode; ok?: boolean }) {
  return (
    <div className={`border px-3 py-2 sm:py-2.5 ${ok ? "border-ink bg-surface" : "border-line-strong bg-tray"}`}>
      <p className="text-[12px] leading-5 text-muted">The customer sees</p>
      <p className={`text-[13.5px] leading-5 sm:text-[15px] sm:leading-6 ${ok ? "text-ink" : "text-bad"}`}>{children}</p>
    </div>
  );
}

export function FailoverScene() {
  return (
    <figure className="relative isolate m-0 overflow-hidden border border-line">
      <div className="absolute inset-0 -z-10">
        <Dither seed={23} />
      </div>
      <div className="p-2.5 sm:px-12 sm:py-7">
        <div className="border border-line bg-surface shadow-card">
          <div className="flex items-baseline justify-between gap-3 border-b border-line px-3 py-2 sm:px-5 sm:py-3">
            <p className="text-[14px] leading-5 text-ink sm:text-[16px] sm:leading-6">
              <span className="text-muted">A customer asks:</span> Where is my refund?
            </p>
            <figcaption className="shrink-0 text-[12px] text-muted">Example</figcaption>
          </div>
          <div className="grid grid-cols-2 divide-x divide-line">
            <Lane title="Without Switchyard">
              <Model name="Main AI model" status="overloaded" />
              <Wire grow />
              <Seen>Sorry, something went wrong.</Seen>
            </Lane>
            <Lane title="With Switchyard" strong>
              <Model name="Main AI model" status="overloaded" />
              <Wire live />
              <Model name="Backup AI model" status="answers" ok />
              <Wire live />
              <Seen ok>Your refund was sent on Tuesday.</Seen>
            </Lane>
          </div>
        </div>
      </div>
    </figure>
  );
}
