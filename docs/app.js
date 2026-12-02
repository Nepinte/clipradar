/* ClipRadar shared code: menu, data loading, and the building blocks every page uses. */
(() => {
const qs = new URLSearchParams(location.search);
let REPO = qs.get("repo");
if (!REPO && location.hostname.endsWith(".github.io")) {
  REPO = location.hostname.split(".")[0] + "/" + (location.pathname.split("/").filter(Boolean)[0] || location.hostname);
}
REPO = REPO || "Nepinte/clipradar";
const GH = "https://github.com/" + REPO;
const HOST = location.hostname || "localhost";

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pad = n => String(n).padStart(2, "0");
const ago = iso => { if (!iso) return ""; const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000)); return m < 1 ? "just now" : m < 60 ? m + "m ago" : m < 2880 ? Math.floor(m / 60) + "h ago" : Math.floor(m / 1440) + "d ago"; };
const clockTime = iso => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const tc = ms => { const s = Math.max(0, Math.floor(ms / 1000)); return `${pad(Math.floor(s / 3600))}:${pad(Math.floor(s % 3600 / 60))}:${pad(s % 60)}`; };
const fmtH = h => ((h % 12) || 12) + (h < 12 ? "am" : "pm");
const BARS = `<div class="bars"><div class="t">${"<i></i>".repeat(7)}</div><div class="m">${"<i></i>".repeat(7)}</div><div class="b"></div></div>`;

const D = { private: null, status: { streamers: {} }, clips: [], jobs: [], insights: null, runs: [], streamers: [], trending: null, note: "" };

/* ---------------- menu ---------------- */
const PAGES = [
  ["index.html", "Home"], ["live.html", "Live streams", "live"], ["channels.html", "YouTube channels"],
  ["trending.html", "US trending", "ok"], ["clips.html", "Clips"], ["results.html", "Results"], ["setup.html", "Setup"],
];
function menu(active) {
  const top = document.createElement("header");
  top.className = "top";
  top.innerHTML = `<div class="in">
    <a class="logo" href="index.html"><span class="eye" aria-hidden="true"></span><span class="w">ClipRadar</span></a>
    <nav class="menu" aria-label="Main">${PAGES.map(([href, label, b]) =>
      `<a href="${href}" ${href === active ? 'aria-current="page"' : ""}>${label}${b ? `<span class="badge ${b === "ok" ? "w" : ""}" data-b="${b}" hidden></span>` : ""}</a>`).join("")}</nav>
    <span class="clock" id="clock"></span><span class="botstate" id="botstate">bot <b>…</b></span>
    <button class="btn" id="lockBtn" title="Lock the site on this device">🔒 Lock</button></div>`;
  document.body.prepend(top);
  document.getElementById("lockBtn").onclick = async () => {
    try { localStorage.removeItem("cr_unlock"); } catch {}
    try { await fetch("api/unlock", { method: "DELETE" }); } catch {}
    location.replace("lock.html");
  };
  const tick = () => { const d = new Date(); document.getElementById("clock").textContent = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" }); tickTimecodes(); };
  tick(); setInterval(tick, 1000);
}
function updateMenu() {
  const live = liveList().length, rec = recordingCount(), wait = D.clips.filter(c => c.post?.status === "needs_approval").length;
  const set = (k, n) => document.querySelectorAll(`[data-b="${k}"]`).forEach(e => { e.hidden = !n; e.textContent = n; });
  set("live", live); set("ok", wait);
  const bs = document.getElementById("botstate");
  if (!bs) return;
  const running = D.jobs.filter(j => j.status === "running").length;
  bs.className = "botstate" + (rec || running ? " hot" : "");
  bs.innerHTML = !D.status.updated_at && !D.jobs.length ? "bot <b>not started</b>" : running ? `bot <b>working on ${running}</b>` : live ? "bot <b>watching</b>" : "bot <b>scanning</b>";
}

/* ---------------- data ---------------- */
async function gh(path) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/${path}`);
  if (r.status === 403 || r.status === 429) { D.note = "GitHub limit reached, some info will update in a few minutes."; throw 0; }
  if (!r.ok) throw 0;
  return r.json();
}
function mapClip(c, filesBase) {
  return { id: c.id, job: c.job, time: c.time, streamer: c.streamer, kind: c.kind || "live", origin: c.origin || (c.kind === "video" ? "channel" : "live"),
    length: c.length, why: c.why, transcript: c.transcript, score: c.ai?.score ?? c.score, title: c.ai?.title || c.title, category: c.ai?.category,
    post: c.post || {}, metrics: c.metrics || {}, files: filesBase(c) };
}
async function loadPrivate(withClips) {
  try {
    const r = await fetch("api/state" + (withClips ? "?clips=1" : ""));
    if (!r.ok) throw 0;
    const j = await r.json();
    D.private = true; D.status = j.status || D.status; D.insights = j.insights; D.jobs = j.jobs || []; D.trending = j.trending;
    if (withClips) D.clips = (j.clips || []).map(c => mapClip(c, c => Object.fromEntries(Object.entries(c.files || {}).map(([k, v]) => [k, "api/" + v]))));
    return true;
  } catch { D.private = false; return false; }
}
async function loadPublic(withClips) {
  try { D.status = await (await fetch("status.json?t=" + Date.now())).json(); } catch {}
  try { const v = await (await fetch("videos.json?t=" + Date.now())).json(); D.trending = { last_run: v.last_trending_run || null }; } catch {}
  try {
    const [a, b] = await Promise.all([gh("actions/workflows/clip.yml/runs?per_page=10"), gh("actions/workflows/clip_video.yml/runs?per_page=10").catch(() => ({}))]);
    D.runs = [...(a.workflow_runs || []).map(r => [r, "live"]), ...(b.workflow_runs || []).map(r => [r, "video"])]
      .sort((x, y) => y[0].created_at.localeCompare(x[0].created_at));
    D.jobs = D.runs.map(([r, kind]) => {
      const m = (r.display_title || "").match(/^(?:Video|Clipping)\s+(.*?)(?:\s+\((trending|channel)\))?$/) || [];
      return { id: "run" + r.id, kind, creator: m[1] || r.display_title, source: kind === "live" ? "live" : (m[2] || "channel"),
        title: kind === "video" ? (m[2] === "trending" ? "US trending video" : "New upload") : "Live stream",
        status: r.status === "completed" ? (r.conclusion === "success" ? "done" : "failed") : "running", started: r.created_at, url: r.html_url,
        stage: r.status === "completed" ? "done" : (kind === "video" ? "download" : "recording"), steps: {}, log: [], public: true };
    });
  } catch {}
  if (withClips) {
    try {
      const rels = await gh("releases?per_page=30");
      D.clips = [];
      for (const rel of rels) {
        if (!rel.tag_name.startsWith("clips-")) continue;
        const m = (rel.body || "").match(/<!-- clips-meta: ([\s\S]*?) -->/);
        let meta = {}; try { meta = m ? JSON.parse(m[1]) : {}; } catch {}
        const assets = Object.fromEntries((rel.assets || []).map(a => [a.name, a.browser_download_url]));
        for (const c of meta.clips || []) {
          const files = {};
          for (const f of c.files || []) if (assets[f]) files[f.includes("_vertical") ? "vertical" : "wide"] = assets[f];
          if (Object.keys(files).length) D.clips.push({ ...c, id: rel.id + c.time, streamer: meta.streamer, kind: "live", origin: "live", post: {}, metrics: {}, files });
        }
      }
      D.clips.sort((a, b) => b.time.localeCompare(a.time));
    } catch {}
  }
}
async function loadStreamers() {
  try { D.streamers = await (await fetch(`https://raw.githubusercontent.com/${REPO}/main/streamers.json?t=${Date.now()}`)).json(); } catch { D.streamers = []; }
}
async function load({ clips = false, streamers = false } = {}) {
  const tasks = [];
  if (streamers) tasks.push(loadStreamers());
  if (D.private !== false && await loadPrivate(clips)) { /* private */ } else await loadPublic(clips);
  await Promise.all(tasks);
  updateMenu();
  return D;
}

/* ---------------- live monitors ---------------- */
const liveList = () => Object.values(D.status.streamers || {}).filter(s => s.state === "live");
const recordingCount = () => D.jobs.filter(j => j.kind === "live" && j.status === "running").length;
function recordingJob(name) { return D.jobs.find(j => j.kind === "live" && j.status === "running" && (j.creator || "").toLowerCase() === name.toLowerCase()); }
function embed(s) {
  const u = s.url.toLowerCase();
  if (s.platform === "twitch") { const ch = (u.match(/twitch\.tv\/([a-z0-9_]+)/) || [])[1]; if (ch) return `https://player.twitch.tv/?channel=${ch}&parent=${HOST}&muted=true&autoplay=true`; }
  if (s.platform === "kick") { const ch = (u.match(/kick\.com\/([a-z0-9_-]+)/) || [])[1]; if (ch) return `https://player.kick.com/${ch}?muted=true&autoplay=true`; }
  if (s.platform === "youtube" && s.video_id) return `https://www.youtube.com/embed/${s.video_id}?autoplay=1&mute=1`;
  return null;
}
const liveLink = s => { const u = s.url.replace(/\/$/, ""); return s.platform === "youtube" && !/\/(live|watch)/.test(u) ? u + "/live" : u; };
let wallKey = "";
function renderMonitors(el) {
  const list = Object.values(D.status.streamers || {}).sort((a, b) => (b.state === "live") - (a.state === "live") || a.name.localeCompare(b.name));
  const key = JSON.stringify(list.map(s => [s.name, s.state, s.video_id, !!recordingJob(s.name), s.error]));
  if (key === wallKey) return; wallKey = key;
  if (!list.length) { el.innerHTML = `<div class="empty">${D.status.updated_at ? "No live streamers in your list yet. Add them on the Setup page." : `The bot hasn't checked anyone yet. Start it on the <a href="setup.html">Setup</a> page.`}</div>`; return; }
  el.innerHTML = `<div class="wall">${list.map(s => {
    const run = recordingJob(s.name), live = s.state === "live", src = live ? embed(s) : null;
    const screen = live ? (src ? `<iframe src="${esc(src)}" allow="autoplay; fullscreen" allowfullscreen title="${esc(s.name)} live"></iframe>` : (s.thumbnail ? `<img src="${esc(s.thumbnail)}" alt="">` : BARS))
      : `${BARS}<div class="nosig"><div>Offline<small>${s.ended_at ? "last live " + ago(s.ended_at) : "waiting for stream"}</small></div></div>`;
    const osd = run ? `<div class="osd"><span class="r"><i></i>REC</span><span class="tc" data-since="${esc(run.started)}"></span></div>`
      : live ? `<div class="osd"><span>LIVE</span><span class="tc" data-since="${esc(s.live_since)}"></span></div>` : "";
    const st = run ? "<b>Recording</b>making clips" : live ? `<b>Live</b>${s.auto_clip ? "recorder starting" : "alerts only"}` : `<b>Offline</b>${s.auto_clip ? "will clip when live" : "alerts only"}`;
    return `<article class="mon ${run ? "rec" : live ? "onair" : ""}">
      <div class="screen">${screen}${osd}</div>
      <div class="umd"><span class="tally"></span><div><div class="n">${esc(s.name)}</div><div class="p">${esc(s.platform)} · <a href="${esc(liveLink(s))}" target="_blank" rel="noopener">open</a></div></div><div class="s">${st}</div></div>
      ${live && s.title ? `<div class="ttl">${esc(s.title)}</div>` : ""}
      ${s.error ? `<div class="warn">Can't reach ${esc(s.platform)} right now</div>` : ""}</article>`;
  }).join("")}</div>`;
  tickTimecodes();
}
function tickTimecodes() { document.querySelectorAll(".tc[data-since]").forEach(e => e.textContent = tc(Date.now() - new Date(e.dataset.since))); }

/* ---------------- jobs ---------------- */
const STEPS = {
  video: [["found", "Found video"], ["download", "Downloaded"], ["moments", "Best moments"], ["ai", "Claude picked"], ["clips", "Clips made"], ["post", "Posted"]],
  live: [["found", "Went live"], ["recording", "Recording"], ["moments", "Best moments"], ["ai", "Claude picked"], ["clips", "Clips made"], ["post", "Posted"]],
};
function renderJobs(el, filter = () => true, limit = 10, emptyText = "Nothing yet.") {
  const jobs = D.jobs.filter(filter).slice(0, limit);
  if (!jobs.length) { el.innerHTML = `<div class="empty">${emptyText}</div>`; return; }
  const openIds = [...el.querySelectorAll("details[open]")].map(d => d.dataset.id);
  el.innerHTML = `<div class="jobs">${jobs.map(j => {
    const steps = STEPS[j.kind] || STEPS.video, idx = steps.findIndex(([k]) => k === j.stage);
    const mine = D.clips.filter(c => c.job && c.job === j.id);
    const n = s => mine.filter(c => c.post?.status === s).length;
    const posted = n("posted"), sched = n("scheduled"), wait = n("needs_approval"), queued = n("queued");
    const cells = steps.map(([k, label], i) => {
      let cls = "";
      if (j.status === "failed" && i === Math.max(idx, 0)) cls = "fail";
      else if (j.steps?.[k] || (j.stage === "done" && j.status === "done" && i < steps.length - 1) || (idx >= 0 && i < idx)) cls = "done";
      else if (i === idx && j.status === "running") cls = "now";
      let lab = label;
      if (k === "post") {
        const ps = j.post_state;
        if (posted || sched) { cls = "done"; lab = posted ? `Posted ${posted}` : `Scheduled ${sched}`; }
        else if (wait || ps === "needs_approval") { cls = "now"; lab = "Needs your OK"; }
        else if (queued || ps === "queued") { cls = "now"; lab = "In post queue"; }
        else if (ps === "off") { cls = "done"; lab = "Saved"; }
        else if (j.public && j.status === "done") { cls = ""; }
      }
      return `<div class="st ${cls}">${esc(lab)}</div>`;
    }).join("");
    const last = (j.log || []).slice(-1)[0];
    const tag = j.source === "trending" ? "🔥 US trending" : j.kind === "live" ? "● LIVE" : "▶ New upload";
    const doing = last ? last[1] : j.status === "running" ? "Working… open it to watch the live log" : j.status === "failed" ? "Stopped with an error, open it to see why" : "Finished";
    return `<article class="job ${j.status === "running" ? "running" : ""}">
      <div class="th">${j.thumb ? `<img src="${esc(j.thumb)}" alt="" loading="lazy">` : BARS}<span class="tag">${tag}</span></div>
      <div><h3>${esc(j.title || j.creator)}</h3>
        <div class="sub">${esc(j.creator)}${j.views ? " · " + Number(j.views).toLocaleString() + " views" : ""} · started ${ago(j.started)}${j.url ? ` · <a href="${esc(j.url)}" target="_blank" rel="noopener">open</a>` : ""}</div>
        <div class="steps">${cells}</div>
        <div class="doing">${j.status === "running" ? "Now: " : ""}${esc(doing)}</div>
        ${j.public ? "" : `<div class="cnt"><span><b>${j.checked || 0}</b> moments checked</span><span><b>${j.clips || 0}</b> clips made</span><span><b>${j.rejected || 0}</b> skipped as boring</span></div>
        ${(j.log || []).length ? `<details data-id="${esc(j.id)}" ${openIds.includes(j.id) ? "open" : ""}><summary>Show what happened</summary>${j.log.map(([t, m]) => `<p><time>${clockTime(t)}</time>${esc(m)}</p>`).join("")}</details>` : ""}`}
      </div></article>`;
  }).join("")}</div>`;
}
const anyRunning = () => D.jobs.some(j => j.status === "running");

/* ---------------- clips ---------------- */
function postLine(c) {
  const p = c.post || {}, v = c.metrics?.views;
  if (p.status === "posted") return `<a class="ps posted" href="${esc(p.url || "#")}" target="_blank" rel="noopener">On YouTube${v != null ? " · " + Number(v).toLocaleString() + " views" : ""}</a>`;
  if (p.status === "scheduled") return `<span class="ps sched">Posts ${esc(p.local_time || new Date(p.scheduled_for).toLocaleString())}</span>`;
  if (p.status === "queued") return `<span class="ps">Waiting for a posting slot</span>`;
  if (p.status === "needs_approval") return `<span class="ps sched">Needs your OK to post</span><span class="appr"><button class="ok" data-act="approve" data-id="${esc(c.id)}">Approve &amp; post</button><button data-act="skip" data-id="${esc(c.id)}">Skip</button></span>`;
  if (p.status === "skipped") return `<span class="ps">Skipped</span>`;
  if (p.status === "failed") return `<span class="ps bad" title="${esc(p.error)}">Post failed</span>`;
  if (p.status === "expired") return `<span class="ps">Too old to post</span>`;
  return `<span class="ps">Saved</span>`;
}
function renderClips(el, list, fmt = "vertical", emptyText = "No clips yet.") {
  list = list.filter(c => c.files[fmt] || c.files.wide).slice(0, 60);
  if (!list.length) { el.innerHTML = `<div class="empty">${emptyText}</div>`; return; }
  el.innerHTML = `<div class="clips ${fmt === "wide" ? "wide" : ""}">${list.map(c => {
    const src = c.files[fmt] || c.files.wide, dl = src.startsWith("api/") ? src + "?dl=1" : src;
    const from = c.origin === "trending" ? "🔥 US trending" : c.kind === "video" ? "▶ Upload" : "● Live";
    return `<figure class="clip"><video controls preload="metadata" playsinline src="${esc(src)}#t=0.5"></video>
      <figcaption class="cap"><div class="row"><span class="who">${esc(c.streamer)}</span>${c.score != null ? `<span class="sc">${esc(c.score)}${c.category ? "/10" : ""}</span>` : ""}</div>
      ${c.title ? `<div class="t">${esc(c.title)}</div>` : ""}
      <div class="why">${from} · ${clockTime(c.time)} · ${esc(c.category || c.why || "")}</div>
      ${!c.title && c.transcript ? `<q>${esc(c.transcript.slice(0, 80))}</q>` : ""}
      ${postLine(c)}<a class="dl" href="${esc(dl)}">Download</a></figcaption></figure>`;
  }).join("")}</div>`;
  if (!el._wired) {
    el._wired = true;
    el.addEventListener("click", async e => {
      const b = e.target.closest("button[data-act]"); if (!b) return;
      b.disabled = true; b.textContent = "…";
      try {
        const r = await fetch("api/clip/" + encodeURIComponent(b.dataset.id), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ action: b.dataset.act }) });
        if (!r.ok) throw 0;
        const c = D.clips.find(x => x.id === b.dataset.id); if (c) c.post = (await r.json()).post;
        b.closest(".cap").querySelector(".appr")?.remove();
        b.closest(".cap").querySelector(".ps").outerHTML = postLine(c);
        updateMenu();
      } catch { b.textContent = "Failed, try again"; b.disabled = false; }
    });
  }
}
function chips(el, groups, state, onChange) {
  el.innerHTML = groups.map(([key, label, opts]) => `<span class="lbl">${label}</span>` + opts.map(([v, l]) =>
    `<button class="chip" data-k="${key}" data-v="${esc(v)}" aria-pressed="${state[key] === v}">${esc(l)}</button>`).join("")).join("");
  el.onclick = e => { const b = e.target.closest(".chip"); if (!b) return; state[b.dataset.k] = b.dataset.v; chips(el, groups, state, onChange); onChange(); };
}

window.CR = { D, REPO, GH, esc, ago, clockTime, fmtH, menu, load, updateMenu, renderMonitors, renderJobs, renderClips, chips, anyRunning, liveList, recordingCount };
})();
