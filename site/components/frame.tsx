import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowUpRight, GithubLogo } from "@phosphor-icons/react/dist/ssr";
import { ThemeToggle } from "@/components/theme-toggle";
import { CLAIMBENCH, GITHUB, blob, exists } from "@/lib/data";

/** The page: one narrow column inside a thin bordered frame. */
export function Frame({ children }: { children: ReactNode }) {
  return (
    <div className="mx-auto min-h-[100dvh] max-w-[836px] border-x border-line bg-page">
      <Nav />
      <main id="main">{children}</main>
      <Footer />
    </div>
  );
}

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

function Nav() {
  const links = [
    { href: "/#how", label: "How it works" },
    { href: "/#replays", label: "Recordings" },
    { href: "/#run", label: "Run it" },
    { href: "/#benchmarks", label: "Benchmarks" },
      ];
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-page/85 backdrop-blur-md">
      <a
        href="#main"
        className="absolute left-2 top-2 -translate-y-20 bg-accent-fill px-3 py-2 text-sm text-white focus:translate-y-0"
      >
        Skip to content
      </a>
      <nav aria-label="Main" className={`flex h-[60px] items-center justify-between gap-4 ${gutter}`}>
        <Wordmark />
        <div className="flex items-center gap-2">
          <ul className="mr-3 hidden items-center gap-6 text-[14px] text-muted md:flex">
            {links.map((l) => (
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
    <footer className={`border-t border-line py-10 ${gutter}`}>
      <div className="grid gap-8 sm:grid-cols-[1fr_auto_auto] sm:gap-16">
        <div className="max-w-[260px]">
          <Wordmark />
          <p className="mt-3 text-[13px] leading-5 text-muted">
            A small server between your app and the AI models. Open source under the MIT license.
          </p>
        </div>
        {cols.map((c) => (
          <div key={c.title}>
            <h2 className="font-mono text-[11px] uppercase tracking-[0.08em] text-faint">{c.title}</h2>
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
      <p className="mt-10 border-t border-line pt-5 text-[12px] text-faint">
        ClaimBench, a sibling project, tests whether AI agents really did what they say they did.
      </p>
    </footer>
  );
}
