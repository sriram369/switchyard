import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowUpRight, GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { ThemeToggle } from "@/components/theme-toggle";
import { CLAIMBENCH, GITHUB, blob, exists } from "@/lib/data";

/** A page to read: one narrow column inside a thin bordered frame. */
export function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto min-h-[100dvh] max-w-[836px] border-x border-line bg-page">
      <Nav inner={gutter} />
      <main id="main">{children}</main>
      <Footer inner={gutter} />
    </div>
  );
}

/** The homepage uses the whole window. */
export function WideFrame({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-[100dvh] overflow-x-clip bg-page">
      <Nav inner={wide} />
      <main id="main">{children}</main>
      <Footer inner={wide} />
    </div>
  );
}

/** Up to 1200px of content */
export const wide = "mx-auto max-w-[1280px] px-4 sm:px-10";

/** Horizontal padding for everything inside the frame: 16px on phones, 36px from sm up */
export const gutter = "px-4 sm:px-9";

export function Wordmark() {
  return (
    <Link href="/" className="flex items-center gap-2 text-[17px] font-medium tracking-[-0.02em] text-ink">
      {/* The logo mark, same path as app/icon.svg and docs/assets/logo-*.svg */}
      <svg viewBox="4 8 24 16" className="h-4 w-6 fill-none stroke-accent" strokeWidth={3} strokeLinecap="square" aria-hidden>
        <path d="M6 22h8l6-12h6M14 22h12" />
      </svg>
      switchyard
    </Link>
  );
}

const PAGES = [
  { href: "/how-it-works", label: "How it works" },
  { href: "/models", label: "Models" },
  { href: "/benchmarks", label: "Benchmarks" },
  { href: "/claim-check", label: "Claim check" },
  { href: "/lessons", label: "What broke" },
];

function Nav({ inner }: { inner: string }) {
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-page/85 backdrop-blur-md">
      <a
        href="#main"
        className="absolute left-2 top-2 -translate-y-20 bg-accent-fill px-3 py-2 text-sm text-white focus:translate-y-0"
      >
        Skip to content
      </a>
      <nav aria-label="Main" className={`flex h-[60px] items-center justify-between gap-4 ${inner}`}>
        <Wordmark />
        <div className="flex items-center gap-2">
          <ul className="mr-3 hidden items-center gap-6 text-[14px] text-muted md:flex">
            {PAGES.map((l) => (
              <li key={l.href}>
                <Link href={l.href} className="transition-colors duration-150 hover:text-ink">
                  {l.label}
                </Link>
              </li>
            ))}
          </ul>
          <ThemeToggle />
          <a
            href={GITHUB}
            className="grid size-10 place-items-center border border-line-strong text-muted transition-colors duration-150 hover:bg-tray hover:text-ink"
            aria-label="Switchyard on GitHub"
          >
            <GithubLogo size={18} aria-hidden />
          </a>
        </div>
      </nav>
    </header>
  );
}

function Footer({ inner }: { inner: string }) {
  const cols = [
    {
      title: "Project",
      links: [
        { href: GITHUB, label: "GitHub" },
        { href: blob("DESIGN.md"), label: "Design doc" },
        { href: exists("LICENSE") ? blob("LICENSE") : blob("pyproject.toml"), label: "MIT license" },
      ],
    },
    {
      title: "Related",
      links: [{ href: CLAIMBENCH, label: "ClaimBench" }],
    },
  ];
  return (
    <footer className="border-t border-line">
      <div className={`grid gap-8 py-10 sm:grid-cols-[1fr_auto_auto_auto] sm:gap-14 ${inner}`}>
        <div className="max-w-[260px]">
          <Wordmark />
          <p className="mt-3 text-[13px] leading-5 text-muted">
            A small server between your app and the AI models. Open source under the MIT license.
          </p>
        </div>
        <div>
          <h2 className="text-[13px] font-medium leading-5 text-muted">Pages</h2>
          <ul className="mt-3 space-y-2 text-[14px]">
            {[{ href: "/start", label: "Run it" }, ...PAGES, { href: "/story", label: "From v1 to v2" }].map((l) => (
              <li key={l.href}>
                <Link href={l.href} className="text-ink-2 hover:text-ink">
                  {l.label}
                </Link>
              </li>
            ))}
          </ul>
        </div>
        {cols.map((c) => (
          <div key={c.title}>
            <h2 className="text-[13px] font-medium leading-5 text-muted">{c.title}</h2>
            <ul className="mt-3 space-y-2 text-[14px]">
              {c.links.map((l) => (
                <li key={l.label}>
                  <a href={l.href} className="inline-flex items-center gap-1 text-ink-2 hover:text-ink">
                    {l.label}
                    <ArrowUpRight size={12} className="text-faint" aria-hidden />
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </footer>
  );
}
