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
  metadataBase: new URL("https://switchyard-llm.vercel.app"),
  title: {
    default: "Switchyard - when one AI model fails, your app still answers",
    template: "%s - Switchyard",
  },
  description:
    "A small server that sits between your app and AI models such as Claude and GPT. If one model fails, it asks another, and it records what every answer cost.",
  openGraph: {
    title: "Switchyard",
    description: "When one AI model fails, your app still answers. A small open source server between your app and the AI models.",
    type: "website",
  },
  twitter: { card: "summary_large_image" },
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
