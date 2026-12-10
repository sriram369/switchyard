import type { NextConfig } from "next";

// Fully static marketing site. Benchmark numbers are read from ../bench/results at build time.
const nextConfig: NextConfig = {
  // Agent docs are copied from ../docs by scripts/sync-agent-docs.mjs; serve them as text.
  async headers() {
    return [
      { source: "/agents.md", headers: [{ key: "Content-Type", value: "text/markdown; charset=utf-8" }] },
      { source: "/llms.txt", headers: [{ key: "Content-Type", value: "text/plain; charset=utf-8" }] },
    ];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
