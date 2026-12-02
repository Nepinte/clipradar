// GET /api/state            -> who is live + insights
// GET /api/state?clips=1    -> also the newest clips (AI score, title, post status, views)
// Runs on Cloudflare Pages, behind your Cloudflare Access login. Needs an R2 binding named BUCKET.
export async function onRequestGet({ env, request }) {
  const B = env.BUCKET;
  if (!B) return Response.json({ error: "R2 bucket binding BUCKET is missing" }, { status: 500 });
  const getJson = async (key) => {
    const o = await B.get(key);
    return o ? o.json() : null;
  };
  const wantClips = new URL(request.url).searchParams.get("clips") === "1";
  const [status, insights, videos, jobList] = await Promise.all([
    getJson("state/status.json"), getJson("state/insights.json"), getJson("state/videos.json"),
    B.list({ prefix: "jobs/", limit: 20 })]);
  const jobs = (await Promise.all(jobList.objects.map((o) => getJson(o.key)))).filter(Boolean);
  let clips;
  if (wantClips) {
    const list = await B.list({ prefix: "meta/", limit: 120 });
    clips = (await Promise.all(list.objects.map((o) => getJson(o.key)))).filter(Boolean);
  }
  return Response.json(
    { mode: "private", status: status || { streamers: {} }, insights, clips, jobs,
      trending: videos ? { last_run: videos.last_trending_run || null } : null },
    { headers: { "cache-control": "no-store" } }
  );
}
