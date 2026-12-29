import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowUpRight, GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { SiteMenu } from "@/components/site-menu";
import { ThemeToggle } from "@/components/theme-toggle";
import { CLAIMBENCH, GITHUB, blob, exists } from "@/lib/data";

/** Every page: the top bar, the page and the footer, across the whole window. */
export function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-[100dvh] overflow-x-clip bg-page">
      <Nav />
      <main id="main">{children}</main>
      <Footer />
    </div>
  );
}

/** Up to 1200px of content */
export const wide = "mx-auto max-w-[1280px] px-4 sm:px-10";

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
  { href: "/lessons", label: "What broke" },
];

function Nav() {
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-page/85 backdrop-blur-md">
      <a
        href="#main"
        className="absolute left-2 top-2 -translate-y-20 bg-accent-fill px-3 py-2 text-sm text-white focus:translate-y-0"
      >
        Skip to content
      </a>
      <nav aria-label="Main" className={`flex h-[60px] items-center justify-between gap-4 ${wide}`}>
        <Wordmark />
        <div className="flex items-center gap-2">
          <ul className="mr-2 hidden items-center gap-4 text-[14px] text-muted md:flex lg:mr-3 lg:gap-6">
            {PAGES.map((l) => (
              <li key={l.href}>
                <Link href={l.href} className="whitespace-nowrap transition-colors duration-150 hover:text-ink">
                  {l.label}
                </Link>
              </li>
            ))}
          </ul>
          <Link
            href="/start"
            className="flex h-10 items-center whitespace-nowrap bg-ink px-4 text-[14px] font-medium text-page transition-[background-color,scale] duration-150 hover:bg-ink-2 active:scale-[0.98]"
          >
            Run it
          </Link>
          <ThemeToggle />
          <a
            href={GITHUB}
            className="hidden size-10 place-items-center border border-line-strong text-muted transition-colors duration-150 hover:bg-tray hover:text-ink md:grid"
            aria-label="Switchyard on GitHub"
          >
            <GithubLogo size={18} aria-hidden />
          </a>
          <SiteMenu items={[...PAGES, { href: GITHUB, label: "GitHub" }]} />
        </div>
      </nav>
    </header>
  );
}

function Footer() {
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
      <div className={`grid gap-8 py-10 sm:grid-cols-[1fr_auto_auto_auto] sm:gap-14 ${wide}`}>
        <div className="max-w-[260px]">
          <Wordmark />
          <p className="mt-3 text-[13px] leading-5 text-muted">
            A small server between your app and the AI models. Open source under the MIT license.
          </p>
        </div>
        <div>
          <h2 className="text-[13px] font-medium leading-5 text-muted">Pages</h2>
          <ul className="mt-3 space-y-2 text-[14px]">
            {[{ href: "/start", label: "Run it" }, ...PAGES, { href: "/claim-check", label: "Claim check" }, { href: "/story", label: "From v1 to v2" }].map((l) => (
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
