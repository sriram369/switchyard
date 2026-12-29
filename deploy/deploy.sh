#!/usr/bin/env bash
# Deploy the website from a clean export of the committed tree.
#
#   deploy/deploy.sh [--prod]
#
# Never deploys the working directory: a CLI upload ignores .gitignore, so a local .env or cache
# could be published. `git archive HEAD` contains only committed files.
#
# `vercel build` runs locally first as a gate, so a broken build stops here instead of becoming
# a failed deployment. The deployment itself is then built by Vercel.
#
# There is no gateway target: nobody's provider key serves the public (docs/adr/0007).
set -euo pipefail

prod=${1:-}
case "$prod" in
  ""|--prod) ;;
  *) echo "usage: deploy/deploy.sh [--prod]" >&2; exit 2 ;;
esac

root=$(git rev-parse --show-toplevel)
if [ -n "$(git -C "$root" status --porcelain)" ]; then
  echo "note: uncommitted changes are NOT deployed; deploying $(git -C "$root" rev-parse --short HEAD)" >&2
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git -C "$root" archive HEAD | tar -x -C "$work"
cd "$work"
# The root vercel.json configures the gateway for people who deploy their own. The CLI applies the
# vercel.json it finds in the upload root, so the site (Root Directory site/) must not see it.
rm vercel.json

environment=preview
[ "$prod" = "--prod" ] && environment=production
vercel link --yes --project switchyard-llm >/dev/null
vercel pull --yes --environment="$environment" >/dev/null
vercel build ${prod:+--prod} >build.log 2>&1 || { tail -40 build.log; echo "local build failed; nothing deployed" >&2; exit 1; }
rm -rf .vercel/output build.log
vercel deploy ${prod:+--prod}
