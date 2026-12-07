#!/usr/bin/env bash
# Build the pages for regulatoryontology.com from the canonical store: a home page and one page per part. No network.
# Usage: deploy/cloudflare/build.sh [workdir]   (default: var/all)
# The pages may be indexed by search engines (the owner asked on 2026-12-07). To go back: drop the two flags below
# and --indexable from pack.py, and set INDEXABLE to "false" in wrangler.jsonc.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
workdir="${1:-var/all}"
cd "$root"
rm -rf var/site && mkdir -p var/site
PYTHONPATH=src python -m regkg --workdir "$workdir" build-site --out var/site/pages \
  --indexable --base-url https://regulatoryontology.com > var/site/build.json
python "$here/pack.py" var/site/pages var/site/upload --indexable
