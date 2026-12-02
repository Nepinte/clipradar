#!/usr/bin/env python3
"""Watches YouTube channels (entries in streamers.json with "videos": true) for new uploads,
ranks them by how fast they are getting views, and starts clip_video.yml for the hottest ones.
"""
import json
import os
import re
import subprocess
import sys

import requests
from datetime import datetime, timedelta, timezone

import store
from common import ROOT, load_json, now_iso, parse_iso, platform_of, repo, run, save_json, ytdlp_base

LOCAL_STATE = ROOT / "docs" / "videos.json"


def defaults():
    c = {"max_age_hours": 72, "min_minutes": 2, "max_minutes": 180, "max_clipped_per_day": 4,
         "min_views_per_hour": 0, "latest_per_channel": 6,
         "trending": {"enabled": True, "region": "US", "categories": [], "every_hours": 3, "per_run": 1,
                      "rank_by": "views", "max_per_day": 8, "min_views_per_hour": 0}}
    user = (load_json(ROOT / "config.json", {}) or {}).get("videos", {})
    c.update({k: v for k, v in user.items() if k != "trending"})
    c["trending"].update(user.get("trending", {}))
    return c


def iso_minutes(d):
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    if not m:
        return 0
    dd, h, mi, se = (int(x or 0) for x in m.groups())
    return dd * 1440 + h * 60 + mi + se / 60


def trending_us(c, seen, now):
    """YouTube's official most-popular list for a region (needs a free YOUTUBE_API_KEY)."""
    key, t = os.environ.get("YOUTUBE_API_KEY", "").strip(), c["trending"]
    if not (key and t.get("enabled")):
        return []
    out = []
    for cat in t.get("categories") or [None]:
        params = {"part": "snippet,statistics,contentDetails", "chart": "mostPopular", "regionCode": t["region"],
                  "maxResults": 25, "key": key}
        if cat:
            params["videoCategoryId"] = cat
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", params=params, timeout=30)
        if r.status_code != 200:
            print(f"  trending ({cat}) failed: HTTP {r.status_code} {r.text[:150]}")
            continue
        for v in r.json().get("items", []):
            vid = v["id"]
            if vid in seen and seen[vid].get("status") in ("clipped", "skipped"):
                continue
            up = parse_iso(v["snippet"]["publishedAt"].replace("Z", "+00:00"))
            views = int(float(v.get("statistics", {}).get("viewCount") or 0))
            age_h = max(0.5, (now - up).total_seconds() / 3600) if up else 999
            mins = iso_minutes(v.get("contentDetails", {}).get("duration"))
            rec = seen.setdefault(vid, {"channel": v["snippet"]["channelTitle"], "first_seen": now_iso(), "source": "trending"})
            rec.update(title=v["snippet"]["title"], views=views, uploaded=up.isoformat() if up else None)
            if age_h > float(c["max_age_hours"]) or not (float(c["min_minutes"]) <= mins <= float(c["max_minutes"])):
                continue
            vph = views / age_h
            rec["views_per_hour"] = round(vph)
            if vph >= float(t["min_views_per_hour"]):
                rank = views if t.get("rank_by") == "views" else vph
                out.append((rank, vid, {"name": v["snippet"]["channelTitle"]}, "trending"))
    return out


def channel_videos_url(url):
    u = url.strip().rstrip("/")
    for tail in ("/live", "/videos", "/featured", "/streams", "/shorts"):
        if u.endswith(tail):
            u = u[: -len(tail)]
    return u + "/videos"


def latest_ids(url, n):
    p = run(ytdlp_base() + ["--flat-playlist", "--playlist-end", str(n), "--print", "%(id)s", channel_videos_url(url)],
            timeout=120)
    ids = [l.strip() for l in p.stdout.splitlines() if l.strip() and l.strip() != "NA"]
    if not ids:
        print(f"  could not list videos: {(p.stderr or '').strip()[-200:]}")
    return ids


def video_info(vid):
    p = run(ytdlp_base() + ["--skip-download", "--print",
                            "%(title)s\t%(view_count)s\t%(timestamp)s\t%(duration)s\t%(live_status)s",
                            f"https://www.youtube.com/watch?v={vid}"], timeout=120)
    if p.returncode != 0 or not p.stdout.strip():
        return None
    t, v, ts, d, live = (p.stdout.strip().splitlines()[-1].split("\t") + [""] * 5)[:5]
    num = lambda x: float(x) if x not in ("", "NA", "None") else None
    return {"title": t, "views": num(v) or 0, "timestamp": num(ts), "duration": num(d), "live_status": live}


def main():
    c = defaults()
    channels = [s for s in (load_json(ROOT / "streamers.json", []) or [])
                if s.get("videos") and platform_of(s["url"]) == "youtube"]
    state = (store.get_json("state/videos.json", {}) if store.enabled() else load_json(LOCAL_STATE, {})) or {}
    seen = state.setdefault("videos", {})
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    clipped_today = sum(1 for v in seen.values() if (v.get("clipped_at") or "").startswith(today))

    candidates = []
    for ch in channels:
        print(f"{ch['name']}:")
        for vid in latest_ids(ch["url"], int(c["latest_per_channel"])):
            if vid in seen and seen[vid].get("status") in ("clipped", "skipped"):
                continue
            info = video_info(vid)
            if not info:
                continue
            up = datetime.fromtimestamp(info["timestamp"], timezone.utc) if info["timestamp"] else None
            age_h = (now - up).total_seconds() / 3600 if up else None
            rec = seen.setdefault(vid, {"channel": ch["name"], "first_seen": now_iso()})
            rec.update(title=info["title"], views=info["views"], uploaded=up.isoformat() if up else None)
            mins = (info["duration"] or 0) / 60
            if info["live_status"] in ("is_live", "is_upcoming"):
                continue  # live streams are handled by the live watcher
            if age_h is None or age_h > float(c["max_age_hours"]):
                rec["status"] = "skipped"; rec["why"] = "too old"
                continue
            if not (float(c["min_minutes"]) <= mins <= float(c["max_minutes"])):
                rec["status"] = "skipped"; rec["why"] = f"length {mins:.0f} min"
                continue
            vph = info["views"] / max(age_h, 0.5)
            rec["views_per_hour"] = round(vph)
            print(f"  {vph:>9,.0f} views/h · {age_h:4.1f} h old · {info['title'][:60]}")
            if vph >= float(c["min_views_per_hour"]):
                candidates.append((vph, vid, ch, "channel"))

    t = c["trending"]
    last = parse_iso(state.get("last_trending_run"))
    trend = []
    if last and now - last < timedelta(hours=float(t["every_hours"]) - 0.25):
        print(f"US trending: next check in {(last + timedelta(hours=float(t['every_hours'])) - now).total_seconds() / 60:.0f} min")
    else:
        trend = trending_us(c, seen, now)
        if os.environ.get("YOUTUBE_API_KEY", "").strip() and t.get("enabled"):
            state["last_trending_run"] = now_iso()
        trend_today = sum(1 for v in seen.values() if v.get("source") == "trending" and (v.get("clipped_at") or "").startswith(today))
        trend = sorted(trend, key=lambda x: -x[0])[:max(0, min(int(t["per_run"]), int(t["max_per_day"]) - trend_today))]
        for rank, vid, ch, _ in trend:
            print(f"US trending pick: {seen[vid]['title'][:60]} ({seen[vid]['views']:,} views, {ch['name']})")

    slots = max(0, int(c["max_clipped_per_day"]) - clipped_today)
    candidates.sort(key=lambda x: -x[0])
    for vph, vid, ch, source in candidates[:slots] + trend:
        url = f"https://www.youtube.com/watch?v={vid}"
        if repo():
            p = run(["gh", "workflow", "run", "clip_video.yml", "-R", repo(), "-f", f"name={ch['name']}", "-f", f"url={url}", "-f", f"source={source}"],
                    timeout=60)
            ok = p.returncode == 0
            print(f"start clipping ({vph:,.0f} views/h): {seen[vid]['title'][:60]} -> {'ok' if ok else p.stderr.strip()}")
        else:
            ok = True
            print(f"(local) would clip {url}")
        if ok:
            seen[vid].update(status="clipped", clipped_at=now_iso())
    if not os.environ.get("YOUTUBE_API_KEY", "").strip():
        print("US trending is off: add the YOUTUBE_API_KEY secret (see SETUP.md).")
    if candidates and not slots:
        print(f"Daily limit reached ({c['max_clipped_per_day']} videos/day).")

    # forget very old entries
    cutoff = now - timedelta(days=14)
    state["videos"] = {k: v for k, v in seen.items() if (parse_iso(v.get("first_seen")) or now) > cutoff}
    state["updated_at"] = now_iso()
    if store.enabled():
        store.put_json("state/videos.json", state)
    else:
        save_json(LOCAL_STATE, state)


if __name__ == "__main__":
    sys.exit(main())
