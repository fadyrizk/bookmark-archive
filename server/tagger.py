"""Tags posts against your own tag list.

The model is swappable with TAG_BACKEND:
  jev    (default) TypeSafe Jev through OpenRouter's Decisions API. Needs
         OPENROUTER_API_KEY. Scores every tag on your list from 0 to 1.
  haiku  Claude through the Anthropic API. Needs ANTHROPIC_API_KEY. Picks
         tags from the same list.

People tags never use a model: the author and any @handles in the text.
"""
import json
import os
import re
import time

import requests

BACKEND = os.environ.get("TAG_BACKEND", "jev").lower()
JEV_MODEL = os.environ.get("JEV_MODEL", "typesafe/jev-1.13")
HAIKU_MODEL = os.environ.get("TAG_MODEL", "claude-haiku-4-5")
SUGGEST_MODEL = os.environ.get("SUGGEST_MODEL", "anthropic/claude-haiku-4.5")
THRESHOLD = float(os.environ.get("TAG_THRESHOLD", "0.5"))
OPENROUTER = "https://openrouter.ai/api"

MENTION = re.compile(r"(?<![\w@])@([A-Za-z0-9_]{1,15})\b")


class TaggerError(Exception):
    pass


def has_key() -> bool:
    var = "ANTHROPIC_API_KEY" if BACKEND == "haiku" else "OPENROUTER_API_KEY"
    return bool(os.environ.get(var))


def people_for(handle: str, text: str) -> list[str]:
    """Author plus @mentions, lowercased, without duplicates."""
    out, seen = [], set()
    for h in [handle or ""] + MENTION.findall(text or ""):
        h = h.lower()
        if h and h not in seen:
            seen.add(h)
            out.append("@" + h)
    return out


def default_instructions(tag: str) -> str:
    return f"Is this post mainly about, or clearly related to, {tag}?"


def _post_state(handle: str, text: str) -> str:
    return f"@{handle}: {(text or '')[:3000]}"


def _openrouter_post(path: str, body: dict) -> dict:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise TaggerError("OPENROUTER_API_KEY is not set")
    for attempt in range(6):
        r = requests.post(OPENROUTER + path, json=body, timeout=60, headers={
            "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        if r.status_code == 200:
            return r.json()
        transient = r.status_code == 429 or r.status_code >= 500
        if r.status_code == 402:
            try:
                transient = (r.json().get("error", {}).get("metadata", {})
                             .get("limit_source") == "openrouter_in_flight_budget"
                             or "openrouter_in_flight_budget" in r.text)
            except ValueError:
                transient = False
        if not transient:
            raise TaggerError(f"OpenRouter {r.status_code}: {r.text[:300]}")
        wait = float(r.headers.get("Retry-After") or 2 ** attempt)
        time.sleep(min(wait, 30))
    raise TaggerError("OpenRouter kept rate limiting, try again later")


def _jev(state: str, tags: list[dict], folders: list[dict]):
    questions = {}
    names = {}
    for i, t in enumerate(tags):
        q = f"t{i}"
        names[q] = t["name"]
        questions[q] = {"type": "noul",
                        "instructions": t.get("instructions")
                        or default_instructions(t["name"])}
    if folders:
        criteria = {f["folder"]: f["rule"] for f in folders}
        criteria.setdefault("Other", "Fits none of the other folders.")
        questions["folder"] = {"type": "choice", "criteria": criteria}
    res = _openrouter_post("/alpha/decisions", {
        "model": JEV_MODEL, "state": {"post": state}, "questions": questions})
    answers = res.get("answers", {})
    scores = {}
    for q, name in names.items():
        a = answers.get(q) or {}
        p = a.get("noul")
        if isinstance(p, (int, float)):
            scores[name] = float(p)
    folder = (answers.get("folder") or {}).get("choice")
    return scores, (folder if folder and folder != "Other" else None)


_haiku_client = None


def _get_haiku_client():
    global _haiku_client
    if _haiku_client is None:
        import anthropic
        _haiku_client = anthropic.Anthropic()
    return _haiku_client


def _haiku(state: str, tags: list[dict], folders: list[dict]):
    import anthropic
    lst = "\n".join(f"- {t['name']}: {t.get('instructions') or ''}" for t in tags)
    fl = "\n".join(f"- {f['folder']}: {f['rule']}" for f in folders)
    prompt = (
        "Tag one saved social post for a personal archive. Use ONLY tags from "
        f"this list:\n{lst}\n"
        + (f"\nPick at most one folder from:\n{fl}\n" if folders else "")
        + '\nReturn ONLY JSON: {"tags": [...], "folder": "name or null"}\n\n'
        + f"Post:\n{state}")
    try:
        msg = _get_haiku_client().messages.create(
            model=HAIKU_MODEL, max_tokens=512,
            messages=[{"role": "user", "content": prompt}])
    except anthropic.APIError as e:
        raise TaggerError(f"Anthropic API error: {e}") from e
    text_blocks = [b for b in msg.content if b.type == "text"]
    if not text_blocks:
        return {}, None
    m = re.search(r"\{.*\}", text_blocks[0].text, re.S)
    if not m:
        return {}, None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}, None
    valid = {t["name"] for t in tags}
    scores = {t: 1.0 for t in data.get("tags", []) if t in valid}
    folder = data.get("folder")
    return scores, folder if folder in {f["folder"] for f in folders} else None


def score_post(handle: str, text: str, tags: list[dict], folders: list[dict]):
    """Return ({tag: score}, folder or None) for one post."""
    if not tags and not folders:
        return {}, None
    state = _post_state(handle, text)
    if BACKEND == "haiku":
        return _haiku(state, tags, folders)
    return _jev(state, tags, folders)


def suggest_tags(samples: list[str], existing: list[str], n: int = 25) -> list[str]:
    """Ask a chat model on OpenRouter for a starter tag list."""
    body = "\n---\n".join(s[:400] for s in samples)
    prompt = (
        f"Here are {len(samples)} posts someone bookmarked. Propose about {n} "
        "short lowercase topic tags (1-3 words each) that would organize them "
        "well. Prefer broad, reusable tags over one-off ones. Skip people's "
        f"names. Do not repeat these existing tags: {', '.join(existing) or 'none'}."
        '\nReturn ONLY JSON: {"tags": [...]}\n\nPosts:\n' + body)
    res = _openrouter_post("/v1/chat/completions", {
        "model": SUGGEST_MODEL, "max_tokens": 600,
        "messages": [{"role": "user", "content": prompt}]})
    text = res["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", text, re.S)
    tags = json.loads(m.group(0)).get("tags", []) if m else []
    have = {e.lower() for e in existing}
    out = []
    for t in tags:
        t = str(t).strip().lower()[:40]
        if t and t not in have and t not in out:
            out.append(t)
    return out
