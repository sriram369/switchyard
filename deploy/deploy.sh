#!/usr/bin/env bash
# Deploy the gateway or the site from a clean export of the committed tree.
#
#   deploy/deploy.sh gateway [--prod]
#   deploy/deploy.sh site [--prod]
#
# Never deploys the working directory: a CLI upload ignores .gitignore, so a local .env or cache
# could be published. `git archive HEAD` contains only committed files.
#
# `vercel build` runs locally first as a gate, so a broken build stops here instead of becoming
# a failed deployment. The deployment itself is then built by Vercel on Linux. Uploading the
# local build (--prebuilt) is not an option on a Mac: it vendors macOS wheels (aiohttp,
# pydantic-core, uvloop ...) that cannot load in Vercel's Linux runtime, which crashed the first
# gateway deployment with FUNCTION_INVOCATION_FAILED.
set -euo pipefail

target=${1:?usage: deploy/deploy.sh gateway|site [--prod]}
prod=${2:-}
case "$target" in
  gateway) project=switchyard-gateway ;;
  site) project=switchyard-llm ;;
  *) echo "unknown target: $target" >&2; exit 2 ;;
esac

root=$(git rev-parse --show-toplevel)
if [ -n "$(git -C "$root" status --porcelain)" ]; then
  echo "note: uncommitted changes are NOT deployed; deploying $(git -C "$root" rev-parse --short HEAD)" >&2
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git -C "$root" archive HEAD | tar -x -C "$work"
cd "$work"
# The root vercel.json configures the gateway (function, rewrites, no static output). The CLI
# applies the vercel.json it finds in the upload root to whichever project it deploys, so the
# site (Root Directory site/, framework Next.js) must not see it.
[ "$target" = site ] && rm vercel.json

environment=preview
[ "$prod" = "--prod" ] && environment=production
vercel link --yes --project "$project" >/dev/null
vercel pull --yes --environment="$environment" >/dev/null
vercel build ${prod:+--prod} >build.log 2>&1 || { tail -40 build.log; echo "local build failed; nothing deployed" >&2; exit 1; }
rm -rf .vercel/output build.log
vercel deploy ${prod:+--prod}
