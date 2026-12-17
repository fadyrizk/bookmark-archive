import base64
import json
import mimetypes
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import db  # noqa: E402

HAIKU = os.environ.get("TAG_MODEL", "claude-haiku-5-5")
OPUS = os.environ.get("RULEBOOK_MODEL", "claude-opus-5-5")
MEDIA_DIR = os.environ.get("ARCHIVE_MEDIA", os.path.join(db.DATA_DIR, "media"))


def client():
    import anthropic
    return anthropic.Anthropic()  # reads ANTHROPIC_API_KEY


def first_image_block(conn, post_id):
    """Return an Anthropic image content block for the post's first photo."""
    row = conn.execute(
        "SELECT local_path FROM media WHERE post_id=? AND kind='photo' "
        "AND local_path IS NOT NULL ORDER BY idx LIMIT 1", (post_id,)
    ).fetchone()
    if not row:
        return None
    path = os.path.join(MEDIA_DIR, row["local_path"])
    if not os.path.exists(path) or os.path.getsize(path) > 4_500_000:
        return None
    mt = mimetypes.guess_type(path)[0] or "image/jpeg"
    with open(path, "rb") as f:
        data = base64.standard_b64encode(f.read()).decode()
    return {"type": "image",
            "source": {"type": "base64", "media_type": mt, "data": data}}


def parse_json(text):
    """Pull the first JSON object out of a model reply."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in reply")
    return json.loads(m.group(0))
