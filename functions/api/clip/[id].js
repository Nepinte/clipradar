// POST /api/clip/<clip_id>  body: {"action": "approve" | "skip"}
// Approve sends a clip to the YouTube posting queue; skip removes it from posting.
// Only reachable behind your Cloudflare Access login.
export async function onRequestPost({ env, params, request }) {
  const id = String(params.id || "");
  if (!/^[\w.-]+$/.test(id)) return new Response("Bad id", { status: 400 });
  let action;
  try { ({ action } = await request.json()); } catch { return new Response("Bad body", { status: 400 }); }
  if (!["approve", "skip"].includes(action)) return new Response("Unknown action", { status: 400 });
  const key = `meta/${id}.json`;
  const obj = await env.BUCKET.get(key);
  if (!obj) return new Response("Clip not found", { status: 404 });
  const meta = await obj.json();
  const now = new Date().toISOString();
  meta.post = action === "approve"
    ? { status: "queued", approved_at: now }
    : { status: "skipped", skipped_at: now };
  await env.BUCKET.put(key, JSON.stringify(meta), { httpMetadata: { contentType: "application/json" } });
  return Response.json({ ok: true, post: meta.post });
}
