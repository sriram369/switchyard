import type { ReactNode } from "react";
import { ArrowUpRight } from "@phosphor-icons/react/dist/ssr";
import { wide } from "@/components/frame";
import { h1, h2, link } from "@/components/type";

/** The top of every page except the homepage: one headline and one or two sentences. */
export function PageHead({ title, children }: { title: string; children: ReactNode }) {
  return (
    <header className={`pb-14 pt-9 sm:pb-20 sm:pt-12 ${wide}`}>
      <h1 className={h1}>{title}</h1>
      <p className="mt-5 max-w-[56ch] text-pretty text-[18px] leading-7 text-ink-2 sm:text-[20px] sm:leading-[30px]">{children}</p>
    </header>
  );
}

/** `band` puts the section on a grey band across the whole window. */
export function Section({ id, title, band, children }: { id: string; title?: string; band?: boolean; children: ReactNode }) {
  return (
    <section id={id} aria-labelledby={title ? `${id}-title` : undefined} className={band ? "bg-tray" : undefined}>
      <div className={`${band ? "py-20 sm:py-24" : "pb-20 sm:pb-28"} ${wide}`}>
        {title && (
          <h2 id={`${id}-title`} className={h2}>
            {title}
          </h2>
        )}
        {children}
      </div>
    </section>
  );
}

export function ExtLink({ href, children }: { href: string; children: string }) {
  const last = children.lastIndexOf(" ") + 1;
  return (
    <a href={href} className={`text-[16px] ${link}`}>
      {children.slice(0, last)}
      {/* The arrow stays with the last word when the link wraps */}
      <span className="whitespace-nowrap">
        {children.slice(last)}
        <ArrowUpRight size={13} className="ml-1 inline text-muted" aria-hidden />
      </span>
    </a>
  );
}
