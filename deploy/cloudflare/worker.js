// Serves the canonical explorer page, which is carried inside this Worker as one gzip file.
// One page, GET and HEAD only, nothing stored, nothing fetched. Every response asks not to be indexed.
import page from "./index.html.gz";

const COMMON = {
  "X-Robots-Tag": "noindex, nofollow",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};

function plain(status, text, extra) {
  return new Response(text, { status, headers: { ...COMMON, "Content-Type": "text/plain; charset=utf-8", ...extra } });
}

export default {
  async fetch(request) {
    if (request.method !== "GET" && request.method !== "HEAD") return plain(405, "Method not allowed\n", { Allow: "GET, HEAD" });
    const url = new URL(request.url);
    if (url.pathname === "/robots.txt") return plain(200, "User-agent: *\nAllow: /\n");   // crawlers may fetch, and are told noindex
    if (url.pathname !== "/" && url.pathname !== "/index.html") return plain(404, "Not found\n");
    const headers = { ...COMMON, "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=300", Vary: "Accept-Encoding" };
    const body = request.method === "HEAD" ? null : page;
    if (/\bgzip\b/.test(request.headers.get("Accept-Encoding") || ""))
      return new Response(body, { headers: { ...headers, "Content-Encoding": "gzip" }, encodeBody: "manual" });
    const stream = body && new Response(body).body.pipeThrough(new DecompressionStream("gzip"));
    return new Response(stream, { headers });
  },
};
