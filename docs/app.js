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

const IC = {
  live: '<path d="M4.9 19.1a10 10 0 0 1 0-14.2M19.1 4.9a10 10 0 0 1 0 14.2M7.8 16.2a6 6 0 0 1 0-8.4M16.2 7.8a6 6 0 0 1 0 8.4"/><circle cx="12" cy="12" r="2"/>',
  yt: '<rect x="2.5" y="5" width="19" height="14" rx="4"/><path d="m10 9 5 3-5 3z"/>',
  trend: '<path d="M12 22c4.4 0 7-3 7-7 0-3-1.6-5.4-3.5-7.5-.4 2-1.5 3.3-3 3.5.6-3.4-.8-6.6-3.5-9C9 5.5 5 8.7 5 15c0 4 2.6 7 7 7Z"/>',
  clip: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12"/>',
  chart: '<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-6"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  home: '<path d="m3 10 9-7 9 7v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
  dl: '<path d="M12 3v12m0 0-4-4m4 4 4-4M4 19h16"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>',
  rec: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4" fill="currentColor"/>', play: '<path d="m7 4 13 8-13 8z"/>',
  check: '<path d="m5 12 5 5L20 7"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
};
const icon = (k, cls = "i") => `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${IC[k] || ""}</svg>`;
const empty = (ic, title, text, btn) => `<div class="empty"><span class="ei">${icon(ic)}</span><div><b>${title}</b><p>${text}</p></div>${btn ? `<a class="btn sm" href="${btn[1]}" ${btn[1].startsWith("http") ? 'target="_blank" rel="noopener"' : ""}>${btn[0]}</a>` : ""}</div>`;

const D = { private: null, status: { streamers: {} }, clips: [], jobs: [], insights: null, runs: [], streamers: [], channels: [], trending: null, note: "" };

/* ---------------- menu ---------------- */
const PAGES = [
  ["index.html", "Home"], ["mychannels.html", "My channels"], ["live.html", "Live streams", "live"], ["channels.html", "Creators"],
  ["trending.html", "US trending", "ok"], ["clips.html", "Clips"], ["results.html", "Results"], ["setup.html", "Setup"],
];
function menu(active) {
  const top = document.createElement("header");
  top.className = "top";
  top.innerHTML = `<div class="in">
    <a class="logo" href="index.html"><span class="eye" aria-hidden="true"></span><span class="w">ClipRadar</span></a>
    <nav class="menu" aria-label="Main">${PAGES.map(([href, label, b]) =>
      `<a href="${href}" ${href === active ? 'aria-current="page"' : ""}>${label}${b ? `<span class="badge ${b === "ok" ? "w" : ""}" data-b="${b}" hidden></span>` : ""}</a>`).join("")}</nav>
    <div class="right"><span class="clock" id="clock"></span><span class="state" id="botstate"><i></i><span>Loading</span></span>
    <button class="lockbtn" id="lockBtn" title="Lock the site on this device">${icon("lock")}Lock</button></div></div>`;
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
  const st = botState();
  bs.className = "state " + st.cls;
  bs.innerHTML = `<i></i><span>${st.short}</span>`;
}

function botState() {
  const running = D.jobs.filter(j => j.status === "running").length, live = liveList().length;
  if (!D.status.updated_at && !D.jobs.length) return { cls: "off", short: "Not started", color: "var(--warn)" };
  if (running) return { cls: "hot", short: `Working on ${running}`, color: "var(--rec)" };
  return { cls: "on", short: live ? "Watching" : "Running", color: "var(--live)" };
}

/* ---------------- data ---------------- */
async function gh(path) {
  const r = await fetch(`https://api.github.com/repos/${REPO}/${path}`);
  if (r.status === 403 || r.status === 429) { D.note = "GitHub limit reached, some info will update in a few minutes."; throw 0; }
  if (!r.ok) throw 0;
  return r.json();
}
function mapClip(c, filesBase) {
  return { id: c.id, job: c.job, channel: c.channel || "streamers", time: c.time, streamer: c.streamer, kind: c.kind || "live", origin: c.origin || (c.kind === "video" ? "channel" : "live"),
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
      const m = (r.display_title || "").match(/^(?:Video|Clipping)\s+(.*?)(?:\s+\((trending|channel|search)\))?(?:\s+→\s+(\S+))?$/) || [];
      return { id: "run" + r.id, kind, creator: m[1] || r.display_title, source: kind === "live" ? "live" : (m[2] || "channel"), channel: m[3] && m[3] !== "auto" ? m[3] : "",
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
  const raw = f => fetch(`https://raw.githubusercontent.com/${REPO}/main/${f}?t=${Date.now()}`).then(r => r.json());
  const [st, cfg] = await Promise.all([raw("streamers.json").catch(() => []), raw("config.json").catch(() => ({}))]);
  D.streamers = st || []; D.channels = (cfg.channels || []).filter(c => c.enabled !== false);
}
const chName = id => (D.channels.find(c => c.id === id) || {}).name || id;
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
  let list = Object.values(D.status.streamers || {});
  if (!list.length) list = D.streamers.filter(s => s.live !== false).map(s => ({ name: s.name, url: s.url, auto_clip: s.auto_clip !== false, state: "unknown",
    platform: /twitch/.test(s.url) ? "twitch" : /kick/.test(s.url) ? "kick" : /youtu/.test(s.url) ? "youtube" : "other" }));
  list.sort((a, b) => (b.state === "live") - (a.state === "live") || a.name.localeCompare(b.name));
  const key = JSON.stringify(list.map(s => [s.name, s.state, s.video_id, !!recordingJob(s.name), s.error]));
  if (key === wallKey) return; wallKey = key;
  if (!list.length) { el.innerHTML = empty("live", "No streamers yet", "Add the Twitch, Kick or YouTube streamers you want to clip.", ["Add streamer", GH + "/edit/main/streamers.json"]); return; }
  el.innerHTML = `<div class="wall">${list.map(s => {
    const run = recordingJob(s.name), live = s.state === "live", src = live ? embed(s) : null;
    const ph = (txt) => `<div class="ph"><span class="av">${esc((s.name || "?")[0].toUpperCase())}</span><small>${txt}</small></div>`;
    const screen = live ? (src ? `<iframe src="${esc(src)}" allow="autoplay; fullscreen" allowfullscreen title="${esc(s.name)} live"></iframe>` : (s.thumbnail ? `<img src="${esc(s.thumbnail)}" alt="">` : ph("Live now")))
      : ph(s.state === "unknown" ? "Not checked yet" : s.ended_at ? "Last live " + ago(s.ended_at) : "Offline");
    const osd = run ? `<div class="osd"><span class="r"><i></i>REC</span><span class="tc" data-since="${esc(run.started)}"></span></div>`
      : live ? `<div class="osd"><span class="l">● LIVE</span><span class="tc" data-since="${esc(s.live_since)}"></span></div>` : "";
    const pill = run ? '<span class="pill hot">Recording</span>' : live ? '<span class="pill on">Live</span>' : s.state === "unknown" ? '<span class="pill">Waiting</span>' : '<span class="pill">Offline</span>';
    return `<article class="mon ${run ? "rec" : ""}">
      <div class="screen">${screen}${osd}</div>
      <div class="info"><div><div class="name">${esc(s.name)}</div><div class="plat">${esc(s.platform)} · <a href="${esc(liveLink(s))}" target="_blank" rel="noopener">open</a> · ${s.auto_clip ? "auto clip" : "alerts only"}</div></div>${pill}</div>
      ${live && s.title ? `<div class="ttl">${esc(s.title)}</div>` : ""}
      ${s.error ? `<div class="warn">Can't reach ${esc(s.platform)} right now. The bot will keep trying.</div>` : ""}</article>`;
  }).join("")}</div>`;
  tickTimecodes();
}
function tickTimecodes() { document.querySelectorAll(".tc[data-since]").forEach(e => e.textContent = tc(Date.now() - new Date(e.dataset.since))); }

/* ---------------- jobs ---------------- */
const STEPS = {
  video: [["found", "Found video"], ["download", "Downloaded"], ["moments", "Best moments"], ["ai", "Claude picked"], ["clips", "Clips made"], ["post", "Posted"]],
  live: [["found", "Went live"], ["recording", "Recording"], ["moments", "Best moments"], ["ai", "Claude picked"], ["clips", "Clips made"], ["post", "Posted"]],
};
function renderJobs(el, filter = () => true, limit = 10, emptyHtml = "") {
  const jobs = D.jobs.filter(filter).slice(0, limit);
  if (!jobs.length) { el.innerHTML = emptyHtml || empty("clock", "Nothing running", "When the bot starts working on something, you'll see each step here."); return; }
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
      return `<div class="st ${cls}"><span class="dot">${cls === "done" ? "✓" : ""}</span>${esc(lab)}</div>`;
    }).join("");
    const last = (j.log || []).slice(-1)[0];
    const tag = j.source === "trending" ? "🔥 US trending" : j.source === "search" ? "🔎 Search" : j.kind === "live" ? "● LIVE" : "▶ New upload";
    const doing = last ? last[1] : j.status === "running" ? "Working… open it to watch the live log" : j.status === "failed" ? "Stopped with an error, open it to see why" : "Finished";
    return `<article class="job ${j.status === "running" ? "running" : ""}">
      <div class="th">${j.thumb ? `<img src="${esc(j.thumb)}" alt="" loading="lazy">` : `<div class="ph"><span class="av">${esc((j.creator || "?")[0].toUpperCase())}</span></div>`}<span class="tag">${tag}</span></div>
      <div><h3>${esc(j.title || j.creator)}</h3>
        <div class="sub">${esc(j.creator)}${j.views ? " · " + Number(j.views).toLocaleString() + " views" : ""}${j.channel ? " · for <b style='color:var(--ink2)'>" + esc(j.channel_name || chName(j.channel)) + "</b>" : ""} · started ${ago(j.started)}${j.url ? ` · <a href="${esc(j.url)}" target="_blank" rel="noopener">open</a>` : ""}</div>
        <div class="steps">${cells}</div>
        <div class="doing">${j.status === "running" ? "<b>Now:</b> " : ""}${esc(doing)}</div>
        ${j.public ? "" : `<div class="cnt"><span><b>${j.checked || 0}</b> moments checked</span><span><b>${j.clips || 0}</b> clips made</span><span><b>${j.rejected || 0}</b> skipped as boring</span></div>
        ${(j.log || []).length ? `<details data-id="${esc(j.id)}" ${openIds.includes(j.id) ? "open" : ""}><summary>Show what happened</summary>${j.log.map(([t, m]) => `<p><time>${clockTime(t)}</time>${esc(m)}</p>`).join("")}</details>` : ""}`}
      </div></article>`;
  }).join("")}</div>`;
}
const anyRunning = () => D.jobs.some(j => j.status === "running");

/* ---------------- clips ---------------- */
function postLine(c) {
  const p = c.post || {}, v = c.metrics?.views;
  if (p.status === "posted") return `<a class="ps posted" href="${esc(p.url || "#")}" target="_blank" rel="noopener"><i></i>On YouTube${v != null ? " · " + Number(v).toLocaleString() + " views" : ""}</a>`;
  if (p.status === "scheduled") return `<span class="ps sched"><i></i>Posts ${esc(p.local_time || new Date(p.scheduled_for).toLocaleString())}</span>`;
  if (p.status === "queued") return `<span class="ps"><i></i>Waiting for a posting time</span>`;
  if (p.status === "needs_approval") return `<span class="ps sched"><i></i>Needs your OK</span><span class="appr"><button class="ok" data-act="approve" data-id="${esc(c.id)}">Approve</button><button data-act="skip" data-id="${esc(c.id)}">Skip</button></span>`;
  if (p.status === "skipped") return `<span class="ps"><i></i>Skipped</span>`;
  if (p.status === "failed") return `<span class="ps bad" title="${esc(p.error)}"><i></i>Post failed</span>`;
  if (p.status === "expired") return `<span class="ps"><i></i>Too old to post</span>`;
  return `<span class="ps"><i></i>Saved, not posted</span>`;
}
function renderClips(el, list, fmt = "vertical", emptyHtml = "") {
  list = list.filter(c => c.files[fmt] || c.files.wide).slice(0, 60);
  if (!list.length) { el.innerHTML = emptyHtml || empty("clip", "No clips yet", "Clips show up here as soon as the bot makes them."); return; }
  el.innerHTML = `<div class="clips ${fmt === "wide" ? "wide" : ""}">${list.map(c => {
    const src = c.files[fmt] || c.files.wide, dl = src.startsWith("api/") ? src + "?dl=1" : src;
    const from = c.origin === "trending" ? "🔥 US trending" : c.origin === "search" ? "🔎 Found by search" : c.kind === "video" ? "▶ YouTube upload" : "● Live stream";
    return `<figure class="clip"><video controls preload="metadata" playsinline src="${esc(src)}#t=0.5"></video>
      <figcaption class="cap"><div class="row"><span class="who">${esc(c.streamer)}</span>${c.score != null ? `<span class="score" title="Claude's score">${esc(c.score)}${c.category ? "/10" : ""}</span>` : ""}</div>
      ${c.title ? `<div class="t">${esc(c.title)}</div>` : ""}
      <div class="why">${from} · ${clockTime(c.time)}${c.category ? " · " + esc(c.category) : ""}</div>
      ${D.channels.length > 1 ? `<div class="why">→ ${esc(chName(c.channel))}</div>` : ""}
      ${!c.title && c.transcript ? `<q>${esc(c.transcript.slice(0, 80))}</q>` : ""}
      <div class="bot"><div class="pl">${postLine(c)}</div><a class="dl" href="${esc(dl)}">${icon("dl")}Download</a></div></figcaption></figure>`;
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
        b.closest(".pl").innerHTML = postLine(c);
        updateMenu();
      } catch { b.textContent = "Try again"; b.disabled = false; }
    });
  }
}
function chips(el, groups, state, onChange) {
  el.innerHTML = groups.map(([key, label, opts]) => `<div class="fg"><span class="lbl">${label}</span>` + opts.map(([v, l]) =>
    `<button class="chip" data-k="${key}" data-v="${esc(v)}" aria-pressed="${state[key] === v}">${esc(l)}</button>`).join("") + `</div>`).join("");
  el.onclick = e => { const b = e.target.closest(".chip"); if (!b) return; state[b.dataset.k] = b.dataset.v; chips(el, groups, state, onChange); onChange(); };
}

window.CR = { D, REPO, GH, icon, chName, empty, botState, esc, ago, clockTime, fmtH, menu, load, updateMenu, renderMonitors, renderJobs, renderClips, chips, anyRunning, liveList, recordingCount };
})();
