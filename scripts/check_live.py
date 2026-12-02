#!/usr/bin/env python3
"""Checks every streamer in streamers.json, updates docs/status.json,
emails you when someone goes live, and starts the clipper workflow."""
import re
import subprocess
import sys

import store
from datetime import datetime, timezone

from common import (ROOT, STATUS_FILE, dashboard_url, email_card, live_url, load_json, now_iso,
                    parse_iso, platform_of, repo, run, save_json, send_email, slug, ytdlp_base)

RESUME_MINUTES = 20  # a stream that drops and comes back within this window counts as the same stream
OFFLINE_RE = re.compile(r"not currently live|is offline|offline|not live|no live|upcoming|will begin|premiere"
                        r"|scheduled|has ended|live event will", re.I)


def check(url):
    cmd = ytdlp_base() + ["--skip-download", "--print", "%(is_live)s\t%(title)s\t%(thumbnail)s\t%(id)s", live_url(url)]
    try:
        p = run(cmd, timeout=90)
    except subprocess.TimeoutExpired:
        return {"state": "error", "error": "timed out"}
    lines = [l for l in p.stdout.strip().splitlines() if l.strip()]
    if p.returncode == 0 and lines:
        parts = (lines[-1].split("\t") + ["", "", "", ""])[:4]
        if parts[0] == "True":
            return {"state": "live", "title": parts[1] if parts[1] != "NA" else "",
                    "thumbnail": parts[2] if parts[2] != "NA" else "",
                    "video_id": parts[3] if parts[3] != "NA" else ""}
        return {"state": "offline"}
    err = [l for l in (p.stderr or "").strip().splitlines() if l.strip()]
    msg = err[-1] if err else "unknown error"
    if OFFLINE_RE.search(msg):
        return {"state": "offline"}
    return {"state": "error", "error": msg[:300]}


def is_live(url):
    return check(url)["state"] == "live"


def dispatch_clipper(name, url):
    if not repo():
        print(f"[clip] (local run) would start clipper for {name}")
        return
    p = run(["gh", "workflow", "run", "clip.yml", "-R", repo(), "-f", f"name={name}", "-f", f"url={url}"], timeout=60)
    print(f"[clip] start clipper for {name}: {'ok' if p.returncode == 0 else p.stderr.strip()}")


def main():
    cfg = load_json(ROOT / "config.json", {})
    streamers = load_json(ROOT / "streamers.json", [])
    status = (store.get_json("state/status.json", {}) if store.enabled() else load_json(STATUS_FILE, {})) or {}
    old = status.get("streamers", {})
    now = now_iso()
    new = {}

    for s in streamers:
        if s.get("live", True) is False:
            continue  # video-only channel
        name, url = s["name"], s["url"]
        key = slug(name)
        prev = old.get(key, {})
        r = check(url)
        print(f"{name:20s} {r['state']}  {r.get('title') or r.get('error') or ''}")

        e = {"name": name, "url": url, "platform": platform_of(url), "auto_clip": bool(s.get("auto_clip", True))}
        for k in ("live_since", "ended_at", "title", "thumbnail", "video_id"):
            if prev.get(k):
                e[k] = prev[k]

        if r["state"] == "error":  # don't flip state on a hiccup
            e["state"] = prev.get("state", "offline")
            e["error"] = r["error"]
        elif r["state"] == "live":
            e["state"] = "live"
            e["title"], e["thumbnail"], e["video_id"] = r.get("title", ""), r.get("thumbnail", ""), r.get("video_id", "")
            if prev.get("state") != "live":
                ended = parse_iso(prev.get("ended_at"))
                resumed = ended and (datetime.now(timezone.utc) - ended).total_seconds() < RESUME_MINUTES * 60
                if resumed and prev.get("live_since"):
                    print(f"  -> {name} came back after a short drop, not notifying again")
                else:
                    e["live_since"] = now
                    e.pop("ended_at", None)
                    on_went_live(cfg, e)
        else:
            e["state"] = "offline"
            if prev.get("state") == "live":
                e["ended_at"] = now
        new[key] = e

    out = {"updated_at": status.get("updated_at"), "heartbeat": status.get("heartbeat"), "streamers": new}
    # Only rewrite the file when something real changed, plus one heartbeat a day
    # (keeps the repo active so GitHub never pauses the schedule).
    today = now[:10]
    if new != old or status.get("heartbeat") != today:
        out["updated_at"] = now
        out["heartbeat"] = today
        if store.enabled():
            store.put_json("state/status.json", out)
            print("status saved to private storage")
        else:
            save_json(STATUS_FILE, out)
            print("status.json updated")
    else:
        print("no changes")


def on_went_live(cfg, e):
    if cfg.get("email", {}).get("on_live", True):
        lines = [f"<b>{e['name']}</b> just went live on {e['platform'].title()}."]
        if e.get("title"):
            lines.append(f"“{e['title']}”")
        if e["auto_clip"]:
            lines.append("Auto-clipping has started. You'll get another email when clips are ready.")
        if dashboard_url():
            lines.append(f"<a href='{dashboard_url()}'>Open your dashboard</a>")
        send_email(f"🔴 {e['name']} is LIVE", email_card(f"🔴 {e['name']} is live", lines, "Watch now", live_url(e["url"])))
    if e["auto_clip"]:
        dispatch_clipper(e["name"], e["url"])


if __name__ == "__main__":
    sys.exit(main())
