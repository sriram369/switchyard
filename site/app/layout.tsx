import type { Metadata, Viewport } from "next";
import localFont from "next/font/local";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import "./globals.css";

// Self-hosted from npm, so the build never waits on a font CDN.
const serif = localFont({
  src: "../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-latin-wght-normal.woff2",
  variable: "--font-serif-display",
  weight: "200 900",
  display: "swap",
});

export const metadata: Metadata = {
  metadataBase: new URL("https://switchyard.vercel.app"),
  title: {
    default: "Switchyard - an OpenAI-compatible LLM gateway",
    template: "%s - Switchyard",
  },
  description:
    "One endpoint in front of every model: routing, an exact cache, retries and failover behind circuit breakers, and the real cost of every call per client and feature.",
  openGraph: {
    title: "Switchyard",
    description: "An OpenAI-compatible LLM gateway: routing, exact cache, failover, circuit breakers and cost per client.",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f5f6f7" },
    { media: "(prefers-color-scheme: dark)", color: "#08090b" },
  ],
};

// Runs before first paint: saved choice wins, otherwise the OS setting, and it keeps following
// the OS until the visitor picks a theme.
const themeScript = `(function(){try{var d=document.documentElement,k="sy-theme",m=matchMedia("(prefers-color-scheme: dark)");function a(){var s=null;try{s=localStorage.getItem(k)}catch(e){}d.dataset.theme=s==="light"||s==="dark"?s:m.matches?"dark":"light"}a();m.addEventListener("change",a)}catch(e){}})();`;

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      className={`${GeistSans.variable} ${GeistMono.variable} ${serif.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
