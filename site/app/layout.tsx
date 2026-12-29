import type { Metadata, Viewport } from "next";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import "./globals.css";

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
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#0c0e11" },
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
      className={`${GeistSans.variable} ${GeistMono.variable}`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
