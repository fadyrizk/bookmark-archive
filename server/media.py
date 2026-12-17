"""Download media for posts that do not have a local copy yet."""
import os
import re
import time

import requests

HOSTS = re.compile(r"^https://(pbs|video)\.twimg\.com/")


def _ext(url: str, kind: str) -> str:
    path = url.split("?")[0]
    ext = os.path.splitext(path)[1].lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".mp4"):
        return ext
    return ".mp4" if kind != "photo" else ".jpg"


def download_pending(conn, media_dir: str, limit: int = 500) -> int:
    rows = conn.execute(
        "SELECT id,post_id,idx,kind,remote_url FROM media "
        "WHERE local_path IS NULL LIMIT ?", (limit,)
    ).fetchall()
    done = 0
    for r in rows:
        if not HOSTS.match(r["remote_url"]):
            continue  # only fetch from X's media CDNs
        rel = f"{r['post_id']}/{r['idx']}{_ext(r['remote_url'], r['kind'])}"
        dest = os.path.join(media_dir, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            resp = requests.get(r["remote_url"], timeout=30, stream=True)
            resp.raise_for_status()
            with open(dest + ".part", "wb") as f:
                for chunk in resp.iter_content(1 << 16):
                    f.write(chunk)
            os.replace(dest + ".part", dest)
        except requests.RequestException:
            continue  # retried on the next ingest
        conn.execute("UPDATE media SET local_path=? WHERE id=?", (rel, r["id"]))
        conn.commit()
        done += 1
        time.sleep(0.05)
    return done
