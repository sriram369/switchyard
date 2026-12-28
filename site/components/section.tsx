import type { ReactNode } from "react";
import { ArrowUpRight } from "@phosphor-icons/react/dist/ssr";
import { gutter } from "@/components/frame";

/** `page` makes it the main heading of the page. Every page has exactly one. */
export function SectionTitle({
  id,
  children,
  lead,
  rest,
  page = false,
}: {
  id: string;
  children: ReactNode;
  lead?: ReactNode;
  rest?: ReactNode;
  page?: boolean;
}) {
  const Heading = page ? "h1" : "h2";
  return (
    <div className="max-w-[640px]">
      <Heading
        id={id}
        className="font-serif text-[28px] font-normal leading-[1.15] tracking-[-0.02em] text-ink sm:text-[34px]"
      >
        {children}
      </Heading>
      {(lead || rest) && (
        <p className="mt-3 text-[15px] leading-6 text-ink">
          {lead} {rest && <span className="text-muted">{rest}</span>}
        </p>
      )}
    </div>
  );
}

export function Section({ id, children, className = "" }: { id?: string; children: ReactNode; className?: string }) {
  return (
    <section id={id} aria-labelledby={id ? `${id}-title` : undefined} className={`border-t border-line py-16 sm:py-24 ${gutter} ${className}`}>
      {children}
    </section>
  );
}

export function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} className="inline-flex items-center gap-1 text-[14px] text-ink underline decoration-line-strong underline-offset-4 hover:decoration-ink">
      {children}
      <ArrowUpRight size={12} className="text-muted" aria-hidden />
    </a>
  );
}
