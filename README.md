# Bookmark Archive

Local archive for your X bookmarks. Extension captures, server stores,
Claude organizes, viewer browses (works on a phone too).

## Setup (laptop)
    pip install fastapi uvicorn requests anthropic
    cd server && uvicorn app:app --host 127.0.0.1 --port 8787

1. chrome://extensions, enable Developer mode, Load unpacked: extension/
2. Open x.com/i/bookmarks, click "Archive bookmarks" (bottom right).
   It auto-scrolls and posts each batch to the server. Media downloads
   in the background to data/media.
3. Browse at http://127.0.0.1:8787

## Tags (in the viewer)
Start the server with your OpenRouter key to use auto-tagging:
    export OPENROUTER_API_KEY=...
    cd server && ../.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8787
Tap "Tags" in the viewer: add tags (or "Suggest tags"), then "Tag new posts".
Jev (typesafe/jev-1.13) scores every post against your list. People tags
are the author plus @mentions, no model needed. Settings (env vars):
TAG_BACKEND=jev|haiku, JEV_MODEL, TAG_THRESHOLD (0.5), SUGGEST_MODEL.

## Phone snapshot (private Claude artifact)
    .venv/bin/python pipeline/export_snapshot.py
Rebuilds snapshot/ (posts.json + small thumbnails, hidden posts left out).
Then ask Claude to re-publish snapshot/index.html to the same artifact:
https://claude.ai/artifact/9GDpjRmfqQMyk88hn3h3Sj (read-only: search, tags, folders).

## Organize (older Terminal pipeline)
    export ANTHROPIC_API_KEY=...
    python pipeline/tag.py          # Haiku: people, topics, folder guess
    python pipeline/rulebook.py     # Opus: folders + one-line rules
    python pipeline/refile.py       # Haiku: file everything by the rulebook
    pip install torch transformers pillow numpy
    python pipeline/embed.py        # SigLIP 2 image embeddings
    python pipeline/embed.py --query "red poster with big type"

Edit the rulebook table, then run refile.py --all to redo filing.

## Phone
Run the server with --host 0.0.0.0 only on a private network, or put the
laptop on Tailscale and open its address from your phone.

## Test
    python -m pytest tests
