#!/usr/bin/env python3
"""Advanced auto-clipper.

Records a live stream in chunks while it is still going, and for every chunk:
  1. scores each second by audio excitement (loudness jumps vs. the recent baseline)
  2. adds Twitch chat hype (message spikes + hype words like KEKW / W / clip it)
  3. picks the best peaks, cuts a wide 16:9 clip around each one
  4. makes a 9:16 vertical version (blurred background) with TikTok-style word-by-word captions
  5. uploads them to a GitHub Release, so they show up on your dashboard right away
"""
import argparse
import csv
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import ai
import channels
import store

from common import (ROOT, dashboard_url, email_card, live_url, load_json, platform_of, repo, run, send_email,
                    slug, twitch_channel, ytdlp_base)

DEFAULTS = {
    "max_record_minutes": 240, "chunk_minutes": 10, "max_clips_per_chunk": 3,
    "seconds_before_peak": 20, "seconds_after_peak": 10, "min_gap_seconds": 60,
    "sensitivity": 2.5, "chat_weight": 1.2, "chat_hype_words": [], "max_height": 720,
    "make_vertical": True, "vertical_zoom": 1.15, "captions": True, "whisper_model": "base",
}
CHAT_DELAY = 5  # chat reacts a few seconds after the moment happens


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------------------------------------------------------- Twitch chat
class TwitchChat(threading.Thread):
    """Anonymous, read-only Twitch chat listener (no login needed)."""

    def __init__(self, channel, hype_words):
        super().__init__(daemon=True)
        self.channel, self.stop_flag = channel, False
        self.msgs = []  # (unix_time, is_hype, text)
        words = sorted({w.lower() for w in hype_words}, key=len, reverse=True)
        self.hype_re = re.compile(r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + r")(?!\w)") if words else None

    def run(self):
        while not self.stop_flag:
            try:
                s = socket.create_connection(("irc.chat.twitch.tv", 6667), timeout=330)
                s.sendall(f"NICK justinfan{random.randint(10000, 99999)}\r\nJOIN #{self.channel}\r\n".encode())
                buf = b""
                while not self.stop_flag:
                    data = s.recv(8192)
                    if not data:
                        break
                    buf += data
                    *lines, buf = buf.split(b"\r\n")
                    for line in lines:
                        if line.startswith(b"PING"):
                            s.sendall(b"PONG :tmi.twitch.tv\r\n")
                        elif b" PRIVMSG " in line:
                            text = line.split(b" :", 1)[-1].decode("utf-8", "ignore").lower()
                            self.msgs.append((time.time(), bool(self.hype_re and self.hype_re.search(text)), text[:120]))
            except Exception as e:
                log("chat reconnect:", e)
                time.sleep(5)

    def per_second(self, start, seconds):
        counts = np.zeros(seconds, dtype=np.float32)
        for t, hype, _ in self.msgs:
            i = int(t - CHAT_DELAY - start)
            if 0 <= i < seconds:
                counts[i] += 3.0 if hype else 1.0
        return counts

    def sample(self, start, end, n=25):
        texts = [x for t, _, x in self.msgs if start + CHAT_DELAY <= t <= end + CHAT_DELAY]
        step = max(1, len(texts) // n)
        return texts[::step][:n]


# ---------------------------------------------------------------- recording
def get_stream_url(url, max_h):
    p = run(ytdlp_base() + ["-g", "-f", f"best[height<={max_h}]/best", live_url(url)], timeout=120)
    links = [l for l in p.stdout.splitlines() if l.startswith("http")]
    if p.returncode == 0 and links:
        return links[0]
    log("could not get stream:", (p.stderr or "").strip()[-300:])
    return None


class Recorder:
    """ffmpeg writes the stream into N-minute .ts chunks and lists each finished chunk in a CSV."""

    def __init__(self, src, workdir, run_id, chunk_seconds):
        self.list = workdir / f"run{run_id}.csv"
        self.start = time.time()
        self.first_offset = None
        self.done = set()
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", src,
               "-c", "copy", "-f", "segment", "-segment_time", str(chunk_seconds), "-reset_timestamps", "1",
               "-segment_list", str(self.list), "-segment_list_type", "csv",
               str(workdir / f"run{run_id}_%04d.ts")]
        self.proc = subprocess.Popen(cmd)

    def alive(self):
        return self.proc.poll() is None

    def stop(self):
        if self.alive():
            self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(60)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def finished_chunks(self):
        out = []
        if not self.list.exists():
            return out
        with open(self.list, newline="") as f:
            for row in csv.reader(f):
                if len(row) < 3 or row[0] in self.done:
                    continue
                self.done.add(row[0])
                start, end = float(row[1]), float(row[2])
                if self.first_offset is None:
                    self.first_offset = start
                out.append((self.list.parent / row[0], self.start + start - self.first_offset, end - start))
        return out


# ---------------------------------------------------------------- scoring
def loudness_db(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000",
                          "-f", "s16le", "-"], capture_output=True).stdout
    a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    n = len(a) // 8000
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    rms = np.sqrt((a[: n * 8000].reshape(n, 8000) ** 2).mean(axis=1)) + 1e-6
    return 20 * np.log10(rms)


def rolling_median(x, w):
    if len(x) < 3:
        return np.full_like(x, np.median(x) if len(x) else 0.0)
    w = min(w, len(x) if len(x) % 2 else len(x) - 1)
    # pad with the chunk's typical level, so a moment at the very start/end of a chunk is not
    # compared against itself (edge padding would hide it)
    xp = np.pad(x, w // 2, mode="constant", constant_values=float(np.median(x)))
    return np.median(np.lib.stride_tricks.sliding_window_view(xp, w), axis=1)


def robust_z(x, window=91, min_spread=1.0):
    d = x - rolling_median(x, window)
    spread = max(np.median(np.abs(d - np.median(d))) * 1.4826, min_spread)
    return d / spread


def smooth(x, k):
    return np.convolve(x, np.ones(k) / k, mode="same") if len(x) >= k else x


def score_chunk(db, chat_counts, cfg):
    audio = smooth(np.clip(robust_z(db, 91, 1.5), -3, 8), 3)
    score, why = audio.copy(), np.where(audio > 1.5, 1, 0)
    if chat_counts is not None and chat_counts.sum() > 0:
        chat = smooth(np.clip(robust_z(chat_counts, 91, 1.0), -2, 8), 5)
        score = score + cfg["chat_weight"] * chat
        why = why + np.where(chat > 1.5, 2, 0)
    return score, why  # why: 1 = audio, 2 = chat, 3 = both


def pick_peaks(score, k, gap, threshold, before, after):
    chosen = []
    n = len(score)
    for i in np.argsort(score)[::-1]:
        if len(chosen) >= k or score[i] < threshold:
            break
        if min(n, i + after) - max(0, i - before) < 8:  # too close to the edge to make a real clip
            continue
        if all(abs(int(i) - j) >= gap for j in chosen):
            chosen.append(int(i))
    return sorted(chosen)


# ---------------------------------------------------------------- captions
_whisper = None


def transcribe_words(path, model_name):
    global _whisper
    from faster_whisper import WhisperModel
    if _whisper is None:
        log(f"loading whisper model '{model_name}'")
        _whisper = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _ = _whisper.transcribe(str(path), word_timestamps=True, vad_filter=True)
    return [(w.start, w.end, w.word.strip()) for s in segments for w in (s.words or []) if w.word.strip()]


def ass_time(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def write_ass(words, path, per_group=3):
    """TikTok-style captions: 3 words at a time, the spoken word turns yellow."""
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, "
            "Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Cap,DejaVu Sans,84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,7,3,2,"
            "70,70,520,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    clean = lambda w: re.sub(r"[{}\\]", "", w).upper()
    lines = []
    for g in range(0, len(words), per_group):
        group = words[g: g + per_group]
        for j, (st, en, _) in enumerate(group):
            end = group[j + 1][0] if j + 1 < len(group) else en
            text = " ".join(("{\\c&H00E6FF&}" + clean(w) + "{\\c&HFFFFFF&}") if k == j else clean(w)
                            for k, (_, _, w) in enumerate(group))
            lines.append(f"Dialogue: 0,{ass_time(st)},{ass_time(max(end, st + 0.05))},Cap,,0,0,0,,{text}")
    Path(path).write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- rendering
def ffmpeg(args, cwd=None):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args, cwd=cwd,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[-500:])


def cut_wide(chunk, start, length, out_dir, base, cfg):
    wide = f"{base}_wide.mp4"
    ffmpeg(["-ss", f"{start:.2f}", "-i", str(chunk), "-t", f"{length:.2f}",
            "-vf", f"scale=-2:'min({cfg['max_height']},ih)'", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", wide], cwd=out_dir)
    return wide


def get_words(path, cfg):
    if not (cfg["captions"] or ai.enabled()):
        return []
    try:
        return transcribe_words(path, cfg["whisper_model"])
    except Exception as e:
        log("transcript skipped:", e)
        return []


def make_vertical(wide, out_dir, base, cfg, words):
    ass = None
    if cfg["captions"] and words:
        ass = f"{base}.ass"
        write_ass(words, out_dir / ass)
    fg_w = int(1080 * cfg["vertical_zoom"]) // 2 * 2
    graph = ("[0:v]split=2[a][b];"
             "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=25:2,"
             "eq=brightness=-0.12[bg];"
             f"[b]scale={fg_w}:-2,crop='min(iw,1080)':ih[fg];"
             "[bg][fg]overlay=(W-w)/2:(H-h)/2" + (f",subtitles=filename={ass}" if ass else "") + "[v]")
    vert = f"{base}_vertical.mp4"
    ffmpeg(["-i", wide, "-filter_complex", graph, "-map", "[v]", "-map", "0:a?", "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "22", "-c:a", "copy", "-movflags", "+faststart", vert], cwd=out_dir)
    if ass:
        (out_dir / ass).unlink(missing_ok=True)
    return vert


def render_clip(chunk, start, length, out_dir, base, cfg):
    """Kept for simple use/tests: wide + vertical with captions."""
    wide = cut_wide(chunk, start, length, out_dir, base, cfg)
    words = get_words(out_dir / wide, cfg)
    files = [wide]
    if cfg["make_vertical"]:
        files.append(make_vertical(wide, out_dir, base, cfg, words))
    return files, " ".join(w for _, _, w in words)


# ---------------------------------------------------------------- saving clips
class Saver:
    """Private mode: Cloudflare R2. Fallback: a GitHub Release (public)."""

    def __init__(self, name, tag, title):
        self.name, self.tag, self.title, self.created, self.clips = name, tag, title, False, []
        self.private = store.enabled()

    def notes(self):
        rows = "\n".join(f"- **{c['ai']['title']}** · AI {c['ai']['score']}/10 · {c['why']}" for c in self.clips)
        meta = json.dumps({"streamer": self.name, "clips": [
            {"time": c["time"], "score": c["ai"]["score"], "why": c["why"], "length": c["length"], "title": c["ai"]["title"],
             "transcript": c.get("transcript", "")[:200], "files": [Path(f).name for f in c["_paths"]]} for c in self.clips]},
            ensure_ascii=False)
        return f"Auto clips for **{self.name}**\n\n{rows}\n\n<!-- clips-meta: {meta} -->"

    def add(self, meta, paths):
        meta["_paths"] = [str(p) for p in paths]
        self.clips.append(meta)
        if self.private:
            files = {}
            for p in paths:
                kind = "vertical" if "_vertical" in p.name else "wide"
                key = f"media/{meta['id']}/{kind}.mp4"
                store.upload(key, p)
                files[kind] = key
            meta["files"] = files
            store.save_clip({k: v for k, v in meta.items() if not k.startswith("_")})
            log(f"saved privately: {meta['ai']['title']}")
            return
        if not repo():
            log("(local run) clip saved:", *paths)
            return
        if not self.created:
            p = run(["gh", "release", "create", self.tag, "-R", repo(), "--title", self.title,
                     "--notes", self.notes()], timeout=120)
            if p.returncode != 0:
                log("release create failed:", p.stderr.strip())
                return
            self.created = True
        p = run(["gh", "release", "upload", self.tag, "-R", repo(), "--clobber", *map(str, paths)], timeout=900)
        if p.returncode != 0:
            log("upload failed:", p.stderr.strip())
        run(["gh", "release", "edit", self.tag, "-R", repo(), "--notes", self.notes()], timeout=120)

    def url(self):
        if self.private:
            return dashboard_url()
        return f"https://github.com/{repo()}/releases/tag/{self.tag}" if repo() else ""


def streamer_settings(name):
    for s in load_json(ROOT / "streamers.json", []) or []:
        if s.get("name", "").lower() == name.lower():
            return s
    return {}


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--minutes", default="")
    args = ap.parse_args()

    full_cfg = load_json(ROOT / "config.json", {}) or {}
    cfg = {**DEFAULTS, **full_cfg.get("clip", {})}
    ai_cfg = {"model": "claude-sonnet-5-5", "min_score": 6.5, **full_cfg.get("ai", {})}
    post_cfg = full_cfg.get("posting", {})
    email_cfg = full_cfg.get("email", {})
    minutes = float(args.minutes) if str(args.minutes).strip() else float(cfg["max_record_minutes"])
    minutes = min(minutes, 330)  # GitHub job limit is 6 h
    chunk_s = int(cfg["chunk_minutes"] * 60)
    s_cfg = streamer_settings(args.name)
    ch = channels.for_streamer(s_cfg)
    will_post = bool(post_cfg.get("enabled", True) and s_cfg.get("post", True) and channels.can_post(ch))

    insights = store.get_json("state/insights.json", {}) if store.enabled() else {}
    insights_summary = (((insights or {}).get("channels") or {}).get(ch["id"]) or {}).get("summary", "")
    status = (store.get_json("state/status.json", {}) if store.enabled() else load_json(ROOT / "docs" / "status.json", {})) or {}
    stream_title = (status.get("streamers", {}).get(slug(args.name)) or {}).get("title", "")

    started = datetime.now(timezone.utc)
    work = ROOT / "out" / f"{slug(args.name)}-{started:%Y%m%d-%H%M}"
    work.mkdir(parents=True, exist_ok=True)
    saver = Saver(args.name, f"clips-{slug(args.name)}-{started:%Y%m%d-%H%M}", f"{args.name} · {started:%b %d %Y %H:%M} UTC")
    stats = {"candidates": 0, "rejected": 0}
    log(f"storage: {'private (R2)' if saver.private else 'GitHub Releases'} · AI: {'Claude ' + ai_cfg['model'] if ai.enabled() else 'off'}"
        f" · auto-post: {'on' if will_post else 'off'}")

    job = store.Job("live", args.name, stream_title or f"{args.name} live", live_url(args.url), "live",
                    platform=platform_of(args.url), minutes=minutes, channel=ch["id"], channel_name=ch.get("name"))
    job.note(f"{args.name} went live on {platform_of(args.url).title()}")
    chat = None
    if platform_of(args.url) == "twitch" and twitch_channel(args.url):
        chat = TwitchChat(twitch_channel(args.url), cfg["chat_hype_words"])
        chat.start()
        log(f"listening to #{chat.channel} chat")

    def handle(chunk, wall_start, dur):
        try:
            db = loudness_db(chunk)
            if len(db) < 15:
                return
            counts = chat.per_second(wall_start, len(db)) if chat else None
            score, why = score_chunk(db, counts, cfg)
            b, a = int(cfg["seconds_before_peak"]), int(cfg["seconds_after_peak"])
            n_cand = int(cfg.get("candidates_per_chunk", 5)) if ai.enabled() else int(cfg["max_clips_per_chunk"])
            thr = float(cfg.get("candidate_sensitivity", 1.8)) if ai.enabled() else float(cfg["sensitivity"])
            peaks = pick_peaks(score, n_cand, int(cfg["min_gap_seconds"]), thr, b, a)
            log(f"{chunk.name}: {len(db)}s, best signal {score.max():.1f}, {len(peaks)} candidate(s)")
            job.step("moments", f"Checked {len(db) // 60} more minutes: {len(peaks)} hype moment(s)")
            if peaks:
                job.step("ai", f"Claude is checking {len(peaks)} moment(s)" if ai.enabled() else f"Cutting {len(peaks)} moment(s)")
            kept = 0
            for p in sorted(peaks, key=lambda i: -score[i]):
                if kept >= int(cfg["max_clips_per_chunk"]):
                    break
                stats["candidates"] += 1
                st, en = max(0, p - b), min(len(db), p + a)
                t = datetime.fromtimestamp(wall_start + p, timezone.utc)
                base = f"{slug(args.name)}_{t:%Y%m%d_%H%M%S}"
                wide = cut_wide(chunk, st, en - st, work, base, cfg)
                words = get_words(work / wide, cfg)
                reason = {1: "loud moment", 2: "chat spike", 3: "loud + chat spike"}.get(int(why[p]), "hype")
                meta = {
                    "id": store.new_clip_id(t.timestamp(), slug(args.name)),
                    "streamer": args.name, "platform": platform_of(args.url), "source_url": live_url(args.url),
                    "stream_title": stream_title, "time": t.isoformat(timespec="seconds"),
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "length": int(en - st), "score": round(float(score[p]), 1), "why": reason,
                    "transcript": " ".join(w for _, _, w in words)[:600],
                    "chat_sample": chat.sample(wall_start + st, wall_start + en) if chat else [],
                    "origin": "live", "kind": "live", "channel": ch["id"], "channel_name": ch.get("name"), "channel_about": ch.get("about"),
                }
                meta["ai"] = ai.judge(meta, ai_cfg["model"], insights_summary)
                meta["job"] = job.id
                job.update(checked=job.data["checked"] + 1)
                if ai.enabled() and meta["ai"]["by"] != "fallback" and meta["ai"]["score"] < float(ch.get("min_score", ai_cfg["min_score"])):
                    stats["rejected"] += 1
                    log(f"  skip ({meta['ai']['score']}/10 {meta['ai']['category']}): {meta['ai']['reason']}")
                    job.update(rejected=stats["rejected"])
                    job.note(f"Skipped a moment ({meta['ai']['score']}/10): {meta['ai']['reason']}")
                    (work / wide).unlink(missing_ok=True)
                    continue
                files = [wide]
                if cfg["make_vertical"]:
                    files.append(make_vertical(wide, work, base, cfg, words))
                meta["post"] = {"status": "queued" if will_post else "off"}
                log(f"  KEEP {meta['ai']['score']}/10 [{meta['ai']['category']}] {meta['ai']['title']}")
                saver.add(meta, [work / f for f in files])
                kept += 1
                job.update(clips=len(saver.clips))
                job.step("clips", f"Clip made ({meta['ai']['score']}/10): {meta['ai']['title']}")
                if will_post:
                    job.data["post_state"] = "queued"
                    job.step("post", "Sent to the YouTube posting queue")
                if repo():
                    for f in files:
                        (work / f).unlink(missing_ok=True)
        except Exception as e:
            log(f"chunk {chunk.name} failed: {e}")
        finally:
            if repo():
                chunk.unlink(missing_ok=True)

    from check_live import is_live
    deadline = time.time() + minutes * 60
    rec, run_id, fails = None, 0, 0
    log(f"recording {args.name} for up to {minutes:.0f} min in {cfg['chunk_minutes']}-min chunks")
    while True:
        if rec is None or not rec.alive():
            if rec is not None:
                for c in rec.finished_chunks():
                    handle(*c)
                if time.time() - rec.start < 60:
                    fails += 1
                if time.time() >= deadline or fails >= 4 or not is_live(args.url):
                    break
                log("recorder stopped but stream is still live, reconnecting")
            src = get_stream_url(args.url, cfg["max_height"])
            if not src:
                fails += 1
                if fails >= 4:
                    break
                time.sleep(30)
                continue
            run_id += 1
            rec = Recorder(src, work, run_id, chunk_s)
            job.step("recording", "Recording the stream" if run_id == 1 else "Reconnected, still recording")
        for c in rec.finished_chunks():
            handle(*c)
        if time.time() >= deadline:
            log("time limit reached")
            rec.stop()
            for c in rec.finished_chunks():
                handle(*c)
            break
        time.sleep(5)

    if chat:
        chat.stop_flag = True
    n = len(saver.clips)
    job.finish("done", f"Stream done: {n} clip(s) made, {stats['rejected']} boring moment(s) skipped")
    log(f"done: {n} clip(s) kept, {stats['rejected']} of {stats['candidates']} candidates rejected by AI")
    if will_post and n and repo():
        p = run(["gh", "workflow", "run", "publish.yml", "-R", repo()], timeout=60)
        log("publisher started" if p.returncode == 0 else f"could not start publisher: {p.stderr.strip()}")
    if n and email_cfg.get("on_clips_ready", True):
        top = sorted(saver.clips, key=lambda c: -c["ai"]["score"])[:5]
        lines = [f"<b>{n}</b> clip(s) from <b>{args.name}</b>'s stream are ready"
                 + (" and queued for YouTube Shorts." if will_post else ".")] + [
            f"⭐ {c['ai']['score']}/10 · {c['ai']['title']}" for c in top]
        if stats["rejected"]:
            lines.append(f"Claude skipped {stats['rejected']} boring moment(s).")
        send_email(f"🎬 {n} clips ready — {args.name}",
                   email_card(f"🎬 Clips ready: {args.name}", lines, "Open clips", saver.url()))
    if repo():
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
