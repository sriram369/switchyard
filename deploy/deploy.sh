#!/usr/bin/env bash
# Deploy the gateway or the site from a clean export of the committed tree.
#
#   deploy/deploy.sh gateway [--prod]
#   deploy/deploy.sh site [--prod]
#
# Never deploys the working directory: a CLI upload ignores .gitignore, so a local .env or cache
# could be published. `git archive HEAD` contains only committed files. Each deploy is built with
# `vercel build` locally first, and only the prebuilt output is uploaded, so a broken build never
# reaches Vercel.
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

environment=preview
[ "$prod" = "--prod" ] && environment=production
vercel link --yes --project "$project" >/dev/null
vercel pull --yes --environment="$environment" >/dev/null
vercel build ${prod:+--prod}
vercel deploy --prebuilt ${prod:+--prod}
