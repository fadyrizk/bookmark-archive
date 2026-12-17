"""Tolerant parser for X GraphQL timeline responses.

X changes the exact response nesting often, so instead of walking a fixed
path we recursively look for tweet-shaped objects (have rest_id plus a
legacy.full_text or note_tweet text). Only the leaf field names matter.
"""
import json
from typing import Any, Iterator


def _walk(node: Any) -> Iterator[dict]:
    if isinstance(node, dict):
        if "rest_id" in node and isinstance(node.get("legacy"), dict) \
                and "full_text" in node["legacy"]:
            yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _unwrap(tweet: dict) -> dict:
    # TweetWithVisibilityResults wraps the real tweet under .tweet
    return tweet


def _author(tweet: dict) -> tuple[str, str]:
    res = (tweet.get("core", {}).get("user_results", {}) or {}).get("result", {})
    legacy = res.get("legacy", {}) or {}
    core = res.get("core", {}) or {}
    handle = legacy.get("screen_name") or core.get("screen_name") or ""
    name = legacy.get("name") or core.get("name") or ""
    return handle, name


def _text(tweet: dict) -> str:
    note = (((tweet.get("note_tweet") or {}).get("note_tweet_results") or {})
            .get("result") or {})
    return note.get("text") or tweet["legacy"].get("full_text", "")


def _media(tweet: dict) -> list[dict]:
    legacy = tweet["legacy"]
    items = (legacy.get("extended_entities") or legacy.get("entities") or {}) \
        .get("media", [])
    out = []
    for m in items:
        kind = m.get("type", "photo")
        if kind in ("video", "animated_gif"):
            variants = [v for v in (m.get("video_info") or {}).get("variants", [])
                        if v.get("content_type") == "video/mp4"]
            if variants:
                best = max(variants, key=lambda v: v.get("bitrate", 0))
                out.append({"kind": kind, "url": best["url"],
                            "poster": m.get("media_url_https")})
                continue
        url = m.get("media_url_https")
        if url:
            out.append({"kind": "photo", "url": url + "?name=orig"
                        if "?" not in url else url})
    return out


def parse_posts(payload: Any) -> list[dict]:
    """Return a list of normalized posts found anywhere in the payload."""
    seen: dict[str, dict] = {}
    for t in _walk(payload):
        tid = t["rest_id"]
        legacy = t["legacy"]
        handle, name = _author(t)
        post = {
            "id": tid,
            "url": f"https://x.com/{handle or 'i'}/status/{tid}",
            "author_handle": handle,
            "author_name": name,
            "text": _text(t),
            "created_at": legacy.get("created_at"),
            "quoted_id": legacy.get("quoted_status_id_str"),
            "media": _media(t),
        }
        post["raw_json"] = json.dumps(t, separators=(",", ":"))[:200_000]
        # Prefer the richest copy if the same tweet appears twice
        # (e.g. top level and as a quoted tweet).
        prev = seen.get(tid)
        if prev is None or len(post["media"]) > len(prev["media"]):
            seen[tid] = post
    return list(seen.values())


def next_cursor(payload: Any) -> str | None:
    """Find the bottom pagination cursor, if present."""
    def rec(n):
        if isinstance(n, dict):
            if n.get("cursorType") == "Bottom" and "value" in n:
                return n["value"]
            for v in n.values():
                r = rec(v)
                if r:
                    return r
        elif isinstance(n, list):
            for v in n:
                r = rec(v)
                if r:
                    return r
        return None
    return rec(payload)
