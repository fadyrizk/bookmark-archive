"""Export a read-only snapshot of the archive for the phone-friendly page.

Writes into snapshot/:
  posts.json        every non-hidden post with its tags and folder
  img-000.json ...  small JPEG thumbnails as data: URIs, 400 posts per file
index.html in snapshot/ is the page itself and is not touched here.

Thumbnails come from the local media folder when downloaded, otherwise from
X's image CDN at small size, and are cached in data/snapshot_cache/ so a
re-export only fetches new posts.

  .venv/bin/python pipeline/export_snapshot.py
"""
import base64
import io
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import db  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "snapshot")
CACHE = os.path.join(db.DATA_DIR, "snapshot_cache")
MEDIA_DIR = os.environ.get("ARCHIVE_MEDIA", os.path.join(db.DATA_DIR, "media"))
WIDTH, QUALITY, PER_CHUNK = 320, 50, 400


def cdn_small(url: str) -> str | None:
    if not url or not url.startswith("https://pbs.twimg.com/"):
        return None
    base = url.split("?")[0]
    stem, ext = os.path.splitext(base)
    fmt = (ext.lstrip(".") or "jpg").replace("jpeg", "jpg")
    return f"{stem}?format={fmt}&name=small"


def first_image(row, media_rows) -> tuple[str | None, str | None]:
    """(local file, remote URL) for the post's first picture or video poster."""
    m = media_rows[0] if media_rows else None
    if m and m["kind"] == "photo":
        local = os.path.join(MEDIA_DIR, m["local_path"]) if m["local_path"] else None
        return local, cdn_small(m["remote_url"])
    try:
        legacy = json.loads(row["raw_json"] or "{}").get("legacy", {})
        items = (legacy.get("extended_entities") or legacy.get("entities") or {}).get("media") or []
        return None, cdn_small(items[0].get("media_url_https")) if items else None
    except (ValueError, AttributeError, IndexError):
        return None, None


def thumb(post_id: str, local: str | None, remote: str | None) -> str | None:
    path = os.path.join(CACHE, post_id + ".jpg")
    if not os.path.exists(path):
        try:
            if local and os.path.exists(local):
                img = Image.open(local)
            elif remote:
                r = requests.get(remote, timeout=30)
                r.raise_for_status()
                img = Image.open(io.BytesIO(r.content))
            else:
                return None
            img = img.convert("RGB")
            if img.width > WIDTH:
                img = img.resize((WIDTH, round(img.height * WIDTH / img.width)),
                                 Image.LANCZOS)
            img.save(path + ".part", "JPEG", quality=QUALITY, optimize=True,
                     progressive=True)
            os.replace(path + ".part", path)
        except Exception as e:  # noqa: BLE001 - one bad image shouldn't stop the export
            print(f"  no image for {post_id}: {e}")
            return None
    with open(path, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(CACHE, exist_ok=True)
    c = db.connect()
    rows = c.execute(
        "SELECT * FROM posts WHERE id NOT IN (SELECT id FROM hidden_posts) "
        "ORDER BY CAST(id AS INTEGER) DESC").fetchall()
    media: dict = {}
    for m in c.execute("SELECT * FROM media ORDER BY post_id, idx"):
        media.setdefault(m["post_id"], []).append(m)
    tags: dict = {}
    for t in c.execute("SELECT post_id, tag, kind FROM post_tags WHERE source!='removed' "
                       "ORDER BY kind DESC, score DESC, tag"):
        tags.setdefault(t["post_id"], []).append(t["tag"])

    jobs = [(r["id"], *first_image(r, media.get(r["id"], []))) for r in rows]
    print(f"{len(rows)} posts, making thumbnails...")
    with ThreadPoolExecutor(max_workers=12) as pool:
        thumbs = dict(zip([j[0] for j in jobs], pool.map(lambda j: thumb(*j), jobs)))

    posts, chunks = [], {}
    for i, r in enumerate(rows):
        ms = media.get(r["id"], [])
        chunk = i // PER_CHUNK if thumbs.get(r["id"]) else -1
        if chunk >= 0:
            chunks.setdefault(chunk, {})[r["id"]] = thumbs[r["id"]]
        # Compact record: id, handle, name, text, date, folder, tags, media kind,
        # media count, image chunk (-1 = none), x.com url.
        posts.append([r["id"], r["author_handle"], r["author_name"], r["text"],
                      r["created_at"], r["folder"], tags.get(r["id"], []),
                      ms[0]["kind"] if ms else None, len(ms), chunk, r["url"]])

    for old in os.listdir(OUT):
        if old.startswith("img-") and old.endswith(".json"):
            os.remove(os.path.join(OUT, old))
    with open(os.path.join(OUT, "posts.json"), "w") as f:
        json.dump({"exported": __import__("datetime").date.today().isoformat(),
                   "posts": posts}, f, separators=(",", ":"))
    for n, data in chunks.items():
        with open(os.path.join(OUT, f"img-{n:03d}.json"), "w") as f:
            json.dump(data, f, separators=(",", ":"))
    size = sum(os.path.getsize(os.path.join(OUT, x)) for x in os.listdir(OUT))
    print(f"wrote {len(posts)} posts, {sum(map(len, chunks.values()))} thumbnails, "
          f"{len(chunks)} image files, {size / 1e6:.1f} MB in snapshot/")


if __name__ == "__main__":
    main()
