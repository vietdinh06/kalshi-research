"""Finds the passages of the project's documents that answer a question: by keywords, by meaning (embed.py), or both. Nothing is sent anywhere.
python -m kalshiquant.ai.search "question"   print the best passages
python -m kalshiquant.ai.search eval         score every ranking method on the labelled questions"""
import json, math, re, sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from ..config import ROOT
from . import embed

FILES = ("README.md", "docs/ARCHITECTURE.md", "docs/DATA_DICTIONARY.md", "docs/EXPERIMENT_LOG.md", "docs/METRICS.md", "docs/MODEL_VALIDATION.md",
         "docs/RESEARCH.md", "docs/RISK_POLICY.md", "docs/ROADMAP.md", "docs/experiments/*.md")
QUESTIONS, REPORT = Path(__file__).parent / "questions.json", ROOT / "reports" / "ai_search.json"
SIZE = 1600  # characters in a passage before it is split
STOP = set("a an and are as at be by did do does for from has have how in is it its of on or our that the their them they this to was we were what when which who why will with you".split())
KEYWORDS = "bm25 + headings"  # used when the meaning model is not installed
METHODS = ("tfidf", "bm25", KEYWORDS, "meaning", "both")
BEST = "both"


def words(text):
    out = []
    for w in re.findall(r"[a-z]+|\d+(?:\.\d+)?", text.lower()):
        if w not in STOP:
            out.append(re.sub(r"(ies)$", "y", w) if w.endswith("ies") else re.sub(r"(?<=[a-z]{3})(ing|ed|es|s)$", "", w))
    return out


def split(text, name):
    """Passages of one document, each under its headings."""
    out, path, body = [], [], []

    def close():
        block = ""
        for line in (*body, None):
            if line is None or len(block) + len(line) > SIZE:
                if block.strip():
                    out.append(dict(file=name, heading=" > ".join(path), text=block.strip()))
                block = ""
            block += (line or "") + "\n"
        body.clear()
    fence = False
    for line in text.splitlines():
        fence ^= line.startswith("```")
        if (m := re.match(r"(#{1,4}) (.+)", line)) and not fence:
            close()
            path[len(m[1]) - 1:] = [m[2]]
        else:
            body.append(line)
    close()
    return out


@lru_cache(1)
def passages():
    return [p for pat in FILES for f in sorted(ROOT.glob(pat)) for p in split(f.read_text(), str(f.relative_to(ROOT)))]


@lru_cache(4)
def index(method):
    bags = [Counter(words(p["text"]) + words(p["heading"]) * (4 if "headings" in method else 1)) for p in passages()]
    df = Counter(w for b in bags for w in b)
    return bags, df, sum(b.total() for b in bags) / len(bags)


def rank(question, method=BEST):
    """Passage numbers, best first."""
    if method in ("meaning", "both") and not embed.model():
        method = KEYWORDS
    if method == "both":  # reciprocal rank fusion with its usual constant, 60
        score = Counter()
        for m in (KEYWORDS, "meaning"):
            for k, i in enumerate(rank(question, m)):
                score[i] += 1 / (60 + k)
        return [i for i, _ in score.most_common()]
    if method == "meaning":
        v = embed.vectors([f"{p['heading']}\n{p['text']}" for p in passages()])
        return [int(i) for i in (-(v @ embed.embed([question], question=True)[0])).argsort(kind="stable")]
    bags, df, avg = index(method)
    n, q = len(bags), set(words(question))
    if method == "tfidf":
        idf = lambda w: math.log(n / df[w])
        size = lambda b: math.sqrt(sum((c * idf(w)) ** 2 for w, c in b.items())) or 1
        score = [sum(b[w] * idf(w) ** 2 for w in q if w in b) / size(b) for b in bags]
    else:
        idf = lambda w: math.log(1 + (n - df[w] + .5) / (df[w] + .5))
        score = [sum(idf(w) * b[w] * 2.2 / (b[w] + 1.2 * (.25 + .75 * b.total() / avg)) for w in q if w in b) for b in bags]
    return [i for i in sorted(range(n), key=lambda i: -score[i]) if score[i] > 0]


def search(question, top=5):
    return [passages()[i] for i in rank(question)[:top]]


def evaluate():
    """Even-numbered questions choose the method; odd-numbered ones score it."""
    qs, out = json.loads(QUESTIONS.read_text()), {}
    hit = lambda i, q: any(passages()[i]["file"] == f and h.lower() in passages()[i]["heading"].lower() for f, h in q["found_in"])
    for q in qs:
        assert any(hit(i, q) for i in range(len(passages()))), f"no such passage: {q}"
    for part, sub in (("choose", qs[::2]), ("score", qs[1::2])):
        for m in METHODS:
            place = [next((k for k, i in enumerate(rank(q["question"], m), 1) if hit(i, q)), None) for q in sub]
            out.setdefault(m, {})[part] = dict(questions=len(sub), mrr=sum(1 / p for p in place if p) / len(sub),
                                               **{f"top{k}": sum(p is not None and p <= k for p in place) / len(sub) for k in (1, 3, 5)},
                                               missed=[q["question"] for q, p in zip(sub, place) if p is None or p > 5])
    return dict(passages=len(passages()), used=BEST, methods=out)


if __name__ == "__main__":
    if sys.argv[1:] == ["eval"]:
        r = evaluate()
        REPORT.write_text(json.dumps(r, indent=1) + "\n")
        for m, v in r["methods"].items():
            for part, s in v.items():
                print(f"{m:16s} {part:7s} n={s['questions']} top1={s['top1']:.0%} top3={s['top3']:.0%} top5={s['top5']:.0%} mrr={s['mrr']:.2f} missed={s['missed']}")
    else:
        for p in search(" ".join(sys.argv[1:])):
            print(f"== {p['file']} | {p['heading']}\n{p['text'][:500]}\n")
