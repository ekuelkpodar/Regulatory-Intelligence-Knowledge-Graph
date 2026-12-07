// Serves the canonical explorer: a home page and one page per part, each stored as a gzip file in a KV namespace.
// GET and HEAD only, nothing written, nothing fetched from elsewhere. Every response asks not to be indexed.
const COMMON = {
  "X-Robots-Tag": "noindex, nofollow",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const PART_PAGE = /^\/part\/[a-z0-9]+(?:-[a-z0-9]+)*\.html$/;

function plain(status, text, extra) {
  return new Response(text, { status, headers: { ...COMMON, "Content-Type": "text/plain; charset=utf-8", ...extra } });
}

// The only names ever looked up: the home page, or a part's page by its plain file name.
export function keyFor(pathname) {
  if (pathname === "/" || pathname === "/index.html") return "index.html.gz";
  return PART_PAGE.test(pathname) ? pathname.slice(1) + ".gz" : null;
}

export default {
  async fetch(request, env) {
    if (request.method !== "GET" && request.method !== "HEAD") return plain(405, "Method not allowed\n", { Allow: "GET, HEAD" });
    const url = new URL(request.url);
    if (url.pathname === "/robots.txt") return plain(200, "User-agent: *\nAllow: /\n");   // crawlers may fetch, and are told noindex
    const key = keyFor(url.pathname);
    const page = key && await env.PAGES.get(key, { type: "stream", cacheTtl: 300 });
    if (!page) return plain(404, "Not found\n");
    const headers = { ...COMMON, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=300", Vary: "Accept-Encoding" };
    if (request.method === "HEAD") { await page.cancel(); return new Response(null, { headers }); }
    if (/\bgzip\b/.test(request.headers.get("Accept-Encoding") || ""))
      return new Response(page, { headers: { ...headers, "Content-Encoding": "gzip" }, encodeBody: "manual" });
    return new Response(page.pipeThrough(new DecompressionStream("gzip")), { headers });
  },
};
