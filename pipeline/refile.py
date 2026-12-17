"""Pass 3: Haiku files every post using the Opus rulebook.
Re-run any time after editing the rulebook table; use --all to redo.

  python pipeline/refile.py [--all]
"""
import argparse
import json

from common import HAIKU, client, db, parse_json

PROMPT = """File this saved post into exactly one folder using the rulebook.

RULEBOOK
%s

POST
Author: @%s
Text: %s
Tags: %s

Return ONLY JSON: {"folder": "<exact folder name>", "subfolder": "<exact
subfolder name or empty string>"}"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    conn, cl = db.connect(), client()
    rules = conn.execute("SELECT * FROM rulebook").fetchall()
    if not rules:
        raise SystemExit("No rulebook. Run rulebook.py first.")
    book = "\n".join(
        f"- {r['folder']}: {r['rule']} Subfolders: "
        f"{', '.join(json.loads(r['subfolders_json'] or '[]')) or 'none'}"
        for r in rules)
    valid = {r["folder"]: set(json.loads(r["subfolders_json"] or "[]"))
             for r in rules}
    q = "SELECT id,author_handle,text,tags_json FROM posts"
    if not args.all:
        q += " WHERE filed_at IS NULL"
    rows = conn.execute(q).fetchall()
    for n, r in enumerate(rows, 1):
        try:
            msg = cl.messages.create(
                model=HAIKU, max_tokens=120,
                messages=[{"role": "user", "content": PROMPT % (
                    book, r["author_handle"], r["text"][:1500],
                    r["tags_json"] or "none")}])
            out = parse_json(msg.content[0].text)
        except Exception as e:
            print(f"skip {r['id']}: {e}")
            continue
        folder = out.get("folder")
        if folder not in valid:
            folder = "Misc" if "Misc" in valid else next(iter(valid))
        sub = out.get("subfolder") or None
        if sub not in valid[folder]:
            sub = None
        conn.execute(
            "UPDATE posts SET folder=?,subfolder=?,filed_at=CURRENT_TIMESTAMP "
            "WHERE id=?", (folder, sub, r["id"]))
        conn.commit()
        if n % 50 == 0:
            print(f"filed {n}/{len(rows)}")
    print("done")


if __name__ == "__main__":
    main()
