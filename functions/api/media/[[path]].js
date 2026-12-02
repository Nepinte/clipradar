// GET /api/media/<clip_id>/vertical.mp4  -> streams a clip from your private R2 bucket
// Supports seeking (Range requests). Add ?dl=1 to download instead of play.
export async function onRequestGet({ env, params, request }) {
  const parts = Array.isArray(params.path) ? params.path : [params.path];
  if (parts.some((p) => p === ".." || p === "")) return new Response("Bad path", { status: 400 });
  const key = "media/" + parts.join("/");
  const hasRange = request.headers.has("range");
  const obj = await env.BUCKET.get(key, hasRange ? { range: request.headers } : undefined);
  if (!obj) return new Response("Clip not found", { status: 404 });

  const h = new Headers();
  obj.writeHttpMetadata(h);
  h.set("etag", obj.httpEtag);
  h.set("accept-ranges", "bytes");
  h.set("cache-control", "private, max-age=3600");
  if (!h.get("content-type")) h.set("content-type", "video/mp4");
  if (new URL(request.url).searchParams.get("dl") === "1") {
    h.set("content-disposition", `attachment; filename="${parts.join("_")}"`);
  }

  if (hasRange && obj.range) {
    let offset, length;
    if ("suffix" in obj.range) {
      length = obj.range.suffix;
      offset = obj.size - length;
    } else {
      offset = obj.range.offset ?? 0;
      length = obj.range.length ?? obj.size - offset;
    }
    h.set("content-range", `bytes ${offset}-${offset + length - 1}/${obj.size}`);
    h.set("content-length", String(length));
    return new Response(obj.body, { status: 206, headers: h });
  }
  h.set("content-length", String(obj.size));
  return new Response(obj.body, { headers: h });
}
