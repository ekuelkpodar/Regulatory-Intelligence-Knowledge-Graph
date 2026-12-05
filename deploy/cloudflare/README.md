# Deployment: regulatoryontology.com

The canonical explorer page is published at `regulatoryontology.com` as one Cloudflare Worker (`regulatory-ontology`). The owner asked for this on 2026-12-05 and chose: the canonical explorer, public, not indexed.

## What is served

- `/` — the page `build-explorer` writes for the store in `var/all`: 14 CFR parts as observed, version history, the Industries view. It carries the standing notice (research prototype, not legal advice, observation dates are not effective dates). Unreviewed candidates are not on the page, only their count.
- `/robots.txt` — allows fetching, so that crawlers see the `noindex`.
- Anything else is 404; any method but GET and HEAD is 405.
- Every response has `X-Robots-Tag: noindex, nofollow`; the page also has the tag itself.

Nothing is stored, logged by our code, or fetched. There is no API behind it.

## How to deploy

```sh
deploy/cloudflare/build.sh            # writes var/site (git-ignored) from var/all; no network
cd deploy/cloudflare
CLOUDFLARE_ACCOUNT_ID=<account id> npx wrangler@4 deploy
```

It needs a Cloudflare API token with the "Edit Cloudflare Workers" permissions for the zone. In a Claude Code cloud session the token is a network secret for `api.cloudflare.com` on the repository's environment; give Wrangler a placeholder `CLOUDFLARE_API_TOKEN` there. Never put a token in this repository.

The page travels inside the Worker as a gzip file (about 1.7 MB; the free plan allows 3 MB). Workers static assets were tried first and are not used: their upload needs a second, short-lived token that a credential proxy overwrites.

## Taking it down

`npx wrangler@4 delete --name regulatory-ontology` removes the Worker and its domain attachment. Or, in the dashboard: Workers & Pages → regulatory-ontology → Settings → Delete.

## Limits

- The site is a copy made at deploy time. It does not update when the store changes: build and deploy again.
- "Not indexed" is a request to crawlers, not access control. Anyone with the address can read the page.
- Nothing on the page is reviewed. Do not describe the site as a compliance source.
- `www.regulatoryontology.com` is not set up, and plain `http://` is not redirected by this Worker (that is the zone's "Always Use HTTPS" setting).
- No browser test runs against the live site; the same page is tested from a file by `tests/browser/`.
