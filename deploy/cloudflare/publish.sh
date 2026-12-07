#!/usr/bin/env bash
# Upload what build.sh made and deploy the Worker. Needs CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID in the
# environment (never in a file here). Pages no longer in the build are deleted from the namespace afterwards.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
namespace="7de92395f973481899f6bf875a068167"
cd "$here"
export CI=true WRANGLER_SEND_METRICS=false
for file in "$root"/var/site/upload/bulk-*.json; do
  npx --yes wrangler@4 kv bulk put "$file" --namespace-id "$namespace" --remote
done
npx --yes wrangler@4 kv key list --namespace-id "$namespace" --remote > "$root/var/site/upload/remote-keys.json"
python - "$root/var/site/upload" <<'PY'
import json, sys, pathlib
up = pathlib.Path(sys.argv[1])
wanted = set(json.loads((up / "keys.json").read_text()))
stale = sorted(k["name"] for k in json.loads((up / "remote-keys.json").read_text()) if k["name"] not in wanted)
(up / "stale.json").write_text(json.dumps(stale))
print(f"{len(stale)} stored pages are no longer in the build")
PY
if [ "$(cat "$root/var/site/upload/stale.json")" != "[]" ]; then
  npx --yes wrangler@4 kv bulk delete "$root/var/site/upload/stale.json" --namespace-id "$namespace" --remote --force
fi
npx --yes wrangler@4 deploy
