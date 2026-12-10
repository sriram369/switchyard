import type { ReactNode } from "react";
import { Dither } from "@/components/dither";

/** A full-width dither panel with one real UI card floating on it, then a short heading and two sentences. */
export function FeatureBlock({
  id,
  seed,
  card,
  title,
  lead,
  rest,
}: {
  id: string;
  seed: number;
  card: ReactNode;
  title: string;
  lead: string;
  rest: string;
}) {
  return (
    <section aria-labelledby={`${id}-title`} className="mt-16 first:mt-0 sm:mt-24">
      <div className="relative isolate overflow-hidden border border-line">
        <div className="absolute inset-0 -z-10">
          <Dither seed={seed} />
        </div>
        <div className="flex min-h-[380px] items-center justify-center px-6 py-14 sm:min-h-[460px] sm:px-14 sm:py-16">
          {card}
        </div>
      </div>
      <h3 id={`${id}-title`} className="mt-6 text-[21px] font-medium leading-7 tracking-[-0.03em] text-ink sm:text-[24px] sm:leading-8">
        {title}
      </h3>
      <p className="mt-2 max-w-[68ch] text-[15px] leading-6 text-ink">
        {lead} <span className="text-muted">{rest}</span>
      </p>
    </section>
  );
}
