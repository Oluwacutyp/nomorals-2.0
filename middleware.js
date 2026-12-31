/* Devon web — Vercel proxy rewrite.
 *
 * The browser calls this same site under /api/... (Settings -> Vercel
 * proxy) and this edge middleware rewrites it to Devon's API, so no
 * CORS is needed and the browser never needs the API address.
 *
 * The destination is operator configuration, never user input and
 * never baked into the repo: set DEVON_API_ORIGIN on the Vercel
 * project (e.g. https://her-api-host:8731, an optional path prefix
 * is kept) and redeploy. Unset or invalid, /api/... answers an
 * honest 503 JSON naming the missing setting instead of the old
 * dead door (proxy radio shipped with no rewrite behind it).
 */

export const config = { matcher: "/api/:path*" };

function notConfigured(detail) {
  return new Response(
    JSON.stringify({ ok: false, error: "proxy_not_configured", detail: detail }),
    { status: 503, headers: { "Content-Type": "application/json" } }
  );
}

export default function middleware(request) {
  var raw = (process.env.DEVON_API_ORIGIN || "").trim().replace(/\/+$/, "");
  if (!raw) {
    return notConfigured(
      "Vercel proxy is not configured: set DEVON_API_ORIGIN on the " +
      "Vercel project and redeploy, or use Direct mode in Settings."
    );
  }
  var upstream;
  try {
    upstream = new URL(raw);
  } catch (e) {
    upstream = null;
  }
  if (!upstream || (upstream.protocol !== "https:" && upstream.protocol !== "http:") ||
      upstream.username || upstream.password || upstream.search || upstream.hash) {
    return notConfigured(
      "DEVON_API_ORIGIN is not a plain http(s) origin; fix it on the " +
      "Vercel project and redeploy, or use Direct mode in Settings."
    );
  }
  var url = new URL(request.url);
  var rest = url.pathname.replace(/^\/api(?=\/|$)/, "") || "/";
  var prefix = upstream.pathname.replace(/\/+$/, "");
  var dest = new URL(upstream.origin + prefix + rest);
  dest.search = url.search;
  return new Response(null, {
    headers: { "x-middleware-rewrite": dest.toString() },
  });
}
