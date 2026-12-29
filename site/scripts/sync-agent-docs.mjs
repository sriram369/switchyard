// Copies the agent-facing docs and the v1/v2 pictures from the repo into public/ before every build, so docs/ stays the
// single source. A missing file is reported, not invented: its URL simply 404s until it exists.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const site = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repo = resolve(site, "..");
mkdirSync(resolve(site, "public"), { recursive: true });

for (const name of ["agents.md", "llms.txt"]) {
  const from = resolve(repo, "docs", name);
  if (existsSync(from)) {
    copyFileSync(from, resolve(site, "public", name));
    console.log(`sync-agent-docs: docs/${name} -> public/${name}`);
  } else {
    console.warn(`sync-agent-docs: docs/${name} not found, /${name} will not be served`);
  }
}

for (const version of ["v1", "v2"]) {
  mkdirSync(resolve(site, "public/story"), { recursive: true });
  copyFileSync(resolve(repo, "docs/images", version, "first-screen.png"), resolve(site, "public/story", `${version}.png`));
}
