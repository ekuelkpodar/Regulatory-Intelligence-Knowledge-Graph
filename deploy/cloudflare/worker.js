// Serves the canonical explorer: a home page and one page per part, each stored as a gzip file in a KV namespace.
// GET and HEAD only, nothing written, nothing fetched from elsewhere.
// Search engines: every response asks not to be indexed unless the variable INDEXABLE is "true", which the owner
// asked for on 2026-12-07. Then the header is left off and a sitemap is served.
const SAFE = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const PART_PAGE = /^\/part\/[a-z0-9]+(?:-[a-z0-9]+)*\.html$/;

// The only names ever looked up: the home page, or a part's page by its plain file name.
export function keyFor(pathname) {
  if (pathname === "/" || pathname === "/index.html") return "index.html.gz";
  return PART_PAGE.test(pathname) ? pathname.slice(1) + ".gz" : null;
}

export default {
  async fetch(request, env) {
    const indexable = env.INDEXABLE === "true";
    const COMMON = indexable ? SAFE : { ...SAFE, "X-Robots-Tag": "noindex, nofollow" };
    const plain = (status, text, extra) =>
      new Response(text, { status, headers: { ...COMMON, "Content-Type": "text/plain; charset=utf-8", ...extra } });
    if (request.method !== "GET" && request.method !== "HEAD") return plain(405, "Method not allowed\n", { Allow: "GET, HEAD" });
    const url = new URL(request.url);
    if (url.pathname === "/robots.txt")       // crawlers may fetch either way; what they may index is said per response
      return plain(200, "User-agent: *\nAllow: /\n" + (indexable ? "Sitemap: " + url.origin + "/sitemap.xml\n" : ""));
    const sitemap = indexable && url.pathname === "/sitemap.xml";
    const key = sitemap ? "sitemap.xml.gz" : keyFor(url.pathname);
    const page = key && await env.PAGES.get(key, { type: "stream", cacheTtl: 300 });
    if (!page) return plain(404, "Not found\n");
    const headers = { ...COMMON, "Content-Type": sitemap ? "application/xml; charset=utf-8" : "text/html; charset=utf-8",
      "Cache-Control": "public, max-age=300", Vary: "Accept-Encoding" };
    if (request.method === "HEAD") { await page.cancel(); return new Response(null, { headers }); }
    if (/\bgzip\b/.test(request.headers.get("Accept-Encoding") || ""))
      return new Response(page, { headers: { ...headers, "Content-Encoding": "gzip" }, encodeBody: "manual" });
    return new Response(page.pipeThrough(new DecompressionStream("gzip")), { headers });
  },
};
