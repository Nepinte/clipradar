#!/usr/bin/env python3
"""Clips an uploaded YouTube video (from a channel you follow or from US trending).

Finds the best moments with YouTube's own "most replayed" graph (when available) plus loud reactions,
lets Claude judge them and write title/description/hashtags, renders Shorts and queues them.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import ai
import channels
import store
from clipper import (DEFAULTS, Saver, cut_wide, get_words, log, loudness_db, make_vertical, pick_peaks, robust_z,
                     smooth, streamer_settings)
from common import ROOT, dashboard_url, email_card, load_json, repo, run, send_email, slug, ytdlp_base


def video_meta(url):
    p = run(ytdlp_base() + ["--skip-download", "--dump-single-json", url], timeout=180)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "").strip()[-300:])
    return json.loads(p.stdout)


def download(url, out, max_h):
    p = run(ytdlp_base() + ["-f", f"bv*[height<={max_h}]+ba/b[height<={max_h}]/b", "--merge-output-format", "mp4",
                            "-o", str(out), url], timeout=3600)
    if p.returncode != 0 or not out.exists():
        raise RuntimeError((p.stderr or "").strip()[-300:])


def heatmap_per_second(heatmap, n):
    """YouTube 'most replayed' graph -> one value per second (0..1)."""
    h = np.zeros(n, dtype=np.float32)
    for seg in heatmap or []:
        a, b = int(seg.get("start_time", 0)), int(np.ceil(seg.get("end_time", 0)))
        h[max(0, a):min(n, b)] = float(seg.get("value", 0))
    return h


def transcribe_full(path, model_name):
    """Whole-video transcript as [(start, end, text)] for talk-mode picking."""
    from faster_whisper import WhisperModel
    m = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, _ = m.transcribe(str(path), vad_filter=True, beam_size=1)
    return [(s.start, s.end, s.text) for s in segs]


def replay_hint(heatmap, top=5):
    hs = sorted(heatmap or [], key=lambda h: -h.get("value", 0))[:top]
    return ", ".join(f"{int(h['start_time']) // 60}:{int(h['start_time']) % 60:02d}" for h in sorted(hs, key=lambda h: h["start_time"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--source", default="channel")  # channel | trending | search
    ap.add_argument("--channel", default="")         # which of your YouTube channels this is for
    args = ap.parse_args()

    full = load_json(ROOT / "config.json", {}) or {}
    cfg = {**DEFAULTS, **full.get("clip", {})}
    vcfg = {"clips_per_video": 3, "candidates_per_video": 8, "replay_weight": 2.0, **full.get("videos", {})}
    ai_cfg = {"model": "claude-sonnet-5-5", "min_score": 6.5, **full.get("ai", {})}
    s_cfg = streamer_settings(args.name)
    if args.channel:
        ch = channels.get(args.channel)
    elif args.source == "trending":
        ch = channels.for_trending()
    else:
        ch = channels.for_streamer(s_cfg)
    can_post = bool(full.get("posting", {}).get("enabled", True) and channels.can_post(ch))
    manual = ch.get("approve") == "manual" or args.source == "trending"
    if not can_post:
        post_status = "off"
    elif manual:
        post_status = "needs_approval"
    else:
        post_status = "queued" if s_cfg.get("post", True) else "off"

    work = ROOT / "out" / f"video-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    job = store.Job("video", args.name, "", args.url, args.source, channel=ch["id"], channel_name=ch.get("name"))
    try:
        run_clipping(args, cfg, vcfg, ai_cfg, post_status, work, job, ch)
    except Exception as e:
        log(f"failed: {e}")
        job.finish("failed", f"Failed: {str(e)[:200]}")
        raise
    finally:
        if repo():
            shutil.rmtree(work, ignore_errors=True)


def run_clipping(args, cfg, vcfg, ai_cfg, post_status, work, job, ch):
    info = video_meta(args.url)
    title, creator = info.get("title", ""), info.get("channel") or args.name
    vid = info.get("id", "")
    job.update(title=title, creator=creator, views=info.get("view_count"), duration=info.get("duration"),
               thumb=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else "")
    where = {"trending": "on US trending", "search": f"by searching for {ch.get('name')}"}.get(args.source, "as a new upload")
    job.note(f"Found {where}: {title} ({info.get('view_count') or 0:,} views) · for your {ch.get('name')} channel")
    log(f"{creator}: {title} ({(info.get('duration') or 0) / 60:.0f} min, {info.get('view_count') or 0:,} views) -> {ch['id']}")
    src = work / "source.mp4"
    job.step("download", f"Downloading the video ({(info.get('duration') or 0) / 60:.0f} min)")
    download(args.url, src, cfg["max_height"])

    db = loudness_db(src)
    n = len(db)
    replay = heatmap_per_second(info.get("heatmap"), n)
    has_replay = replay.max() > 0
    insights = (store.get_json("state/insights.json", {}) if store.enabled() else {}) or {}
    summary = ((insights.get("channels") or {}).get(ch["id"]) or {}).get("summary", "")
    min_score = float(ch.get("min_score", ai_cfg["min_score"]))
    want = int(vcfg["clips_per_video"])
    b, a = int(cfg["seconds_before_peak"]), int(cfg["seconds_after_peak"])

    # ---- choose candidate windows: talk mode (Claude reads the transcript) or hype mode (loud + most replayed)
    mode = ch.get("pick", "hype")
    if mode == "auto":
        mode = "talk" if (not has_replay and float(np.percentile(db, 90) - np.percentile(db, 50)) < 8) else "hype"
    windows = []   # (start, end, why, ai_or_None, signal)
    if mode == "talk" and ai.enabled():
        job.step("moments", "Writing out everything that's said, so Claude can read the whole video")
        lines = transcribe_full(src, cfg.get("whisper_model", "base"))
        job.step("ai", f"Claude is reading the transcript ({len(lines)} lines) to find the best moments for {ch.get('name')}")
        for m in ai.pick_moments(lines, info, ch, n=want + 2, model=ai_cfg["model"], insights_summary=summary,
                                 replay_hint=replay_hint(info.get("heatmap")) if has_replay else ""):
            windows.append((max(0, m["start"] - 0.3), min(n, m["end"] + 0.4), "Claude's pick from the transcript", m["ai"], m["ai"]["score"]))
        job.update(checked=len(windows))
    if not windows:
        audio = smooth(np.clip(robust_z(db, 91, 1.5), -3, 8), 3)
        score = audio + (float(vcfg["replay_weight"]) * 4 * (replay - np.median(replay)) if has_replay else 0)
        job.step("moments", "Finding the best moments" + (" using YouTube's most-replayed graph" if has_replay else " from loud reactions"))
        k = int(vcfg["candidates_per_video"]) if ai.enabled() else want
        peaks = pick_peaks(score, k, int(cfg["min_gap_seconds"]), -99, b, a)
        job.step("ai", f"Claude is checking {len(peaks)} moments" if ai.enabled() else f"Cutting the top {len(peaks)} moments")
        for p in sorted(peaks, key=lambda i: -score[i]):
            windows.append((max(0, p - b), min(n, p + a), "most replayed" if has_replay and replay[p] >= 0.7 else "loud moment", None, float(score[p])))

    saver = Saver(creator, f"clips-{slug(creator)}-{datetime.now(timezone.utc):%Y%m%d-%H%M}", f"{creator} · {title[:60]}")
    kept = rejected = 0
    upload_ts = info.get("timestamp") or datetime.now(timezone.utc).timestamp()
    for i, (st, en, why, picked, sig) in enumerate(windows):
        if kept >= want:
            break
        st, en = float(st), float(en)
        base = f"{slug(creator)}_{int(st):05d}"
        wide = cut_wide(src, st, en - st, work, base, cfg)
        words = get_words(work / wide, cfg)
        meta = {
            "id": store.new_clip_id(datetime.now(timezone.utc).timestamp() - kept, slug(creator)),
            "streamer": creator, "platform": "youtube", "kind": "video", "origin": args.source if args.source in ("trending", "search") else "channel",
            "channel": ch["id"], "channel_name": ch.get("name"), "channel_about": ch.get("about"), "mode": mode,
            "source_url": f"{args.url}&t={int(st)}s" if "?" in args.url else args.url,
            "stream_title": title, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "video_uploaded": datetime.fromtimestamp(upload_ts, timezone.utc).isoformat(timespec="seconds"),
            "offset": int(st), "length": int(en - st), "score": round(float(sig), 1), "why": why,
            "transcript": " ".join(w for _, _, w in words)[:600], "chat_sample": [],
        }
        meta["ai"] = picked or ai.judge(meta, ai_cfg["model"], summary)
        meta["job"] = job.id
        if not picked:
            job.update(checked=job.data["checked"] + 1)
        if ai.enabled() and meta["ai"]["by"] != "fallback" and meta["ai"]["score"] < min_score:
            rejected += 1
            job.update(rejected=rejected)
            job.note(f"Skipped a moment at {int(st) // 60}:{int(st) % 60:02d} ({meta['ai']['score']}/10): {meta['ai']['reason']}")
            (work / wide).unlink(missing_ok=True)
            continue
        files = [wide] + ([make_vertical(wide, work, base, cfg, words)] if cfg["make_vertical"] else [])
        meta["post"] = {"status": post_status}
        log(f"  KEEP {meta['ai']['score']}/10 [{meta['ai']['category']}] {meta['ai']['title']}")
        saver.add(meta, [work / f for f in files])
        kept += 1
        job.update(clips=kept)
        job.step("clips", f"Clip made ({meta['ai']['score']}/10): {meta['ai']['title']}")

    log(f"done: {kept} clip(s), {rejected} rejected")
    if kept:
        job.data["post_state"] = post_status
        job.step("post", {"queued": f"Sent to the posting queue for {ch.get('name')}",
                          "needs_approval": f"Waiting for your OK before posting to {ch.get('name')}",
                          "off": f"Saved ({ch.get('name')} isn't connected for posting yet)"}[post_status])
    if kept and post_status == "queued" and repo():
        run(["gh", "workflow", "run", "publish.yml", "-R", repo()], timeout=60)
    if kept:
        lines = [f"<b>{kept}</b> clip(s) for <b>{ch.get('name')}</b> from {creator}: {title}"] + [
            f"⭐ {c['ai']['score']}/10 · {c['ai']['title']}" for c in saver.clips]
        if post_status == "needs_approval":
            lines.append("These wait for your OK. Open the site and click Approve to post.")
        send_email(f"🎬 {kept} clips ready — {ch.get('name')}", email_card("🎬 Video clips ready", lines, "Open clips", saver.url()))
    job.finish("done", f"Finished: {kept} clip(s) made, {rejected} moment(s) skipped")


if __name__ == "__main__":
    sys.exit(main())
