"""Private storage on Cloudflare R2 (S3-compatible).

Turned on when these GitHub secrets exist: R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET.
Layout in the bucket:
  state/status.json      who is live (written by the watcher)
  state/insights.json    what performs best on YouTube (written by learn.py)
  meta/<clip_id>.json    one file per clip: AI score, title, post status, views
  media/<clip_id>/wide.mp4, media/<clip_id>/vertical.mp4
Clip ids start with an inverted timestamp so a plain listing returns the newest clips first.
"""
import json
import os
import time

_client = None


def enabled():
    return all(os.environ.get(k, "").strip() for k in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"))


def bucket():
    return os.environ["R2_BUCKET"].strip()


def client():
    global _client
    if _client is None:
        import boto3
        from botocore.config import Config
        _client = boto3.client(
            "s3",
            endpoint_url=f"https://{os.environ['R2_ACCOUNT_ID'].strip()}.r2.cloudflarestorage.com",
            aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"].strip(),
            aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"].strip(),
            region_name="auto",
            config=Config(retries={"max_attempts": 5, "mode": "standard"}),
        )
    return _client


def get_json(key, default=None):
    try:
        body = client().get_object(Bucket=bucket(), Key=key)["Body"].read()
        return json.loads(body)
    except Exception as e:
        if "NoSuchKey" not in str(e) and "404" not in str(e):
            print(f"[store] read {key} failed: {e}")
        return default


def put_json(key, data):
    client().put_object(Bucket=bucket(), Key=key, ContentType="application/json",
                        CacheControl="no-store", Body=json.dumps(data, ensure_ascii=False, indent=1).encode())


def upload(key, path, content_type="video/mp4"):
    client().upload_file(str(path), bucket(), key, ExtraArgs={"ContentType": content_type})


def download(key, path):
    client().download_file(bucket(), key, str(path))


def delete(key):
    client().delete_object(Bucket=bucket(), Key=key)


def list_keys(prefix, limit=1000):
    keys, token = [], None
    while len(keys) < limit:
        kw = {"Bucket": bucket(), "Prefix": prefix, "MaxKeys": min(1000, limit - len(keys))}
        if token:
            kw["ContinuationToken"] = token
        r = client().list_objects_v2(**kw)
        keys += [o["Key"] for o in r.get("Contents", [])]
        if not r.get("IsTruncated"):
            break
        token = r["NextContinuationToken"]
    return keys


def new_clip_id(peak_unix, streamer_slug):
    inv = 9_999_999_999 - int(peak_unix)
    return f"{inv:010d}_{streamer_slug}_{time.strftime('%Y%m%d-%H%M%S', time.gmtime(peak_unix))}"


def all_clips(limit=400):
    return [m for m in (get_json(k) for k in list_keys("meta/", limit)) if m]


def save_clip(meta):
    put_json(f"meta/{meta['id']}.json", meta)


class Job:
    """Live progress of one bot job (a video or a live stream), shown on the bot screen.
    Stages: found -> download/recording -> moments -> ai -> clips -> post -> done"""

    def __init__(self, kind, creator, title, url, source, **extra):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        safe = "".join(ch if ch.isalnum() else "-" for ch in creator.lower())[:30]
        self.id = f"{9_999_999_999 - int(now.timestamp()):010d}_{safe}"
        self.data = {"id": self.id, "kind": kind, "creator": creator, "title": title, "url": url, "source": source,
                     "started": now.isoformat(timespec="seconds"), "stage": "found", "steps": {"found": now.isoformat(timespec="seconds")},
                     "status": "running", "clips": 0, "rejected": 0, "checked": 0, "log": [], **extra}
        self.save()

    def _now(self):
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def step(self, stage, note=""):
        self.data["stage"] = stage
        self.data["steps"].setdefault(stage, self._now())
        if note:
            self.note(note, save=False)
        self.save()

    def note(self, text, save=True):
        self.data["log"] = (self.data["log"] + [[self._now(), text]])[-30:]
        self.data["updated"] = self._now()
        if save:
            self.save()

    def update(self, **kw):
        self.data.update(kw)
        self.save()

    def finish(self, status="done", note=""):
        self.data["status"] = status
        self.data["steps"].setdefault("done", self._now())
        self.step("done", note)

    def save(self):
        self.data["updated"] = self._now()
        if enabled():
            try:
                put_json(f"jobs/{self.id}.json", self.data)
            except Exception as e:
                print(f"[job] save failed: {e}")
