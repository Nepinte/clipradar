"""Shared helpers: config, platforms, yt-dlp, Gmail."""
import json
import os
import re
import smtplib
import ssl
import subprocess
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS_FILE = ROOT / "docs" / "status.json"


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_iso(s):
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def platform_of(url):
    u = url.lower()
    if "twitch.tv" in u:
        return "twitch"
    if "kick.com" in u:
        return "kick"
    if "youtube.com" in u or "youtu.be" in u:
        return "youtube"
    return "other"


def live_url(url):
    """YouTube channel pages need /live to point at the current stream."""
    url = url.strip().rstrip("/")
    if platform_of(url) == "youtube" and not re.search(r"/(live|watch|shorts)\b|youtu\.be/", url):
        return url + "/live"
    return url


def twitch_channel(url):
    m = re.search(r"twitch\.tv/([A-Za-z0-9_]+)", url)
    return m.group(1).lower() if m else None


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "stream"


def ytdlp_base():
    args = ["yt-dlp", "--no-warnings", "--no-playlist", "--socket-timeout", "20"]
    cookies = os.environ.get("YTDLP_COOKIES", "").strip()
    if cookies:  # optional: Netscape cookies.txt contents, helps when YouTube blocks GitHub servers
        p = Path("/tmp/ytdlp_cookies.txt")
        if not p.exists():
            p.write_text(cookies + "\n", encoding="utf-8")
        args += ["--cookies", str(p)]
    return args


def run(cmd, timeout=None, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)


def repo():
    return os.environ.get("GITHUB_REPOSITORY", "")


def dashboard_url():
    if os.environ.get("DASHBOARD_URL", "").strip():  # e.g. your private Cloudflare address
        return os.environ["DASHBOARD_URL"].strip().rstrip("/") + "/bot.html"
    r = repo()
    if "/" not in r:
        return ""
    owner, name = r.split("/", 1)
    if name.lower() == f"{owner.lower()}.github.io":
        return f"https://{owner.lower()}.github.io/"
    return f"https://{owner.lower()}.github.io/{name}/"


def send_email(subject, html):
    user = os.environ.get("GMAIL_ADDRESS", "").strip()
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    to = os.environ.get("NOTIFY_TO", "").strip() or user
    if not user or not pw:
        print("[email] skipped: GMAIL_ADDRESS / GMAIL_APP_PASSWORD secrets not set")
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Stream Tracker <{user}>"
    msg["To"] = to
    msg.set_content(re.sub(r"<[^>]+>", "", html))
    msg.add_alternative(html, subtype="html")
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30) as s:
            s.login(user, pw)
            s.send_message(msg)
        print(f"[email] sent: {subject}")
        return True
    except Exception as e:  # never crash the run because of email
        print(f"[email] FAILED: {e}")
        return False


def email_card(title, lines, button_text=None, button_url=None):
    body = "".join(f"<p style='margin:6px 0;color:#333'>{l}</p>" for l in lines)
    btn = ""
    if button_url:
        btn = (f"<p style='margin-top:18px'><a href='{button_url}' style='background:#7c3aed;color:#fff;"
               f"padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600'>{button_text}</a></p>")
    return (f"<div style='font-family:Arial,sans-serif;max-width:520px;padding:20px;border:1px solid #eee;"
            f"border-radius:12px'><h2 style='margin:0 0 10px'>{title}</h2>{body}{btn}</div>")
