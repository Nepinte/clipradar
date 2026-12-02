// Server-side lock for the Cloudflare version of the site.
// Turn it on by adding an encrypted environment variable SITE_KEY in your Cloudflare Pages project.
// Without the key cookie, every page, clip and API call is refused and you are sent to the lock screen.
import { verifySession } from "./api/unlock.js";

const OPEN = new Set(["/lock.html", "/api/unlock", "/favicon.ico", "/robots.txt"]);

export async function onRequest({ request, env, next }) {
  if (!env.SITE_KEY) return next();              // lock not configured yet
  const url = new URL(request.url);
  if (OPEN.has(url.pathname)) return next();
  if (await verifySession(request.headers.get("cookie"), env.SITE_KEY)) return next();
  if (url.pathname.startsWith("/api/")) return new Response("Locked", { status: 401 });
  const back = url.pathname.replace(/^\//, "") || "index.html";
  return Response.redirect(new URL("/lock.html?next=" + encodeURIComponent(back), url).toString(), 302);
}
