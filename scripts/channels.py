"""Your YouTube channels (where clips get posted). Each has its own topic, sources, schedule and learning.
Defined in config.json -> "channels". A channel posts once "uploadpost_user" is set to its Upload-Post profile name."""
import os

from common import ROOT, load_json


def all_channels():
    return [c for c in (load_json(ROOT / "config.json", {}) or {}).get("channels", []) if c.get("enabled", True)]


def get(cid):
    for c in all_channels():
        if c["id"] == cid:
            return c
    chans = all_channels()
    return chans[0] if chans else {"id": "default", "name": "My channel", "about": "", "pick": "hype", "approve": "auto",
                                   "sources": {}, "max_per_day": 3, "min_score": 6.5}


def for_streamer(settings):
    return get(settings.get("channel") or "streamers")


def for_trending():
    for c in all_channels():
        if c.get("sources", {}).get("trending"):
            return c
    return get("trending")


def profile(c):
    """Upload-Post profile for this channel. The old single UPLOADPOST_USER secret is used for the first channel."""
    user = (c.get("uploadpost_user") or "").strip()
    if not user and c is not None and all_channels() and all_channels()[0]["id"] == c["id"]:
        user = os.environ.get("UPLOADPOST_USER", "").strip()
    return user


def can_post(c):
    import store
    return bool(os.environ.get("UPLOADPOST_API_KEY", "").strip() and store.enabled() and profile(c))
