# Deployment: regulatoryontology.com

The canonical explorer is published at `regulatoryontology.com` by one Cloudflare Worker (`regulatory-ontology`). The owner asked for this on 2026-12-05 and chose: the canonical explorer, public, not indexed. On 2026-12-07 the owner asked for it to be indexable by search engines. Later the same day the owner asked for every part in the industry catalog to be loaded, which made one page too large; the site is now a home page and one page per part.

**State on 2026-12-06:** the several-page site is live with all 168 parts of the catalog (169 pages, 525 MB of pages, about 60 MB compressed; the largest page, 40 CFR part 60, is 63 MB and 12 MB compressed). `var/site/build.json` of the last build says what a publish held. **Since 2026-12-18** it holds 189 parts (191 stored objects: 189 part pages, the home page and the sitemap; about 111 MB compressed). **Since 2026-12-28** the pages carry the React script (ADR 0026; about 122 MB compressed).

Cloudflare's own analytics script is added to pages by the zone and is blocked by each page's content policy (a console message, nothing else). Turning it off is a zone setting, left to the owner.

## What is served

- `/` — the home page `build-site` writes: counts, the list of parts, every section's citation and heading, and the Industries view. It holds no provision text.
- `/part/<name>.html` — one page per CFR part (for example `/part/us-cfr-t21-pt820.html`): that part as observed, with every observed version of each section. It is the one-page explorer holding a single part.
- `/robots.txt` — allows fetching and names the sitemap.
- `/sitemap.xml` — the address of every page.
- Anything else is 404; any method but GET and HEAD is 405.

**Search engines.** The site may be indexed: every page carries `<meta name="robots" content="index, follow">`, a title naming its part and a description that says it is a research prototype, not legal advice and not reviewed. The switch is in three places that must agree: `build-site --indexable --base-url …` and `pack.py --indexable` (both in `build.sh`), and `INDEXABLE` in `wrangler.jsonc`. To close the site to search engines again, remove the flags, set `INDEXABLE` to `"false"`, build and publish: every response then has `X-Robots-Tag: noindex, nofollow` and every page the `noindex` tag, and the sitemap is gone. Pages already indexed drop out only as crawlers return.

Each page carries the standing notice (research prototype, not legal advice, observation dates are not effective dates). Unreviewed candidates are not on any page, only their count. Pages link to each other with plain relative links and load nothing. Nothing is written or logged by our code, and nothing is fetched. There is no API behind it.

## How to deploy

```sh
deploy/cloudflare/build.sh            # writes var/site (git-ignored) from var/all; no network
deploy/cloudflare/publish.sh          # uploads the pages, deletes pages no longer built, deploys the Worker
```

`publish.sh` needs `CLOUDFLARE_ACCOUNT_ID` and a Cloudflare API token with the "Edit Cloudflare Workers" permissions (which include Workers KV). In a Claude Code cloud session the token is a network secret for `api.cloudflare.com` on the repository's environment; give Wrangler a placeholder `CLOUDFLARE_API_TOKEN` there. Never put a token in this repository.

The pages are stored gzipped in the KV namespace `regulatory-ontology-pages` and the Worker (`worker.js`) reads them from there. `pack.py` prepares the upload and refuses a page without its `noindex` tag, any file that is not a page, and a page over 25 MB compressed (one stored value). Workers static assets were tried first and are not used: their upload needs a second, short-lived token that a credential proxy overwrites.

Pages are replaced one at a time, so for the minute an upload takes a reader can see a new page beside an old one.

## Taking it down

`npx wrangler@4 delete --name regulatory-ontology` removes the Worker and its domain attachment; `npx wrangler@4 kv namespace delete --namespace-id 7de92395f973481899f6bf875a068167` removes the stored pages. Or, in the dashboard: Workers & Pages → regulatory-ontology → Settings → Delete, and Storage & Databases → KV.

## Limits

- The site is a copy made at deploy time. It does not update when the store changes: build and publish again.
- Being indexable does not mean being indexed: that is up to each search engine. The text reaches the page through its script, so a crawler that does not run scripts sees a title, a description and a notice only, and the largest pages (up to 63 MB) may be read in part or not at all. Nothing was submitted to any search engine's console; that needs the owner's account.
- Nothing on the site is reviewed. Do not describe it as a compliance source.
- Search on the home page looks at citations and headings only. The text of a part is searched on that part's page; there is no search across the text of all parts.
- The free plan allows 1,000 KV writes and 100,000 reads a day. A publish writes one value per page.
- `www.regulatoryontology.com` is not set up, and plain `http://` is not redirected by this Worker (that is the zone's "Always Use HTTPS" setting).
- No browser test runs against the live site; the same pages are tested from files by `tests/browser/` and `tests/unit/test_site.py`.
