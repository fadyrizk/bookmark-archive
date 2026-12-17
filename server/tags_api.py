"""Tag list, per-post tag edits, and the background auto-tagging run."""
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import db
import tagger

router = APIRouter(prefix="/api")

_lock = threading.Lock()
_status = {"running": False, "done": 0, "total": 0, "errors": 0,
           "last_error": None, "stop": False}


def clean(tag: str) -> str:
    t = " ".join((tag or "").replace("/", " ").strip().lower().split())[:40]
    if not t:
        raise HTTPException(400, "empty tag")
    return t


# ---------- people tags (no model) ----------

def add_people(conn, post_id: str, handle: str, text: str):
    for h in tagger.people_for(handle, text):
        conn.execute(
            "INSERT OR IGNORE INTO post_tags (post_id,tag,kind,source) "
            "VALUES (?,?,'person','ai')", (post_id, h))


def backfill_people(conn):
    rows = conn.execute(
        "SELECT id,author_handle,text FROM posts WHERE id NOT IN "
        "(SELECT post_id FROM post_tags WHERE kind='person')").fetchall()
    for r in rows:
        add_people(conn, r["id"], r["author_handle"], r["text"])
    conn.commit()


def tags_for(conn, ids: list[str]) -> dict:
    out: dict = {}
    if not ids:
        return out
    ph = ",".join("?" * len(ids))
    for r in conn.execute(
            f"SELECT post_id,tag,kind,source FROM post_tags WHERE post_id IN ({ph}) "
            "AND source!='removed' ORDER BY kind DESC, score DESC, tag", ids):
        out.setdefault(r["post_id"], []).append(
            {"name": r["tag"], "kind": r["kind"], "source": r["source"]})
    return out


# ---------- tag list ----------

class TagIn(BaseModel):
    name: str
    instructions: str | None = None


@router.get("/tags")
def list_tags(people: int = 30):
    c = db.connect()
    counts = {r["tag"]: r["n"] for r in c.execute(
        "SELECT tag, COUNT(*) n FROM post_tags WHERE source!='removed' "
        "AND kind='topic' AND post_id NOT IN (SELECT id FROM hidden_posts) "
        "GROUP BY tag")}
    topics = [{"name": r["name"], "instructions": r["instructions"] or "",
               "default": tagger.default_instructions(r["name"]),
               "count": counts.pop(r["name"], 0), "kind": "topic"}
              for r in c.execute("SELECT * FROM tags ORDER BY name")]
    # Tags you typed on a post that aren't on the list yet.
    topics += [{"name": k, "instructions": "", "count": v, "kind": "topic",
                "default": tagger.default_instructions(k), "unlisted": True}
               for k, v in counts.items()]
    topics.sort(key=lambda t: (-t["count"], t["name"]))
    ppl = [{"name": r["tag"], "count": r["n"], "kind": "person"} for r in c.execute(
        "SELECT tag, COUNT(*) n FROM post_tags WHERE source!='removed' "
        "AND kind='person' AND post_id NOT IN (SELECT id FROM hidden_posts) GROUP BY tag ORDER BY n DESC LIMIT ?", (people,))]
    return {"topics": topics, "people": ppl}


@router.post("/tags")
def add_tag(t: TagIn):
    name = clean(t.name)
    c = db.connect()
    c.execute("INSERT INTO tags (name,instructions) VALUES (?,?) ON CONFLICT(name) "
              "DO UPDATE SET instructions=excluded.instructions",
              (name, (t.instructions or "").strip() or None))
    c.commit()
    return {"ok": True, "name": name}


@router.delete("/tags/{name}")
def delete_tag(name: str):
    """Take a tag off the list and off every post (your manual ones too)."""
    c = db.connect()
    c.execute("DELETE FROM tags WHERE name=?", (name,))
    c.execute("DELETE FROM post_tags WHERE tag=? AND kind='topic'", (name,))
    c.commit()
    return {"ok": True}


@router.post("/tags/suggest")
def suggest():
    c = db.connect()
    samples = [r["text"] for r in c.execute(
        "SELECT text FROM posts WHERE length(text) > 30 ORDER BY RANDOM() LIMIT 120")]
    existing = [r["name"] for r in c.execute("SELECT name FROM tags")]
    if not samples:
        raise HTTPException(400, "no posts yet")
    try:
        return {"tags": tagger.suggest_tags(samples, existing)}
    except tagger.TaggerError as e:
        raise HTTPException(502, str(e))


# ---------- tags on one post ----------

class PostTagIn(BaseModel):
    tag: str


@router.post("/posts/{post_id}/tags")
def add_post_tag(post_id: str, t: PostTagIn):
    name = t.tag.strip()
    kind = "person" if name.startswith("@") else "topic"
    name = name.lower() if kind == "person" else clean(name)
    c = db.connect()
    if not c.execute("SELECT 1 FROM posts WHERE id=?", (post_id,)).fetchone():
        raise HTTPException(404, "no such post")
    c.execute("INSERT INTO post_tags (post_id,tag,kind,source) VALUES (?,?,?,'manual') "
              "ON CONFLICT(post_id,tag) DO UPDATE SET source='manual'",
              (post_id, name, kind))
    c.commit()
    return tags_for(c, [post_id]).get(post_id, [])


@router.delete("/posts/{post_id}/tags/{tag}")
def remove_post_tag(post_id: str, tag: str):
    c = db.connect()
    # Remember the removal so auto-tagging won't add it back.
    c.execute("UPDATE post_tags SET source='removed' WHERE post_id=? AND tag=?",
              (post_id, tag))
    c.commit()
    return tags_for(c, [post_id]).get(post_id, [])


# ---------- auto-tagging ----------

class RunIn(BaseModel):
    scope: str = "new"        # new | all | tag
    tag: str | None = None    # with scope=tag: score every post for this one tag


def _folders(c):
    return [dict(r) for r in c.execute("SELECT folder, rule FROM rulebook")]


def _tag_one(row, tags, folders):
    scores, folder = tagger.score_post(row["author_handle"], row["text"], tags, folders)
    return row["id"], scores, folder


def _save(c, post_id, scores, folder, tags_scored):
    for name in tags_scored:
        s = scores.get(name)
        prev = c.execute("SELECT source FROM post_tags WHERE post_id=? AND tag=?",
                         (post_id, name)).fetchone()
        if prev and prev["source"] in ("manual", "removed"):
            continue  # your edits win
        if s is not None and s >= tagger.THRESHOLD:
            c.execute("INSERT INTO post_tags (post_id,tag,kind,source,score) "
                      "VALUES (?,?,'topic','ai',?) ON CONFLICT(post_id,tag) "
                      "DO UPDATE SET score=excluded.score", (post_id, name, s))
        elif prev:
            c.execute("DELETE FROM post_tags WHERE post_id=? AND tag=?",
                      (post_id, name))
    if folder:
        c.execute("UPDATE posts SET folder=? WHERE id=? AND filed_at IS NULL "
                  "AND (folder IS NULL OR folder=?)", (folder, post_id, folder))
    c.execute("UPDATE posts SET tagged_at=CURRENT_TIMESTAMP WHERE id=?", (post_id,))
    c.commit()


def _run(scope: str, only: str | None):
    c = db.connect()
    try:
        tags = [dict(r) for r in c.execute("SELECT name, instructions FROM tags")]
        folders = _folders(c) if scope != "tag" else []
        if scope == "tag":
            tags = [t for t in tags if t["name"] == only]
        where = "WHERE tagged_at IS NULL" if scope == "new" else ""
        rows = c.execute(f"SELECT id,author_handle,text FROM posts {where} "
                         "ORDER BY CAST(id AS INTEGER) DESC").fetchall()
        _status.update(total=len(rows), done=0, errors=0, last_error=None)
        names = [t["name"] for t in tags]
        with ThreadPoolExecutor(max_workers=8) as pool:
            futs = [pool.submit(_tag_one, r, tags, folders) for r in rows]
            for f in futs:
                if _status["stop"]:
                    for g in futs:
                        g.cancel()
                    break
                try:
                    pid, scores, folder = f.result()
                    _save(c, pid, scores, folder, names)
                except Exception as e:  # keep going; the post stays untagged
                    _status["errors"] += 1
                    _status["last_error"] = str(e)[:300]
                    if isinstance(e, tagger.TaggerError) and "not set" in str(e):
                        _status["stop"] = True
                _status["done"] += 1
    finally:
        _status["running"] = False
        _status["stop"] = False
        _lock.release()


@router.post("/tagging/run")
def run(r: RunIn):
    c = db.connect()
    if not c.execute("SELECT 1 FROM tags LIMIT 1").fetchone():
        raise HTTPException(400, "Add some tags to your list first.")
    if not tagger.has_key():
        var = "ANTHROPIC_API_KEY" if tagger.BACKEND == "haiku" else "OPENROUTER_API_KEY"
        raise HTTPException(400, f"{var} isn't set where the server runs.")
    if r.scope == "tag" and not r.tag:
        raise HTTPException(400, "which tag?")
    if not _lock.acquire(blocking=False):
        raise HTTPException(409, "Tagging is already running.")
    _status.update(running=True, stop=False)
    threading.Thread(target=_run, args=(r.scope, r.tag), daemon=True).start()
    return status()


@router.post("/tagging/stop")
def stop():
    if _status["running"]:
        _status["stop"] = True
    return status()


@router.get("/tagging/status")
def status():
    c = db.connect()
    untagged = c.execute("SELECT COUNT(*) FROM posts WHERE tagged_at IS NULL").fetchone()[0]
    return {**{k: v for k, v in _status.items() if k != "stop"},
            "stopping": _status["stop"], "untagged": untagged,
            "backend": tagger.BACKEND, "has_key": tagger.has_key(),
            "threshold": tagger.THRESHOLD}
