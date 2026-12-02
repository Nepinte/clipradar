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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--source", default="channel")  # channel | trending
    args = ap.parse_args()

    full = load_json(ROOT / "config.json", {}) or {}
    cfg = {**DEFAULTS, **full.get("clip", {})}
    vcfg = {"clips_per_video": 3, "candidates_per_video": 8, "replay_weight": 2.0, **full.get("videos", {})}
    ai_cfg = {"model": "claude-sonnet-5-5", "min_score": 6.5, **full.get("ai", {})}
    post_cfg = full.get("posting", {})
    s_cfg = streamer_settings(args.name)
    can_post = bool(post_cfg.get("enabled", True) and os.environ.get("UPLOADPOST_API_KEY", "").strip() and store.enabled())
    if args.source == "trending":
        post_status = "needs_approval" if can_post else "off"  # you approve trending clips on the bot screen
    else:
        post_status = "queued" if (can_post and s_cfg.get("post", True)) else "off"

    work = ROOT / "out" / f"video-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    work.mkdir(parents=True, exist_ok=True)
    job = store.Job("video", args.name, "", args.url, args.source)
    try:
        run_clipping(args, cfg, vcfg, ai_cfg, post_status, work, job)
    except Exception as e:
        log(f"failed: {e}")
        job.finish("failed", f"Failed: {str(e)[:200]}")
        raise
    finally:
        if repo():
            shutil.rmtree(work, ignore_errors=True)


def run_clipping(args, cfg, vcfg, ai_cfg, post_status, work, job):
    info = video_meta(args.url)
    title, channel = info.get("title", ""), info.get("channel") or args.name
    vid = info.get("id", "")
    job.update(title=title, creator=channel, views=info.get("view_count"), duration=info.get("duration"),
               thumb=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else "")
    job.note(f"Found {'on US trending' if args.source == 'trending' else 'new upload'}: {title} ({info.get('view_count') or 0:,} views)")
    log(f"{channel}: {title} ({(info.get('duration') or 0) / 60:.0f} min, {info.get('view_count') or 0:,} views)")
    src = work / "source.mp4"
    job.step("download", f"Downloading the video ({(info.get('duration') or 0) / 60:.0f} min)")
    download(args.url, src, cfg["max_height"])

    db = loudness_db(src)
    n = len(db)
    audio = smooth(np.clip(robust_z(db, 91, 1.5), -3, 8), 3)
    replay = heatmap_per_second(info.get("heatmap"), n)
    has_replay = replay.max() > 0
    score = audio + (float(vcfg["replay_weight"]) * 4 * (replay - np.median(replay)) if has_replay else 0)
    log(f"scoring {n}s · most-replayed graph: {'yes' if has_replay else 'no'}")
    job.step("moments", "Finding the best moments" + (" using YouTube's most-replayed graph" if has_replay else " from loud reactions"))

    b, a = int(cfg["seconds_before_peak"]), int(cfg["seconds_after_peak"])
    k = int(vcfg["candidates_per_video"]) if ai.enabled() else int(vcfg["clips_per_video"])
    peaks = pick_peaks(score, k, int(cfg["min_gap_seconds"]), -99, b, a)  # always take the top moments
    saver = Saver(channel, f"clips-{slug(channel)}-{datetime.now(timezone.utc):%Y%m%d-%H%M}", f"{channel} · {title[:60]}")
    insights = store.get_json("state/insights.json", {}) if store.enabled() else {}
    kept = rejected = 0
    job.step("ai", f"Claude is checking {len(peaks)} moments" if ai.enabled() else f"Cutting the top {len(peaks)} moments")
    upload_ts = info.get("timestamp") or datetime.now(timezone.utc).timestamp()

    for p in sorted(peaks, key=lambda i: -score[i]):
        if kept >= int(vcfg["clips_per_video"]):
            break
        st, en = max(0, p - b), min(n, p + a)
        base = f"{slug(channel)}_{p:05d}"
        wide = cut_wide(src, st, en - st, work, base, cfg)
        words = get_words(work / wide, cfg)
        why = ("most replayed" if has_replay and replay[p] >= 0.7 else "loud moment")
        meta = {
            "id": store.new_clip_id(datetime.now(timezone.utc).timestamp() - kept, slug(channel)),
            "streamer": channel, "platform": "youtube", "kind": "video", "origin": args.source,
            "source_url": f"{args.url}&t={st}s" if "?" in args.url else args.url,
            "stream_title": title, "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "video_uploaded": datetime.fromtimestamp(upload_ts, timezone.utc).isoformat(timespec="seconds"),
            "offset": st, "length": int(en - st), "score": round(float(score[p]), 1), "why": why,
            "transcript": " ".join(w for _, _, w in words)[:600], "chat_sample": [],
        }
        meta["ai"] = ai.judge(meta, ai_cfg["model"], (insights or {}).get("summary", ""))
        meta["job"] = job.id
        job.update(checked=job.data["checked"] + 1)
        if ai.enabled() and meta["ai"]["by"] != "fallback" and meta["ai"]["score"] < float(ai_cfg["min_score"]):
            rejected += 1
            log(f"  skip ({meta['ai']['score']}/10): {meta['ai']['reason']}")
            job.update(rejected=rejected)
            job.note(f"Skipped a moment at {st // 60}:{st % 60:02d} ({meta['ai']['score']}/10): {meta['ai']['reason']}")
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
        job.step("post", {"queued": "Clips sent to the YouTube posting queue",
                          "needs_approval": "Waiting for your OK (trending clip) - approve on the clip below",
                          "off": "Saved (posting is not set up)"}[post_status])
    if kept and post_status == "queued" and repo():
        run(["gh", "workflow", "run", "publish.yml", "-R", repo()], timeout=60)
    if kept:
        lines = [f"<b>{kept}</b> clip(s) from <b>{channel}</b>: {title}"] + [
            f"⭐ {c['ai']['score']}/10 · {c['ai']['title']}" for c in saver.clips]
        if post_status == "needs_approval":
            lines.append("These came from US trending, so they wait for your OK. Open the bot screen and click Approve to post.")
        send_email(f"🎬 {kept} clips ready — {channel}", email_card("🎬 Video clips ready", lines, "Open clips", saver.url()))
    job.finish("done", f"Finished: {kept} clip(s) made, {rejected} boring moment(s) skipped")


if __name__ == "__main__":
    sys.exit(main())
