"""Claude judges each candidate moment and writes the YouTube Shorts title, description and hashtags.

Needs the ANTHROPIC_API_KEY secret. Without it, a simple built-in fallback is used.
"""
import json
import os
import re

CATEGORIES = ["funny", "rage", "clutch", "shocking", "wholesome", "hype", "fail", "story", "inspiring", "advice", "wisdom", "hot take", "boring"]

SYSTEM = """You are the head editor of a YouTube Shorts clipping channel. You look at short moments \
from live streams and decide which ones will get views as a Short.

Rate each moment 0-10 for how likely it is to make a viewer stop scrolling and watch to the end:
10 = laugh-out-loud funny, crazy reaction, unbelievable moment or quote everyone will share
7-8 = clearly entertaining, a good Short
5-6 = okay, only if nothing better
0-4 = boring, no context, nothing happens, mostly silence or game noise, ads, or offensive for no reason

Write titles like top clipping channels: short (under 60 characters), specific to what happens, \
creates curiosity, uses the streamer's name when it helps. No fake claims about things that did not \
happen, no ALL CAPS sentences, max 1 emoji. Hashtags: 3 to 6, relevant, lowercase, no spaces.

Answer with ONLY a JSON object, no other text."""


def enabled():
    return bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())


def _prompt(m, insights_summary):
    chat = "\n".join(f"- {c}" for c in (m.get("chat_sample") or [])[:25]) or "(no chat data)"
    src = "YouTube video" if m.get("kind") == "video" else f"live stream on {m['platform']}"
    return f"""Creator: {m['streamer']} ({src}{', currently trending in the US' if m.get('origin') == 'trending' else ''})
Title of the {'video' if m.get('kind') == 'video' else 'stream'}: {m.get('stream_title') or 'unknown'}
Why the bot flagged it: {m['why']} (hype score {m['score']}, {m['length']}s clip)

What was said in the clip (auto transcript, may have errors):
\"\"\"{m.get('transcript') or '(nothing clear was said)'}\"\"\"

Chat messages during the moment:
{chat}

The YouTube channel this Short would be posted on: {m.get('channel_name') or 'clips channel'}
What this channel is about: {m.get('channel_about') or 'entertaining clips'}
Rate the moment for THIS channel's audience.

What has worked on this channel so far:
{insights_summary or 'No data yet.'}

Return JSON:
{{"score": 0-10,
  "category": one of {CATEGORIES},
  "reason": "one short sentence on why",
  "title": "YouTube Shorts title",
  "description": "1-2 sentence description for the Short",
  "hashtags": ["...", "..."]}}"""


def judge(meta, model="claude-sonnet-5-5", insights_summary=""):
    """Returns dict with score/category/reason/title/description/hashtags. Never raises."""
    if not enabled():
        return fallback(meta)
    try:
        import anthropic
        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=model, max_tokens=600, system=SYSTEM,
            messages=[{"role": "user", "content": _prompt(meta, insights_summary)}],
        )
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
        out = {
            "score": float(max(0, min(10, float(data.get("score", 0))))),
            "category": data.get("category") if data.get("category") in CATEGORIES else "hype",
            "reason": str(data.get("reason", ""))[:200],
            "title": clean_title(data.get("title") or meta["streamer"]),
            "description": str(data.get("description", ""))[:600],
            "hashtags": [re.sub(r"[^\w]", "", h.lower()) for h in data.get("hashtags", []) if h][:6],
            "by": model,
        }
        return out
    except Exception as e:
        print(f"[ai] Claude failed, using fallback: {e}")
        return fallback(meta)


def clean_title(t):
    t = re.sub(r"[<>]", "", str(t)).strip().strip('"')
    return t[:95]


def fallback(meta):
    words = (meta.get("transcript") or "").split()
    quote = " ".join(words[:8])
    title = f'{meta["streamer"]}: "{quote}..."' if len(words) >= 4 else f'{meta["streamer"]} can\'t believe this'
    return {
        "score": round(min(10, 4 + float(meta.get("score", 0))), 1),
        "category": "funny" if "chat" in meta.get("why", "") else "hype",
        "reason": "picked by loudness/chat spike (no AI key set)",
        "title": clean_title(title),
        "description": f"{meta['streamer']} live moment.",
        "hashtags": [re.sub(r"[^\w]", "", meta["streamer"].lower()), "streamer", "clips", "funny"],
        "by": "fallback",
    }


TALK_SYSTEM = """You are the head editor of a YouTube Shorts channel. You read the transcript of a long video and \
pick the moments that will work as standalone Shorts for this channel.

A great moment: makes complete sense on its own without the rest of the video, has one clear idea, story, joke or \
quote, starts strong in the first 2 seconds (no "so, um, as I was saying"), and ends on a punchline, conclusion or \
strong line. It must be between 20 and 58 seconds long.

Never invent quotes or facts. Titles must describe what is actually said. Answer with ONLY a JSON object."""


def pick_moments(lines, info, channel, n=4, model="claude-sonnet-5-5", insights_summary="", replay_hint=""):
    """lines: [(start_sec, end_sec, text)] for the whole video. Returns a list of moments (dicts) or []."""
    if not enabled() or not lines:
        return []
    def ts(t):
        return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}" if t >= 3600 else f"{int(t // 60)}:{int(t % 60):02d}"
    text = "\n".join(f"[{ts(a)}] {t.strip()}" for a, b, t in lines if t.strip())
    if len(text) > 180_000:  # keep very long videos within limits
        text = text[:180_000]
    prompt = f"""Channel: {channel.get('name')}
What the channel is about: {channel.get('about')}
Video: "{info.get('title', '')}" by {info.get('channel', '')} ({int((info.get('duration') or 0) // 60)} min)
{('Parts viewers rewatch the most (YouTube most-replayed): ' + replay_hint) if replay_hint else ''}

What has worked on this channel so far:
{insights_summary or 'No data yet.'}

Transcript (timestamps are when each line starts):
{text}

Pick up to {n} of the best moments for this channel. Return JSON:
{{"moments": [{{"start": seconds, "end": seconds, "score": 0-10,
  "category": one of {CATEGORIES}, "reason": "one short sentence",
  "title": "Shorts title under 60 characters", "description": "1-2 sentences", "hashtags": ["..."]}}]}}
Only include moments scoring 6 or more. Use exact seconds from the timestamps."""
    try:
        import anthropic
        msg = anthropic.Anthropic().messages.create(model=model, max_tokens=2500, system=TALK_SYSTEM,
                                                   messages=[{"role": "user", "content": prompt}])
        raw = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
        out = []
        for m in data.get("moments", []):
            a, b = float(m["start"]), float(m["end"])
            if not (15 <= b - a <= 62):
                continue
            out.append({"start": a, "end": min(b, a + 59), "ai": {
                "score": float(max(0, min(10, float(m.get("score", 0))))),
                "category": m.get("category") if m.get("category") in CATEGORIES else "advice",
                "reason": str(m.get("reason", ""))[:200], "title": clean_title(m.get("title") or info.get("title", "")),
                "description": str(m.get("description", ""))[:600],
                "hashtags": [re.sub(r"[^\w]", "", h.lower()) for h in m.get("hashtags", []) if h][:6], "by": model}})
        return sorted(out, key=lambda m: -m["ai"]["score"])
    except Exception as e:
        print(f"[ai] picking moments failed: {e}")
        return []
