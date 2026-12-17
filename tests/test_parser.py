import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.dirname(__file__))

import db  # noqa: E402
from make_fixture import build  # noqa: E402
from parser import next_cursor, parse_posts  # noqa: E402


def test_parse_counts_and_media():
    posts = {p["id"]: p for p in parse_posts(build())}
    assert len(posts) == 5
    assert len(posts["1002"]["media"]) == 2
    assert posts["1004"]["media"] == []


def test_wrapped_tweet_and_best_video():
    posts = {p["id"]: p for p in parse_posts(build())}
    m = posts["1003"]["media"][0]
    assert m["kind"] == "video" and m["url"].endswith("hi1.mp4")
    assert posts["1003"]["author_handle"] == "jakubkrehel"


def test_cursor():
    assert next_cursor(build()) == "DAABCgABG_next"


def test_upsert_idempotent(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    posts = parse_posts(build())
    assert sum(db.upsert_post(conn, p) for p in posts) == 5
    assert sum(db.upsert_post(conn, p) for p in posts) == 0
    assert conn.execute("SELECT COUNT(*) FROM media").fetchone()[0] == 5
    assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 5


def test_db_path_is_anchored():
    assert os.path.isabs(db.DB_PATH) or "ARCHIVE_DB" in os.environ
