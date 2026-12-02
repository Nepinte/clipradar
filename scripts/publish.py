#!/usr/bin/env python3
"""Posts the best queued clips to YouTube Shorts through Upload-Post, scheduled at the
hours that have worked best for your channel (learned by learn.py).

Needs secrets: UPLOADPOST_API_KEY, UPLOADPOST_USER (your Upload-Post profile name) and the R2 secrets.
"""
import hashlib
import os
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

import store
from common import ROOT, load_json, parse_iso

API = "https://api.upload-post.com/api"


def cfg():
    c = {"enabled": True, "timezone": "America/New_York", "max_per_day": 3, "min_hours_between_posts": 2,
         "default_hours": [12, 15, 18, 21], "try_new_hours_percent": 20, "post_within_hours": 36,
         "youtube_category_id": "20", "credit_streamer": True}
    c.update((load_json(ROOT / "config.json", {}) or {}).get("posting", {}))
    return c


def make_slots(now, tz, best_hours, c, days=2):
    """Candidate posting times in the next `days` days, at the best hours (+ a few new hours to test)."""
    slots = []
    local_now = now.astimezone(tz)
    for d in range(days + 1):
        day = (local_now + timedelta(days=d)).date()
        hours = [(h, False) for h in best_hours]
        rnd = random.Random(f"{day}-explore")
        if rnd.random() * 100 < float(c["try_new_hours_percent"]):
            new = [h for h in range(9, 24) if h not in best_hours]
            if new:
                hours.append((rnd.choice(new), True))
        for h, explore in hours:
            minute = 3 + int(hashlib.md5(f"{day}{h}".encode()).hexdigest(), 16) % 20  # avoid exact :00
            t = datetime(day.year, day.month, day.day, h, minute, tzinfo=tz)
            if now + timedelta(minutes=15) <= t <= now + timedelta(hours=48):
                slots.append((t, explore))
    return sorted(slots)


def description(clip, c):
    a = clip["ai"]
    parts = [a.get("description", "").strip()]
    if c.get("credit_streamer") and clip.get("source_url"):
        if clip.get("kind") == "video":
            parts.append(f"🎥 Full video by {clip['streamer']}: {clip['source_url']}")
        else:
            parts.append(f"🎥 {clip['streamer']} live on {clip['platform'].title()}: {clip['source_url']}")
    tags = " ".join("#" + h for h in a.get("hashtags", []) if h)
    if tags:
        parts.append(tags)
    return "\n\n".join(p for p in parts if p)[:4900]


def upload(clip, when, c, key, user):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "short.mp4"
        store.download(clip["files"]["vertical"], path)
        title = clip["ai"]["title"][:95]
        data = [("user", user), ("platform[]", "youtube"), ("title", title), ("youtube_title", title),
                ("youtube_description", description(clip, c)), ("privacyStatus", "public"),
                ("categoryId", str(c["youtube_category_id"])), ("selfDeclaredMadeForKids", "false"),
                ("scheduled_date", when.strftime("%Y-%m-%dT%H:%M:%S")), ("timezone", c["timezone"]),
                ("async_upload", "true"), ("request_id", clip["id"])]
        data += [("tags[]", h) for h in clip["ai"].get("hashtags", [])]
        with open(path, "rb") as f:
            r = requests.post(f"{API}/upload", headers={"Authorization": f"Apikey {key}"},
                              data=data, files={"video": ("short.mp4", f, "video/mp4")}, timeout=600)
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    return r.status_code, body


def main():
    key = os.environ.get("UPLOADPOST_API_KEY", "").strip()
    user = os.environ.get("UPLOADPOST_USER", "").strip()
    c = cfg()
    if not (store.enabled() and key and user and c["enabled"]):
        print("Posting is off: needs R2 storage + UPLOADPOST_API_KEY + UPLOADPOST_USER secrets, and posting.enabled.")
        return
    tz = ZoneInfo(c["timezone"])
    now = datetime.now(timezone.utc)
    clips = store.all_clips(400)
    insights = store.get_json("state/insights.json", {}) or {}
    best_hours = insights.get("best_hours") or c["default_hours"]
    cat_w, str_w = insights.get("category_weight", {}), insights.get("streamer_weight", {})

    taken = [parse_iso(x["post"]["scheduled_for"]) for x in clips
             if x.get("post", {}).get("status") in ("scheduled", "posted") and x["post"].get("scheduled_for")]
    taken = [t for t in taken if t]
    per_day = {}
    for t in taken:
        d = t.astimezone(tz).date()
        per_day[d] = per_day.get(d, 0) + 1

    queue = []
    for x in clips:
        if x.get("post", {}).get("status") != "queued" or "vertical" not in x.get("files", {}):
            continue
        start = parse_iso(x["post"].get("approved_at")) or parse_iso(x.get("created_at")) or now
        age_h = (now - start).total_seconds() / 3600
        if age_h > float(c["post_within_hours"]):
            x["post"] = {"status": "expired", "note": "too old to post"}
            store.save_clip(x)
            continue
        rank = x["ai"]["score"] * cat_w.get(x["ai"].get("category"), 1.0) * str_w.get(x["streamer"], 1.0)
        queue.append((rank, x))
    queue.sort(key=lambda r: -r[0])
    print(f"{len(queue)} clip(s) waiting, best hours {best_hours} ({c['timezone']}), {len(taken)} already scheduled/posted")

    gap = timedelta(hours=float(c["min_hours_between_posts"]))
    slots = make_slots(now, tz, best_hours, c)
    for rank, clip in queue:
        pick = None
        for t, explore in slots:
            d = t.date()
            if per_day.get(d, 0) >= int(c["max_per_day"]):
                continue
            if any(abs(t - u) < gap for u in taken):
                continue
            pick = (t, explore)
            break
        if not pick:
            print("No free posting slots left in the next 48 h, the rest stays queued.")
            break
        t, explore = pick
        code, body = upload(clip, t, c, key, user)
        if code in (200, 201, 202) and body.get("success", True) is not False:
            clip["post"] = {"status": "scheduled", "scheduled_for": t.astimezone(timezone.utc).isoformat(timespec="seconds"),
                            "local_time": t.strftime("%a %b %d, %I:%M %p"), "explore_hour": explore,
                            "request_id": body.get("request_id") or clip["id"], "job_id": body.get("job_id")}
            taken.append(t)
            per_day[t.date()] = per_day.get(t.date(), 0) + 1
            print(f"scheduled {t:%a %H:%M} {'(testing new hour) ' if explore else ''}· {clip['ai']['title']}")
        else:
            msg = str(body.get("message") or body.get("error") or body)[:300]
            print(f"upload failed ({code}): {msg}")
            if code == 429:
                print("Upload-Post limit reached (free plan = 10 uploads/month). Clips stay queued.")
                break
            clip["post"] = {"status": "failed", "error": msg, "at": now.isoformat(timespec="seconds")}
        store.save_clip(clip)


if __name__ == "__main__":
    sys.exit(main())
