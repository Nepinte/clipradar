// POST /api/unlock {"key": "..."}  -> sets a signed 30-day session cookie when the key is right
// DELETE /api/unlock               -> locks the site again on this device
const DAYS = 30;
const enc = new TextEncoder();

async function hmac(secret, msg) {
  const k = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, enc.encode(msg)));
}
const hex = (b) => [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
function same(a, b) { if (a.length !== b.length) return false; let d = 0; for (let i = 0; i < a.length; i++) d |= a[i] ^ b[i]; return d === 0; }

export async function verifySession(cookieHeader, secret) {
  const m = /(?:^|;\s*)cr_session=([0-9]+)\.([0-9a-f]{64})/.exec(cookieHeader || "");
  if (!m || Number(m[1]) < Date.now()) return false;
  return same(enc.encode(hex(await hmac(secret, "session:" + m[1]))), enc.encode(m[2]));
}

export async function onRequestPost({ request, env }) {
  if (!env.SITE_KEY) return new Response("Lock not configured", { status: 404 });
  let key = "";
  try { ({ key } = await request.json()); } catch {}
  // compare HMACs so the check takes the same time whatever the input
  const ok = same(await hmac(env.SITE_KEY, "k:" + String(key || "")), await hmac(env.SITE_KEY, "k:" + env.SITE_KEY));
  if (!ok) {
    await new Promise((r) => setTimeout(r, 800));   // slow down guessing
    return new Response("Wrong key", { status: 401 });
  }
  const exp = Date.now() + DAYS * 864e5;
  const token = `${exp}.${hex(await hmac(env.SITE_KEY, "session:" + exp))}`;
  return new Response("ok", { headers: {
    "set-cookie": `cr_session=${token}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; Secure; SameSite=Lax`,
    "cache-control": "no-store" } });
}

export async function onRequestDelete() {
  return new Response("locked", { headers: { "set-cookie": "cr_session=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax" } });
}
