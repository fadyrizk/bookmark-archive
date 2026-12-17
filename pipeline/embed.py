"""Local visual search with SigLIP 2. Embeds every downloaded photo, then
supports text-to-image queries.

  pip install torch transformers pillow numpy
  python pipeline/embed.py                  # embed new photos
  python pipeline/embed.py --query "red poster with big type"

Vectors are stored as float32 blobs in the embeddings table. At a few
thousand images a plain numpy dot product is instant, no vector DB needed.
"""
import argparse
import os

import numpy as np

from common import MEDIA_DIR, db

MODEL = os.environ.get("SIGLIP_MODEL", "google/siglip2-base-patch16-224")


def load():
    import torch
    from transformers import AutoModel, AutoProcessor
    dev = "mps" if torch.backends.mps.is_available() else (
        "cuda" if torch.cuda.is_available() else "cpu")
    model = AutoModel.from_pretrained(MODEL).to(dev).eval()
    return torch, model, AutoProcessor.from_pretrained(MODEL), dev


def norm(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


def embed_new(conn, batch=32):
    from PIL import Image
    torch, model, proc, dev = load()
    rows = conn.execute(
        "SELECT m.id, m.local_path FROM media m LEFT JOIN embeddings e "
        "ON e.media_id=m.id WHERE m.kind='photo' AND m.local_path IS NOT NULL "
        "AND e.media_id IS NULL").fetchall()
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        imgs, ok = [], []
        for r in chunk:
            try:
                imgs.append(Image.open(os.path.join(MEDIA_DIR, r["local_path"]))
                            .convert("RGB"))
                ok.append(r["id"])
            except Exception:
                continue
        if not imgs:
            continue
        with torch.no_grad():
            inp = proc(images=imgs, return_tensors="pt").to(dev)
            vecs = norm(model.get_image_features(**inp).cpu().numpy())
        for mid, v in zip(ok, vecs):
            conn.execute("INSERT OR REPLACE INTO embeddings VALUES (?,?)",
                         (mid, v.astype(np.float32).tobytes()))
        conn.commit()
        print(f"embedded {min(i + batch, len(rows))}/{len(rows)}")


def search(conn, query, k=24):
    torch, model, proc, dev = load()
    with torch.no_grad():
        inp = proc(text=[query], padding="max_length", max_length=64,
                   return_tensors="pt").to(dev)
        q = norm(model.get_text_features(**inp).cpu().numpy())[0]
    rows = conn.execute("SELECT media_id, vec FROM embeddings").fetchall()
    mat = np.stack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
    scores = mat @ q
    top = np.argsort(-scores)[:k]
    return [(rows[i]["media_id"], float(scores[i])) for i in top]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--query")
    a = ap.parse_args()
    conn = db.connect()
    if a.query:
        for mid, s in search(conn, a.query):
            p = conn.execute("SELECT post_id FROM media WHERE id=?", (mid,)).fetchone()
            print(f"{s:.3f}  post {p['post_id']}")
    else:
        embed_new(conn)
