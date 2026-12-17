"""Pass 2 (the trick): Opus reads a compact summary of the tag landscape and
writes a rulebook: a small set of folders, each with a one-sentence rule for
what belongs and what does not, plus subfolders.

  python pipeline/rulebook.py [--max-folders 25]
"""
import argparse
import json
from collections import Counter

from common import OPUS, client, db, parse_json

PROMPT = """Below is a summary of %d saved posts that were tagged one by one.
Design the folder structure for this archive.

Rules:
- At most %d top-level folders. Merge near-duplicates, split grab-bags.
- Each folder gets ONE sentence saying what belongs AND what does not.
- Each folder gets 0-8 subfolders (short names).
- Every post must plausibly fit exactly one folder; include a catch-all
  "Misc" folder with a rule saying it is only for things that fit nowhere.

Return ONLY JSON:
{"folders": [{"name": "...", "rule": "...", "subfolders": ["..."]}]}

TAG LANDSCAPE
Top folder guesses: %s
Top topics: %s
Top authors: %s
Sample one-line summaries:
%s"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-folders", type=int, default=25)
    args = ap.parse_args()
    conn = db.connect()
    rows = conn.execute(
        "SELECT author_handle, tags_json FROM posts WHERE tags_json IS NOT NULL"
    ).fetchall()
    if not rows:
        raise SystemExit("No tagged posts yet. Run tag.py first.")
    guesses, topics, authors, samples = Counter(), Counter(), Counter(), []
    for r in rows:
        t = json.loads(r["tags_json"])
        guesses[t.get("folder_guess", "?")] += 1
        topics.update(t.get("topics", []))
        authors[r["author_handle"]] += 1
        if len(samples) < 150 and t.get("summary"):
            samples.append("- " + t["summary"])
    fmt = lambda c, n: ", ".join(f"{k} ({v})" for k, v in c.most_common(n))  # noqa
    msg = client().messages.create(
        model=OPUS, max_tokens=4000,
        messages=[{"role": "user", "content": PROMPT % (
            len(rows), args.max_folders, fmt(guesses, 80), fmt(topics, 120),
            fmt(authors, 40), "\n".join(samples))}])
    book = parse_json(msg.content[0].text)
    conn.execute("DELETE FROM rulebook")
    for f in book["folders"]:
        conn.execute("INSERT INTO rulebook VALUES (?,?,?)",
                     (f["name"], f["rule"], json.dumps(f.get("subfolders", []))))
    conn.commit()
    for f in book["folders"]:
        print(f"{f['name']}: {f['rule']}")


if __name__ == "__main__":
    main()
