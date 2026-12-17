"""SQLite store for archived posts."""
import os
import sqlite3

# Anchor data/ at the project root so the server (run from server/) and the
# pipeline (run from the root) always use the same database.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
DB_PATH = os.environ.get("ARCHIVE_DB", os.path.join(DATA_DIR, "archive.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY,
  url TEXT,
  author_handle TEXT,
  author_name TEXT,
  text TEXT,
  created_at TEXT,
  captured_at TEXT DEFAULT CURRENT_TIMESTAMP,
  quoted_id TEXT,
  raw_json TEXT,
  folder TEXT,
  subfolder TEXT,
  tags_json TEXT,
  tagged_at TEXT,
  filed_at TEXT
);
CREATE TABLE IF NOT EXISTS media (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  post_id TEXT NOT NULL REFERENCES posts(id),
  idx INTEGER NOT NULL,
  kind TEXT NOT NULL,          -- photo | video | animated_gif
  remote_url TEXT NOT NULL,
  local_path TEXT,
  UNIQUE(post_id, idx)
);
CREATE TABLE IF NOT EXISTS rulebook (
  folder TEXT PRIMARY KEY,
  rule TEXT NOT NULL,
  subfolders_json TEXT
);
CREATE TABLE IF NOT EXISTS embeddings (
  media_id INTEGER PRIMARY KEY REFERENCES media(id),
  vec BLOB NOT NULL
);
-- Your tag list. Jev scores every post against these.
CREATE TABLE IF NOT EXISTS tags (
  name TEXT PRIMARY KEY,
  instructions TEXT,             -- yes/no question Jev answers; blank = default
  created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
-- Tags on posts. source: ai | manual | removed (you took an AI tag off, so
-- re-tagging must not add it back).
CREATE TABLE IF NOT EXISTS post_tags (
  post_id TEXT NOT NULL REFERENCES posts(id),
  tag TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'topic',   -- topic | person
  source TEXT NOT NULL DEFAULT 'ai',
  score REAL,
  PRIMARY KEY (post_id, tag)
);
-- Posts you hid. They keep their media and tags but drop out of normal
-- views and search. Archive runs never touch this table.
CREATE TABLE IF NOT EXISTS hidden_posts (
  id TEXT PRIMARY KEY,
  hidden_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_post_tags_tag ON post_tags(tag, source);
CREATE INDEX IF NOT EXISTS idx_posts_folder ON posts(folder);
CREATE INDEX IF NOT EXISTS idx_posts_author ON posts(author_handle);
"""


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def upsert_post(conn: sqlite3.Connection, p: dict) -> bool:
    """Insert or refresh a parsed post. Returns True if it was new."""
    existed = conn.execute("SELECT 1 FROM posts WHERE id=?", (p["id"],)).fetchone()
    conn.execute(
        """INSERT INTO posts (id,url,author_handle,author_name,text,created_at,
                              quoted_id,raw_json)
           VALUES (:id,:url,:author_handle,:author_name,:text,:created_at,
                   :quoted_id,:raw_json)
           ON CONFLICT(id) DO UPDATE SET
             text=excluded.text, author_name=excluded.author_name,
             raw_json=excluded.raw_json""",
        p,
    )
    for i, m in enumerate(p["media"]):
        conn.execute(
            """INSERT OR IGNORE INTO media (post_id,idx,kind,remote_url)
               VALUES (?,?,?,?)""",
            (p["id"], i, m["kind"], m["url"]),
        )
    conn.commit()
    return not existed
