import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCHIVE_DB", str(tmp_path / "a.db"))
    monkeypatch.setenv("ARCHIVE_MEDIA", str(tmp_path / "media"))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    import db
    importlib.reload(db)
    conn = db.connect()
    for i, text in enumerate(["new design tools @figma", "a burrito review"]):
        db.upsert_post(conn, {"id": str(100 + i), "url": "", "author_handle": "me",
                              "author_name": "Me", "text": text, "created_at": None,
                              "quoted_id": None, "raw_json": "{}", "media": []})
    import tagger
    importlib.reload(tagger)
    monkeypatch.setattr(tagger, "score_post", lambda h, text, tags, folders: (
        {t["name"]: (0.9 if t["name"] in text else 0.1) for t in tags}, None))
    import tags_api
    importlib.reload(tags_api)
    import app
    importlib.reload(app)
    from fastapi.testclient import TestClient
    return TestClient(app.app)


def _wait(c):
    import time
    for _ in range(50):
        if not c.get("/api/tagging/status").json()["running"]:
            return
        time.sleep(0.05)


def test_people_from_author_and_mentions():
    import tagger
    assert tagger.people_for("Me", "hi @Figma and @figma, mail a@b.com") == ["@me", "@figma"]


def test_tag_run_edits_and_filter(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    c.post("/api/tags", json={"name": "Design"})
    c.post("/api/tags", json={"name": "burrito"})
    assert c.post("/api/tagging/run", json={"scope": "new"}).status_code == 200
    _wait(c)

    def names(pid):
        return {t["name"] for p in c.get("/api/posts").json()
                if p["id"] == pid for t in p["tags"]}

    assert names("100") == {"design", "@me", "@figma"}
    assert names("101") == {"burrito", "@me"}
    # Remove an AI tag; re-tagging must not bring it back.
    c.delete("/api/posts/100/tags/design")
    c.post("/api/posts/100/tags", json={"tag": "Favorites"})
    c.post("/api/tagging/run", json={"scope": "all"})
    _wait(c)
    assert names("100") == {"favorites", "@me", "@figma"}
    assert [p["id"] for p in c.get("/api/posts", params={"tag": "burrito"}).json()] == ["101"]
    assert [p["id"] for p in c.get("/api/posts", params={"q": "favor"}).json()] == ["100"]


def test_hide_and_unhide(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    assert c.get("/api/stats").json()["posts"] == 2
    assert c.post("/api/posts/100/hide").status_code == 200
    assert [p["id"] for p in c.get("/api/posts").json()] == ["101"]
    assert [p["id"] for p in c.get("/api/posts", params={"q": "design"}).json()] == []
    assert [p["id"] for p in c.get("/api/posts", params={"hidden": True}).json()] == ["100"]
    s = c.get("/api/stats").json()
    assert (s["posts"], s["hidden"]) == (1, 1)
    # An archive run that sees the post again must not unhide it.
    import db
    db.upsert_post(db.connect(), {"id": "100", "url": "", "author_handle": "me",
                                  "author_name": "Me", "text": "again", "created_at": None,
                                  "quoted_id": None, "raw_json": "{}", "media": []})
    assert [p["id"] for p in c.get("/api/posts").json()] == ["101"]
    c.post("/api/posts/100/unhide")
    assert {p["id"] for p in c.get("/api/posts").json()} == {"100", "101"}


def test_multiple_tags_are_and(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    for pid, t in [("100", "a"), ("100", "b"), ("101", "a")]:
        c.post(f"/api/posts/{pid}/tags", json={"tag": t})
    ids = lambda tags: [p["id"] for p in c.get("/api/posts", params={"tag": tags}).json()]
    assert ids(["a"]) == ["101", "100"]
    assert ids(["a", "b"]) == ["100"]
