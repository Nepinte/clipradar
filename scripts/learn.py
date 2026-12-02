#!/usr/bin/env python3
"""Pulls YouTube views/likes/comments for every posted Short (via Upload-Post), then learns:
  - which posting hours get the most views      -> publish.py schedules at those hours
  - which kinds of clips do best (funny, rage..) -> ranked higher in the queue
  - which streamers do best                      -> ranked higher in the queue
  - which titles worked                          -> shown to Claude so new titles copy what works
Saves everything to state/insights.json (shown on your bot screen).
"""
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

import channels
import store
from common import ROOT, load_json, parse_iso

API = "https://api.upload-post.com/api"


def fetch_metrics(clip, key):
    rid = clip["post"].get("request_id") or clip["id"]
    r = requests.get(f"{API}/uploadposts/post-analytics/{rid}", params={"platform": "youtube"},
                     headers={"Authorization": f"Apikey {key}"}, timeout=60)
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    yt = (r.json().get("platforms") or {}).get("youtube") or {}
    m = yt.get("post_metrics") or {}
    if not m and yt.get("post_metrics_error"):
        return {"url": yt.get("post_url")}, str(yt["post_metrics_error"])[:200]
    return {"views": int(m.get("views") or 0), "likes": int(m.get("likes") or 0),
            "comments": int(m.get("comments") or 0), "url": yt.get("post_url"),
            "avg_view_pct": m.get("average_view_percentage")}, None


def smoothed(groups, prior, k=3):
    return {g: (sum(v) + prior * k) / (len(v) + k) for g, v in groups.items()}


def value(x):
    """How good a post was: views, nudged by how much of the Short people watched (when YouTube reports it)."""
    m = x["metrics"]
    v = float(m.get("views") or 0)
    pct = m.get("avg_view_pct")
    try:
        pct = float(pct)
    except (TypeError, ValueError):
        return v
    return v * (0.6 + 0.8 * min(pct, 100) / 100)


def analyse(done, tz, default_hours, now, slots=None):
    slots = slots or len(default_hours) or 4
    by_hour, by_cat, by_streamer, by_day = defaultdict(list), defaultdict(list), defaultdict(list), defaultdict(list)
    for x in done:
        t = parse_iso(x["post"]["scheduled_for"]).astimezone(tz)
        v = value(x)
        by_hour[t.hour].append(v)
        by_day[t.strftime("%a")].append(v)
        by_cat[x["ai"].get("category", "hype")].append(v)
        by_streamer[x["streamer"]].append(v)
    total = sum(int(x["metrics"]["views"]) for x in done)
    avg = sum(value(x) for x in done) / len(done) if done else 0
    hour_s = smoothed(by_hour, avg)
    ranked = [h for h, _ in sorted(hour_s.items(), key=lambda kv: -kv[1]) if len(by_hour[h]) >= 2]
    best_hours = sorted((ranked[:slots] + [h for h in default_hours if h not in ranked])[:slots])
    day_s = smoothed(by_day, avg)
    best_days = [d for d, _ in sorted(day_s.items(), key=lambda kv: -kv[1]) if len(by_day[d]) >= 2][:3]
    clamp = lambda w: round(max(0.6, min(1.6, w)), 2)
    cat_w = {g: clamp(v / avg) for g, v in smoothed(by_cat, avg).items()} if avg else {}
    str_w = {g: clamp(v / avg) for g, v in smoothed(by_streamer, avg).items()} if avg else {}
    top = sorted(done, key=lambda x: -x["metrics"]["views"])
    winners = [f'"{x["ai"]["title"]}" ({x["metrics"]["views"]} views, {x["ai"].get("category")})' for x in top[:6]]
    losers = [f'"{x["ai"]["title"]}" ({x["metrics"]["views"]} views)' for x in top[-3:]] if len(top) > 8 else []
    best_cats = sorted(cat_w, key=lambda g: -cat_w[g])
    watch = [float(x["metrics"]["avg_view_pct"]) for x in done if isinstance(x["metrics"].get("avg_view_pct"), (int, float))]
    summary = "" if not done else (
        f"{len(done)} Shorts posted, average {sum(int(x['metrics']['views']) for x in done) / len(done):.0f} views"
        + (f", people watch {sum(watch) / len(watch):.0f}% of each Short on average" if watch else "") + ". "
        f"Best kinds of clips: {', '.join(best_cats[:3])}. Best days: {', '.join(best_days) or 'not enough data'}. "
        f"Top titles: {'; '.join(winners)}." + (f" Weakest titles: {'; '.join(losers)}." if losers else ""))
    return {
        "updated_at": now.isoformat(timespec="seconds"), "timezone": str(tz), "posts_measured": len(done),
        "total_views": total, "avg_views": round(total / len(done)) if done else 0, "best_hours": best_hours,
        "best_days": best_days, "avg_watch_pct": round(sum(watch) / len(watch)) if watch else None, "learned": bool(ranked),
        "hours": {str(h): {"avg": round(sum(v) / len(v)), "n": len(v)} for h, v in sorted(by_hour.items())},
        "weekdays": {d: {"avg": round(sum(v) / len(v)), "n": len(v)} for d, v in by_day.items()},
        "categories": {g: {"avg": round(sum(v) / len(v)), "n": len(v), "weight": cat_w.get(g, 1)} for g, v in by_cat.items()},
        "streamers": {g: {"avg": round(sum(v) / len(v)), "n": len(v), "weight": str_w.get(g, 1)} for g, v in by_streamer.items()},
        "category_weight": cat_w, "streamer_weight": str_w,
        "top": [{"title": x["ai"]["title"], "views": x["metrics"]["views"], "url": x["post"].get("url"),
                 "streamer": x["streamer"], "category": x["ai"].get("category")} for x in top[:8]],
        "summary": summary,
    }


def main():
    key = os.environ.get("UPLOADPOST_API_KEY", "").strip()
    if not (store.enabled() and key):
        print("Learning is off: needs R2 storage + UPLOADPOST_API_KEY.")
        return
    c = (load_json(ROOT / "config.json", {}) or {}).get("posting", {})
    tz = ZoneInfo(c.get("timezone", "America/New_York"))
    default_hours = c.get("default_hours", [12, 15, 18, 21])
    now = datetime.now(timezone.utc)
    clips = store.all_clips(1000)

    # 1) refresh stats
    for x in clips:
        p = x.get("post", {})
        when = parse_iso(p.get("scheduled_for"))
        if p.get("status") not in ("scheduled", "posted") or not when or now < when + timedelta(hours=1):
            continue
        last = parse_iso((x.get("metrics") or {}).get("checked_at"))
        if now - when > timedelta(days=14) and last:
            continue  # stats are settled
        if last and now - last < timedelta(hours=5):
            continue
        m, err = fetch_metrics(x, key)
        if m is None:
            print(f"stats failed for {x['id']}: {err}")
            continue
        x["metrics"] = {**(x.get("metrics") or {}), **{k: v for k, v in m.items() if k != "url" and v is not None},
                        "checked_at": now.isoformat(timespec="seconds")}
        if m.get("url"):
            p["url"], p["status"] = m["url"], "posted"
        if err:
            x["metrics"]["error"] = err
        x["post"] = p
        store.save_clip(x)
        print(f"{x['metrics'].get('views', '?'):>7} views · {x['ai']['title']}")

    # 2) learn: overall and for each of your channels
    done = [x for x in clips if (x.get("metrics") or {}).get("views") is not None
            and parse_iso(x["post"].get("scheduled_for"))
            and now - parse_iso(x["post"]["scheduled_for"]) > timedelta(hours=20)]
    default_id = (channels.all_channels() or [{"id": "default"}])[0]["id"]
    per = {}
    for ch in channels.all_channels():
        mine = [x for x in done if (x.get("channel") or default_id) == ch["id"]]
        per[ch["id"]] = {"name": ch.get("name"), **analyse(mine, tz, ch.get("hours") or default_hours, now, int(ch.get("max_per_day", 5)))}
    overall = analyse(done, tz, default_hours, now)
    insights = {**overall, "channels": per}
    store.put_json("state/insights.json", insights)
    for cid, i in per.items():
        if i["posts_measured"]:
            print(f"[{i['name']}] {i['posts_measured']} posts · best hours {i['best_hours']} · avg {i['avg_views']} views")
    print(f"learned from {len(done)} posts overall")


if __name__ == "__main__":
    sys.exit(main())
