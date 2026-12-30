"""Every open Kalshi market in one shared list, and a word search over it. Public data, read only.
universe() keeps the list in data/state/markets.json so that several programs do not each download it."""
import json, math, os, re, time
from collections import Counter
from .config import STATE
from .kalshi import Kalshi

FILE = STATE / "markets.json"
SMALL = set("a an the of to in on at for and or be will is by with who what when how many before after this than kalshi market markets price prices".split())


def num(m, *keys):
    """The first of these fields that holds a number."""
    for k in keys:
        try:
            return float(m[k])
        except (KeyError, TypeError, ValueError):
            pass


def contract(m):
    return dict(ticker=m["ticker"], name=m.get("yes_sub_title") or m.get("title") or "", bid=num(m, "yes_bid_dollars"), ask=num(m, "yes_ask_dollars"),
                volume24=num(m, "volume_24h_fp", "volume_24h") or 0, closes=m.get("close_time"))


def download(api):
    out = []
    for e in api.pages("/events", "events", status="open", limit=200, with_nested_markets="true"):
        ms = [contract(m) for m in e.get("markets") or [] if m.get("status") in ("active", "open")]
        if ms:
            out.append(dict(event=e["event_ticker"], series=e.get("series_ticker"), category=e.get("category") or "", title=e.get("title") or "", sub=e.get("sub_title") or "",
                            volume24=sum(m["volume24"] for m in ms), markets=ms))
    return out


def stored():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return dict(ts=0, events=[])


def universe(max_age=3600, api=None, info=False):
    """All open events with their contracts, at most max_age seconds old. Prices in it are as old as the list."""
    d = stored()
    if time.time() - d["ts"] > max_age:
        d = dict(ts=time.time(), events=download(api or Kalshi(rate=5)))
        tmp = FILE.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d))
        tmp.replace(FILE)
    return d if info else d["events"]


def words(s):
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in re.findall(r"[a-z0-9]+", str(s).lower()) if w not in SMALL]


def find(query, events, n=10):
    """Events that match the words best. Rare words, words in the title and busy events count more."""
    q = set(words(query))
    text = [set(words(f"{e['title']} {e['sub']} {e['category']} {e['series']} " + " ".join(m["name"] for m in e["markets"]))) for e in events]
    seen = Counter(w for t in text for w in t & q)
    rare = {w: math.log(1 + len(events) / seen[w]) for w in seen}
    title = [set(words(e["title"])) for e in events]
    scored = [(sum(rare[w] * (1.5 if w in h else 1) for w in t & q) * (1 + .2 * math.log10(1 + e["volume24"])), e["volume24"], i) for i, (t, h, e) in enumerate(zip(text, title, events)) if t & q]
    return [events[i] for s, _, i in sorted(scored, reverse=True)[:n]]
