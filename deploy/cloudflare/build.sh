#!/usr/bin/env bash
# Build the site directory for regulatoryontology.com from the canonical store. No network.
# Usage: deploy/cloudflare/build.sh [workdir]   (default: var/all)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
workdir="${1:-var/all}"
cd "$root"
rm -rf var/site && mkdir -p var/site
PYTHONPATH=src python -m regkg --workdir "$workdir" build-explorer --out var/site/index.html > var/site.build.json
cp "$here/_headers" var/site/_headers
printf '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex"><title>Not found</title><p>Not found. <a href="/">Regulatory Intelligence Knowledge Graph</a></p>\n' > var/site/404.html
grep -q 'name="robots" content="noindex' var/site/index.html || { echo "the page lacks its noindex tag" >&2; exit 1; }
ls -l var/site
