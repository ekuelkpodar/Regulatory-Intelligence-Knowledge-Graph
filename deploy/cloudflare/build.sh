#!/usr/bin/env bash
# Build the site directory for regulatoryontology.com from the canonical store. No network.
# Usage: deploy/cloudflare/build.sh [workdir]   (default: var/all)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
workdir="${1:-var/all}"
cd "$root"
rm -rf var/site && mkdir -p var/site
PYTHONPATH=src python -m regkg --workdir "$workdir" build-explorer --out var/site/index.html > var/site.build.json
grep -q 'name="robots" content="noindex' var/site/index.html || { echo "the page lacks its noindex tag" >&2; exit 1; }
gzip -9 -n -k var/site/index.html           # -n: no name or time in the file, so the same page gives the same bytes
rm var/site/index.html
cp "$here/worker.js" var/site/worker.js
ls -l var/site
