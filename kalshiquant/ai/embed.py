"""Turns text into meaning vectors with bge-small-en-v1.5 (MIT license), on this computer's processor. No text leaves the machine.
.venv-ai/bin/python -m kalshiquant.ai.embed     download the model once (133 MB), pinned and hash-checked"""
import hashlib, sys
from functools import lru_cache
import httpx, numpy as np
from ..config import DATA

DIR = DATA / "ai" / "bge"
URL = "https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a/"
FILES = {"model.onnx": ("onnx/model.onnx", "828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35"),
         "tokenizer.json": ("tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66")}
ASK = "Represent this sentence for searching relevant passages: "  # the model's own instruction for questions


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def setup():
    DIR.mkdir(parents=True, exist_ok=True)
    for name, (path, sha) in FILES.items():
        f, tmp = DIR / name, DIR / (name + ".tmp")
        if not (f.exists() and digest(f) == sha):
            with httpx.stream("GET", URL + path, follow_redirects=True, timeout=60) as r, open(tmp, "wb") as o:
                r.raise_for_status()
                for b in r.iter_bytes():
                    o.write(b)
                    if o.tell() > 200e6:
                        sys.exit(f"{name}: larger than expected")
            if digest(tmp) != sha:
                tmp.unlink()
                sys.exit(f"{name}: not the pinned file, so it was not kept")
            tmp.replace(f)
        print(name, "ok")


@lru_cache(1)
def model():
    """None when the optional packages or files are missing. A file that is not the pinned one is never opened."""
    try:
        import onnxruntime
        from tokenizers import Tokenizer
    except ImportError:
        return None
    if not all((DIR / n).exists() and digest(DIR / n) == sha for n, (_, sha) in FILES.items()):
        return None
    t, o = Tokenizer.from_file(str(DIR / "tokenizer.json")).compile(), onnxruntime.SessionOptions()
    o.intra_op_num_threads = 4
    return t, onnxruntime.InferenceSession(str(DIR / "model.onnx"), o, providers=["CPUExecutionProvider"])


def embed(texts, question=False):
    """One unit vector per text."""
    tok, net = model()
    out = []
    for i in range(0, len(texts), 16):
        e = [list(x.ids) for x in tok.encode_batch([(ASK if question else "") + t for t in texts[i:i + 16]], padding=None, truncation=None)]
        e = [x if len(x) <= 512 else x[:511] + x[-1:] for x in e]  # the model's limit, keeping the closing mark
        ids, mask = np.zeros((len(e), max(map(len, e))), "int64"), np.zeros((len(e), max(map(len, e))), "int64")
        for k, x in enumerate(e):
            ids[k, :len(x)], mask[k, :len(x)] = x, 1
        v = net.run(None, dict(input_ids=ids, attention_mask=mask, token_type_ids=np.zeros_like(ids)))[0][:, 0]
        out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
    return np.concatenate(out).astype("float32")


def vectors(texts):
    """Passage vectors, recomputed only when a passage or the model changes."""
    key = hashlib.sha256("\0".join([FILES["model.onnx"][1], *texts]).encode()).hexdigest()
    f = DIR.parent / "vectors.npz"
    if f.exists():
        with np.load(f, allow_pickle=False) as z:
            if str(z["key"]) == key:
                return z["v"]
    v = embed(texts)
    tmp = f.with_suffix(".tmp.npz")
    np.savez(tmp, key=key, v=v)
    tmp.replace(f)
    return v


if __name__ == "__main__":
    setup()
