"""Local archive server. Run: uvicorn app:app --host 127.0.0.1 --port 8787"""
import json
import os
import threading

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

import db
import tags_api
from media import download_pending
from parser import next_cursor, parse_posts

ROOT = os.path.dirname(os.path.abspath(__file__))
MEDIA_DIR = os.environ.get("ARCHIVE_MEDIA", os.path.join(db.DATA_DIR, "media"))
VIEWER_DIR = os.path.join(ROOT, "..", "viewer")
os.makedirs(MEDIA_DIR, exist_ok=True)

app = FastAPI(title="bookmark-archive")
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(chrome-extension://.*|https://(x|twitter)\.com)$",
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(tags_api.router)
_dl_lock = threading.Lock()
tags_api.backfill_people(db.connect())


def _kick_downloads():
    if not _dl_lock.acquire(blocking=False):
        return  # a download pass is already running

    def run():
        try:
            conn = db.connect()
            download_pending(conn, MEDIA_DIR)
        finally:
            _dl_lock.release()

    threading.Thread(target=run, daemon=True).start()


@app.post("/ingest")
def ingest(payload: dict):
    """Body: {"source": "bookmarks", "body": <raw GraphQL JSON>}"""
    body = payload.get("body", payload)
    posts = parse_posts(body)
    conn = db.connect()
    new = sum(db.upsert_post(conn, p) for p in posts)
    for p in posts:
        tags_api.add_people(conn, p["id"], p["author_handle"], p["text"])
    conn.commit()
    if posts:
        _kick_downloads()
    return {"seen": len(posts), "new": new, "cursor": next_cursor(body)}


@app.get("/api/stats")
def stats():
    c = db.connect()
    q = lambda s: c.execute(s).fetchone()[0]  # noqa: E731
    return {
        "posts": q("SELECT COUNT(*) FROM posts WHERE id NOT IN "
                   "(SELECT id FROM hidden_posts)"),
        "hidden": q("SELECT COUNT(*) FROM hidden_posts WHERE id IN (SELECT id FROM posts)"),
        "media": q("SELECT COUNT(*) FROM media"),
        "media_downloaded": q("SELECT COUNT(*) FROM media WHERE local_path IS NOT NULL"),
        "tagged": q("SELECT COUNT(*) FROM posts WHERE tagged_at IS NOT NULL"),
        "filed": q("SELECT COUNT(*) FROM posts WHERE filed_at IS NOT NULL"),
    }


@app.get("/api/folders")
def folders():
    c = db.connect()
    rows = c.execute(
        """SELECT COALESCE(folder,'Unsorted') f, subfolder s, COUNT(*) n
           FROM posts WHERE id NOT IN (SELECT id FROM hidden_posts)
           GROUP BY f, s ORDER BY n DESC"""
    ).fetchall()
    rules = {r["folder"]: r["rule"] for r in c.execute("SELECT * FROM rulebook")}
    out: dict = {}
    for r in rows:
        d = out.setdefault(r["f"], {"name": r["f"], "count": 0, "subs": [],
                                    "rule": rules.get(r["f"])})
        d["count"] += r["n"]
        if r["s"]:
            d["subs"].append({"name": r["s"], "count": r["n"]})
    return sorted(out.values(), key=lambda d: -d["count"])


def _row(r, media, tags):
    return {
        "id": r["id"], "url": r["url"], "handle": r["author_handle"],
        "name": r["author_name"], "text": r["text"], "created_at": r["created_at"],
        "folder": r["folder"], "subfolder": r["subfolder"],
        "tags": tags.get(r["id"], []),
        "media": media.get(r["id"], []),
    }


@app.get("/api/posts")
def posts(
    folder: str | None = None,
    sub: str | None = None,
    q: str | None = None,
    handle: str | None = None,
    tag: list[str] = Query(default=[]),
    hidden: bool = False,
    limit: int = Query(60, le=200),
    offset: int = 0,
):
    c = db.connect()
    where, args = [], []
    if folder == "Unsorted":
        where.append("folder IS NULL")
    elif folder:
        where.append("folder = ?")
        args.append(folder)
    if sub:
        where.append("subfolder = ?")
        args.append(sub)
    if handle:
        where.append("author_handle = ?")
        args.append(handle)
    for t in tag:  # several tags: a post must have all of them
        where.append("id IN (SELECT post_id FROM post_tags WHERE tag=? "
                     "AND source!='removed')")
        args.append(t)
    if q:
        for term in q.split():
            where.append("(text LIKE ? OR author_handle LIKE ? OR author_name LIKE ?"
                         " OR id IN (SELECT post_id FROM post_tags WHERE tag LIKE ?"
                         " AND source!='removed'))")
            args += [f"%{term}%"] * 4
    # Hidden posts only show up in the Hidden list.
    where.append(("" if hidden else "NOT ") + "id IN (SELECT id FROM hidden_posts)")
    sql = "SELECT * FROM posts"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CAST(id AS INTEGER) DESC LIMIT ? OFFSET ?"
    rows = c.execute(sql, (*args, limit, offset)).fetchall()
    ids = [r["id"] for r in rows]
    media: dict = {}
    if ids:
        ph = ",".join("?" * len(ids))
        for m in c.execute(
            f"SELECT * FROM media WHERE post_id IN ({ph}) ORDER BY idx", ids
        ):
            src = f"/media/{m['local_path']}" if m["local_path"] else m["remote_url"]
            media.setdefault(m["post_id"], []).append(
                {"kind": m["kind"], "src": src})
    tags = tags_api.tags_for(c, ids)
    return [_row(r, media, tags) for r in rows]


@app.post("/api/posts/{post_id}/hide")
def hide_post(post_id: str):
    """Hide a post from normal views. Nothing is deleted."""
    c = db.connect()
    if not c.execute("SELECT 1 FROM posts WHERE id=?", (post_id,)).fetchone():
        raise HTTPException(404, "no such post")
    c.execute("INSERT OR IGNORE INTO hidden_posts (id) VALUES (?)", (post_id,))
    c.commit()
    return {"ok": True}


@app.post("/api/posts/{post_id}/unhide")
def unhide_post(post_id: str):
    c = db.connect()
    c.execute("DELETE FROM hidden_posts WHERE id=?", (post_id,))
    c.commit()
    return {"ok": True}


app.mount("/media", StaticFiles(directory=MEDIA_DIR), name="media")


@app.get("/")
def index():
    return FileResponse(os.path.join(VIEWER_DIR, "index.html"))
