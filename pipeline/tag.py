"""Pass 1: Haiku tags each post (people, topics, free-form folder guess)
from the text plus the first image. Resumable: skips already tagged posts.

  python pipeline/tag.py [--limit N]
"""
import argparse
import json

from common import HAIKU, client, db, first_image_block, parse_json

PROMPT = """You are tagging one saved social post for a personal archive.
Return ONLY a JSON object:
{"people": [names of people shown or named, if clearly identifiable from text],
 "topics": [3-6 short lowercase topic tags],
 "folder_guess": "a short 1-3 word category name",
 "summary": "one plain sentence on what this post is"}

Author: @%s (%s)
Text: %s"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100000)
    args = ap.parse_args()
    conn, cl = db.connect(), client()
    rows = conn.execute(
        "SELECT id,author_handle,author_name,text FROM posts "
        "WHERE tagged_at IS NULL LIMIT ?", (args.limit,)).fetchall()
    for n, r in enumerate(rows, 1):
        content = []
        img = first_image_block(conn, r["id"])
        if img:
            content.append(img)
        content.append({"type": "text", "text": PROMPT % (
            r["author_handle"], r["author_name"], r["text"][:2000])})
        try:
            msg = cl.messages.create(model=HAIKU, max_tokens=400,
                                     messages=[{"role": "user", "content": content}])
            tags = parse_json(msg.content[0].text)
        except Exception as e:  # keep going, retry on next run
            print(f"skip {r['id']}: {e}")
            continue
        conn.execute(
            "UPDATE posts SET tags_json=?, tagged_at=CURRENT_TIMESTAMP WHERE id=?",
            (json.dumps(tags), r["id"]))
        conn.commit()
        if n % 25 == 0:
            print(f"tagged {n}/{len(rows)}")
    print("done")


if __name__ == "__main__":
    main()
