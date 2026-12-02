"""Claude judges each candidate moment and writes the YouTube Shorts title, description and hashtags.

Needs the ANTHROPIC_API_KEY secret. Without it, a simple built-in fallback is used.
"""
import json
import os
import re

CATEGORIES = ["funny", "rage", "clutch", "shocking", "wholesome", "hype", "fail", "story", "boring"]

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
