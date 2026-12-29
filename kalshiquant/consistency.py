"""Looks for open Kalshi markets whose prices contradict each other. Reads public data only.
python -m kalshiquant.consistency once          one sweep of all open events (about 4 minutes)
python -m kalshiquant.consistency run MINUTES   repeated sweeps, then stops
Plan and definitions: docs/experiments/consistency.md"""
import bisect, heapq, json, math, re, sys, time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from .config import DATA
from .fees import fee
from .kalshi import Kalshi

OUT = DATA / "consistency"
RATE, MIN_NET, MIN_SETS, DELAYS = 0.5, 1.0, 10, (0, 15, 60)
LO, HI = (-math.inf, 0), (math.inf, 0)
NO_TIES = {"KXNBAGAME", "KXNHLGAME", "KXNCAAMBGAME", "KXNCAAWBGAME", "KXNCAAFGAME", "KXNFLGAME"}
NUM = r"(?:(?<![\w.])-)?\$?\d[\d,]*(?:\.\d+)?"
PATH = re.compile(r"\b(any|ever|once|some point|issuance|highest|lowest|peak|hits?|reach(?:es)?)\b")   # a high and a low can both happen


# ---------- reading rules ----------
def clean(s):
    s = re.sub(r"(Kalshi|Luminate Data, LLC) is (not affiliated|a neutral).*", "", s or "", flags=re.S)
    return re.sub(r"\s+", " ", s).strip().lower()


def num(s):
    return float(re.sub(r"[$,]", "", s))


def strip_strike(text, strikes):
    """Replace the strike and its comparison words with @, leaving dates and other numbers alone. None if the strike is not there."""
    hits = []
    strikes = list(strikes) + [k / u for k in strikes if k >= 1e4 for u in (1e3, 1e6, 1e9)]
    for m in re.finditer(NUM, text):
        v = num(m.group())
        if any(abs(v - k) < .011 * (abs(k) > 50) + 1e-6 or (k % 1 == .5 and v == k + .5 and text[m.end():m.end() + 1] == "+") for k in strikes):
            before = text[max(0, m.start() - 30):m.start()]
            near = bool(re.search(r"(above|below|over|under|than|least|most|between|exactly|to|and|-|–)\s*\$?$", before)) or text[m.end():m.end() + 1] == "+"
            hits.append((near, m))
    if not hits:
        return None
    if any(n for n, _ in hits):
        hits = [h for h in hits if h[0]]
    a = hits[0][1].start()
    b = hits[0][1].end()
    for _, m in hits[1:]:
        if m.start() - b > 8:
            break
        b = m.end()
    pre = re.sub(r"(is |has |be )?(strictly )?(greater than or equal to|less than or equal to|greater than|less than|more than|at least|at most|above|below|"
                 r"over|under|between|exactly)\s*\$?$", "", text[:a])
    return re.sub(r"\s+", " ", pre.rstrip() + " @ " + re.sub(r"^\+|^ or (above|below|more|fewer|less)", "", text[b:]).lstrip())


def direction(text, strikes):
    """What the rule's own words say about the strike: up, down, range, exact or None. The strike_type field is sometimes wrong."""
    for m in re.finditer(NUM, text):
        if not strip_strike(m.group() + text[m.end():m.end() + 1], strikes):
            continue
        a, b = text[max(0, m.start() - 32):m.start()], text[m.end():m.end() + 22]
        for w, p, q in (("exact", r"exactly\s*\$?$", None), ("range", r"between\s*\$?$|\bfrom\s*\$?$", r"\s*(-|–|to)\s*\$?-?\d"),
                        ("up", r"(above|over|greater than( or equal to)?|more than|at least|exceeds?)\s*\$?$", r"\+|\S*\s*or (above|more|higher|greater)"),
                        ("down", r"(below|under|less than( or equal to)?|fewer than|at most)\s*\$?$", r"\S*\s*or (below|less|fewer|lower)")):
            if re.search(p, a) or (q and re.match(q, b)):
                return w


def interval(m):
    """YES interval as cuts: (v, 0) is just below v, (v, 1) just above v."""
    t, f, c = m.get("strike_type"), m.get("floor_strike"), m.get("cap_strike")
    if t == "greater" and f is not None:
        return (f, 1), HI
    if t == "greater_or_equal" and f is not None:
        return (f, 0), HI
    if t == "less" and c is not None:
        return LO, (c, 0)
    if t == "less_or_equal" and c is not None:
        return LO, (c, 1)
    if t == "between" and f is not None and c is not None and f <= c:
        return (f, 0), (c, 1)


def tick(m, text):
    """Smallest step the settlement value can move, only when stated."""
    d = (m.get("custom_strike") or {}).get("round_digits")
    if d not in (None, ""):
        return 10.0 ** -int(d)
    if re.search(r"one decimal place|single-decimal|nearest tenth", text):
        return .1
    if re.search(r"two decimal places|2 decimal places|s&p 500 index|nasdaq 100 index", text):
        return .01
    if re.search(r"whole degree|nearest degree|whole number|nearest integer", text):
        return 1.0
    return 0.0


DATE = re.compile(r"\b(before|by) ((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}, \d{4})")


def when(s):
    p = re.match(r"([a-z]{3})[a-z]*\.? (\d+), (\d+)", s)
    return datetime(int(p[3]), "jan feb mar apr may jun jul aug sep oct nov dec".split().index(p[1]) + 1, int(p[2])).toordinal()


class Leg:
    __slots__ = "ticker event series yb ya ybs yas mult expires span strict tick me title rules".split()

    def __init__(s, **k):
        for a in s.__slots__:
            setattr(s, a, k.get(a))


def price(m, k):
    v = m.get(k)
    return float(v) if v not in (None, "") else 0.0


def legs(event, mult):
    """[(loose key, leg)] for the active markets of one event. A leg appears once for each relationship it can join."""
    out, src = [], tuple(sorted(x.get("name") or "" for x in event.get("settlement_sources") or []))
    ev, series = event["event_ticker"], event["series_ticker"]
    teams = re.match(r"(.+?) vs\.? (.+?)(?::|$)", event.get("title") or "")
    teams = [t.strip().lower() for t in teams.groups()] if teams else None
    for m in event["markets"]:
        if m["status"] != "active":
            continue
        r1, r2 = clean(m.get("rules_primary")), clean(m.get("rules_secondary"))
        base = dict(ticker=m["ticker"], event=ev, series=series, yb=price(m, "yes_bid_dollars"), ya=price(m, "yes_ask_dollars"),
                    ybs=price(m, "yes_bid_size_fp"), yas=price(m, "yes_ask_size_fp"), mult=mult.get(series, 1.0),
                    expires=m.get("expected_expiration_time") or m["close_time"], title=f"{event.get('title')} | {m.get('yes_sub_title')}", rules=[r1, r2])
        issue = m.get("open_time", "")[:16] if re.search(r"issuance|issued|market open", r1 + r2) else ""
        end = m.get("latest_expiration_time")

        def add(key, span, r2=r2, step=0.0, src=src, me=False, end=end):
            out.append((key, Leg(**base, span=span, strict=(key, r2, src, end, issue), tick=step, me=me)))
        if event.get("mutually_exclusive"):
            add(("me", ev), None, r2="", me=True)
        iv = interval(m)
        strikes = [k for k in (m.get("floor_strike"), m.get("cap_strike")) if k is not None]
        if iv:
            t1, says = strip_strike(r1, strikes), direction(r1, strikes)
            field = "up" if iv[1] == HI else "down" if iv[0] == LO else "exact" if iv[0][0] == iv[1][0] else "range"
            if says == "exact" and len(set(strikes)) == 1:
                iv, field = ((strikes[0], 0), (strikes[0], 1)), "exact"
            if t1 and says in (None, field) and "||" not in r1:
                way = (field,) if PATH.search(t1 + " " + r2) or says is None else ()
                add(("line", t1) + way, iv, r2=(strip_strike(r2, strikes) or r2), step=tick(m, r1 + " " + r2))
        elif not strikes and "||" not in r1:
            d = DATE.findall(r1)
            if len(d) == 1:
                f = lambda s: s.replace(d[0][1], "@")
                add(("date", ev, f(r1)), (LO, (when(d[0][1]), 0)), r2=f(r2), end="")
            n = re.search(r"\btop[- ]?(\d+)\b", r1)
            if n:
                add(("top", r1[:n.start(1)] + "@" + r1[n.end(1):]), (LO, (int(n[1]), 1)))
        if teams and re.search(r"(GAME|SPREAD)$", series) and not re.search(r"[1-4][HQP]", series):
            g = re.search(r"\b(?:in |wins )the (.+? vs\.? .+? game.*?), then", r1)
            wide = re.sub(r"(wins |in )?the " + re.escape(" vs ".join(teams)), "the", r2)
            wide = re.sub(r"both markets", "all markets", wide)
            for i, t in enumerate(teams):
                sp = re.match(r"if " + re.escape(t) + r" wins by (?:more than|over) ([\d.]+)", r1)
                wn = re.match(r"if " + re.escape(t) + r" wins the ", r1)
                if g and (sp or wn):
                    v = float(sp[1]) if sp else 0.0
                    add(("margin", g[1]), ((v, 1), HI) if i == 0 else (LO, (-v, 0)), r2=wide)
    # winner events whose list is provably complete
    act = [m for m in event["markets"] if m["status"] == "active"]
    if event.get("mutually_exclusive") and teams and len(act) == len(event["markets"]):
        names = [(m.get("yes_sub_title") or "").strip().lower() for m in act]
        tie = [n for n in names if n in ("tie", "draw")]
        full = (len(act) == 2 and series in NO_TIES and set(names) == set(teams)) or (len(act) == 3 and len(tie) == 1 and set(names) - set(tie) == set(teams))
        if full:
            for n, (k, l) in zip(names, [x for x in out if x[0] == ("me", ev)]):
                i = 0 if n == teams[0] else 2 if n == teams[1] else 1
                span = [(LO, (0, 0)), ((0, 0), (0, 1)), ((0, 1), HI)][i]
                if len(act) == 2:
                    span = (LO, (0, 0)) if i == 0 else ((0, 0), HI)
                c = Leg(**{a: getattr(l, a) for a in Leg.__slots__})
                c.span, c.me, c.strict = span, False, (("winner", ev), clean(act[0].get("rules_secondary")), src, "", "")
                out.append((("winner", ev), c))
    return out


# ---------- searching one group ----------
def raw_fee(p, mult):
    return .07 * mult * p * (1 - p)


def reaches(right, left, step):
    """True if no attainable value lies between a cut that ends one bet and the cut that starts the next."""
    return right >= left or (step > 0 and right[1] == 1 and left[1] == 0 and left[0] - right[0] <= step * 1.0001)


def assumed(ls):
    """Step suggested by the decimals of the strikes, for ranges whose rules state no precision. Good for tier B only."""
    vals = [c[0] for l in ls for c in l.span if math.isfinite(c[0])]
    return next((10.0 ** -d for d in range(5) if all(abs(v * 10 ** d - round(v * 10 ** d)) < 1e-6 for v in vals)), 0.0)


def cover(ls, step=None):
    """Cheapest set of bets that wins at least $1 whatever happens. Returns (profit a set before rounding, [(leg, side)])."""
    step = min((l.tick for l in ls), default=0) if step is None else step
    iv = []
    for l in ls:
        a, b = l.span
        if 0 < l.ya < 1 and l.yas >= 1:
            iv.append((b, a, l.ya + raw_fee(l.ya, l.mult), l, "yes"))
        na = 1 - l.yb
        if 0 < l.yb < 1 and l.ybs >= 1 and (a == LO or b == HI):
            s = (b, HI) if a == LO else (LO, a)
            iv.append((s[1], s[0], na + raw_fee(na, l.mult), l, "no"))
    iv.sort(key=lambda x: (x[0], x[2]))
    rights, stack, best = [], [], None       # stack: larger right end always costs more
    for b, a, c, l, side in iv:
        prev = None
        if a != LO:
            i = bisect.bisect_left(rights, a)
            if i > 0 and reaches(rights[i - 1], a, step):
                i -= 1
            if i == len(rights):
                continue
            prev = stack[i]
        node = (c + (prev[0] if prev else 0), l, side, prev)
        if b == HI:
            if best is None or node[0] < best[0]:
                best = node
            continue
        while stack and stack[-1][0] >= node[0]:
            stack.pop(), rights.pop()
        if not rights or rights[-1] < b:
            stack.append(node), rights.append(b)
    if best is None:
        return None
    cost, out = best[0], []
    while best:
        out.append((best[1], best[2]))
        best = best[3]
    return 1 - cost, out


def pack(ls):
    """Bets of which at most one can win, richest total. We buy the other side of each: worst case pays n - 1."""
    iv = []
    for l in ls:
        if 0 < l.yb < 1 and l.ybs >= 1:
            iv.append((l, "no", l.yb - raw_fee(l.yb, l.mult), l.span))
        if l.span and 0 < l.ya < 1 and l.yas >= 1 and (l.span[0] == LO or l.span[1] == HI):
            a, b = l.span
            iv.append((l, "yes", 1 - l.ya - raw_fee(l.ya, l.mult), (b, HI) if a == LO else (LO, a)))
    iv = [x for x in iv if x[2] > 0]
    if ls and ls[0].me:
        return (sum(x[2] for x in iv) - 1, [x[:2] for x in iv]) if len(iv) > 1 else None
    iv.sort(key=lambda x: x[3][1])
    ends, best, take = [x[3][1] for x in iv], [0.0], []
    for i, x in enumerate(iv):
        p = bisect.bisect_right(ends, x[3][0], 0, i)
        w = x[2] + best[p]
        take.append((w > best[-1], p))
        best.append(max(best[-1], w))
    out, i = [], len(iv)
    while i > 0:
        t, p = take[i - 1]
        if t:
            out.append(iv[i - 1][:2])
        i = p if t else i - 1
    return (best[-1] - 1, out) if len(out) > 1 else None


# ---------- pricing with real books ----------
def ladder(book, side):
    """Asks for one side, best first, from the resting bids on the other side: [(price, size)]."""
    b = book.get("no_dollars" if side == "yes" else "yes_dollars") or []
    return sorted((round(1 - float(p), 6), float(q)) for p, q in b if float(q) > 0)


def cost(asks, n, mult):
    """Dollars to buy n contracts; the fee is rounded up on every price level."""
    c = 0.0
    for p, q in asks:
        k = min(n, q)
        c += k * p + fee(p, k, mult)
        n -= k
        if n <= 1e-9:
            return c
    return None


def best_size(ladders, mults, payout, most=None):
    """(net, sets, cost) with the largest worst-case profit; whole sets only."""
    depth = min((sum(q for _, q in a) for a in ladders), default=0)
    if most is not None:
        depth = min(depth, most)
    sizes = {int(depth)}
    for a in ladders:
        s = 0
        for _, q in a:
            s += q
            if s <= depth:
                sizes.add(int(s))
    best = (0.0, 0, 0.0)
    for n in sizes:
        if n < 1:
            continue
        c = sum(cost(a, n, m) for a, m in zip(ladders, mults))
        if best[1] == 0 or payout * n - c > best[0]:
            best = (round(payout * n - c, 4), n, round(c, 4))
    return best


def evaluate(kind, picks, books, thin=True):
    """Best worst-case trade now. For packs, legs that are too thin may be dropped, since any subset is still valid."""
    picks = [p for p in picks if ladder(books.get(p[0].ticker, {}), p[1])] if kind == "pack" and thin else list(picks)
    top = None
    while len(picks) >= 2 or (kind == "cover" and picks):
        L = [ladder(books.get(l.ticker, {}), s) for l, s in picks]
        if any(not a for a in L):
            return top
        net, n, c = best_size(L, [l.mult for l, _ in picks], 1 if kind == "cover" else len(picks) - 1)
        if top is None or net > top["net"]:
            top = dict(net=net, sets=n, cost=c, picks=list(picks))
        if kind == "cover" or not thin or len(picks) == 2:
            return top
        depth = [sum(q for _, q in a) for a in L]
        picks.pop(depth.index(min(depth)))
    return top


def tier(picks):
    """A when every leg settles by the same rules, otherwise B."""
    return "A" if len({l.strict for l, _ in picks}) == 1 else "B"


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def hit(r):
    return bool(r) and r["net"] >= MIN_NET and r["sets"] >= MIN_SETS


# ---------- scanning ----------
class Scan:
    def __init__(self):
        OUT.mkdir(parents=True, exist_ok=True)
        self.api = Kalshi(RATE)
        self.api.lim.lo = self.api.lim.hi = RATE
        self.mult = {s["ticker"]: float(s.get("fee_multiplier", 1)) for s in self.api.get("/series")["series"]}
        self.due, self.n, self.waiting, self.requests = [], 0, set(), 1
        self.sweep_no = 0

    def log(self, name, row):
        with open(OUT / f"{name}.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")

    def books(self, tickers):
        self.requests += 1
        j = self.api.get("/markets/orderbooks", tickers=tickers)
        return {b["ticker"]: b["orderbook_fp"] for b in j["orderbooks"]}

    def push(self, at, c, stage):
        self.n += 1
        heapq.heappush(self.due, (at, self.n, c, stage))

    def follow(self, block=False):
        """Fetch books for candidates that are due, as many as fit in one request."""
        while self.due and (block or self.due[0][0] <= time.time()):
            time.sleep(max(0, self.due[0][0] - time.time()))
            batch, names = [], []
            while self.due and self.due[0][0] <= time.time() + 1:
                more = [l.ticker for l, _ in self.due[0][2]["picks"] if l.ticker not in names]
                if batch and len(names) + len(more) > 100:
                    break
                names += more
                batch.append(heapq.heappop(self.due))
            got, t = {}, time.time()
            for i in range(0, len(names), 100):
                got.update(self.books(names[i:i + 100]))
            for _, _, c, stage in batch:
                self.check(c, stage, got, t, len(names) > 100)

    def check(self, c, stage, got, t, split):
        picks = c["picks"]
        r = evaluate(c["kind"], picks, got, thin=stage == 0)
        if stage == 0:
            if r:
                c["picks"], c["sets"] = r["picks"], r["sets"]
            c["t0"], c["key"] = t, f"{int(t)}-{c['group'][:80]}"
        same = None
        if stage and r is not None:
            L = [ladder(got.get(l.ticker, {}), s) for l, s in picks]
            pay = 1 if c["kind"] == "cover" else len(picks) - 1
            q = min(c["sets"], int(min(sum(x for _, x in a) for a in L)))
            same = [q, round(pay * q - sum(cost(a, q, l.mult) for a, (l, _) in zip(L, picks)), 4)] if q >= 1 else [0, 0.0]
        picks = c["picks"]
        days = max(1 / 24, (max(ts(l.expires) for l, _ in picks) - t) / 86400)
        row = dict(key=c["key"], ts=t, wait=round(t - c["t0"], 1), stage=stage, sweep=c["sweep"], group=c["group"], type=c["type"], kind=c["kind"], tier=c["tier"],
                   listed=round(c["edge"], 5), hit=hit(r), net=r and r["net"], sets=r and r["sets"], cost=r and r["cost"], days=round(days, 3),
                   annual=r and r["cost"] and round(r["net"] / r["cost"] * 365 / days, 4), same_size=same, split_request=split,
                   legs=[[l.ticker, s] + [ladder(got.get(l.ticker, {}), s)[:3]] for l, s in picks])
        if stage == 0 and hit(r):
            row["rules"] = {l.ticker: [l.title] + l.rules for l, _ in picks[:12]}
        self.log("checks", row)
        if stage == 0 and not hit(r):
            self.waiting.discard(c["id"])
        elif stage + 1 < len(DELAYS):
            self.push(c["t0"] + DELAYS[stage + 1], c, stage + 1)
        else:
            self.waiting.discard(c["id"])

    def sweep(self):
        self.sweep_no += 1
        groups, strict, stats, best, seen = defaultdict(list), defaultdict(list), Counter(), {}, set()
        t0, cur, tested = time.time(), None, set()
        while True:
            self.follow()
            self.requests += 1
            j = self.api.get("/events", status="open", limit=200, with_nested_markets="true", **({"cursor": cur} if cur else {}))
            touched = {}
            for e in j["events"]:
                stats["events"] += 1
                stats["markets"] += len(e["markets"])
                stats["active"] += sum(m["status"] == "active" for m in e["markets"])
                stats["two_sided"] += sum(m["status"] == "active" and price(m, "yes_bid_dollars") > 0 and 0 < price(m, "yes_ask_dollars") < 1 for m in e["markets"])
                for k, l in legs(e, self.mult):
                    groups[k].append(l)
                    strict[l.strict].append(l)
                    touched[("loose", k)] = groups[k]
                    touched[("strict", l.strict)] = strict[l.strict]
            for (how, k), ls in touched.items():
                if len(ls) < 2 or (how == "loose" and len({l.strict for l in ls}) == 1):
                    continue
                key = k[0] if how == "strict" else k
                tested.add((how, k))
                loose_step = how == "strict" and key[0] == "line" and any(l.tick == 0 for l in ls) and any(LO != l.span[0] and l.span[1] != HI for l in ls)
                for kind, f in (("cover", cover), ("pack", pack), ("cover?", lambda x: cover(x, assumed(x)))):
                    if (ls[0].me and kind != "pack") or (kind == "cover?" and not loose_step):
                        continue
                    r = f(ls)
                    if not r:
                        continue
                    edge, picks = r
                    grade = "B" if kind == "cover?" else tier(picks)
                    b = (key[0], grade)
                    if b not in best or edge > best[b][0]:
                        best[b] = (round(edge, 5), [[l.ticker, s] for l, s in picks[:6]])
                    ident = frozenset((l.ticker, s) for l, s in picks)
                    if edge <= 0 or ident in seen:
                        continue
                    seen.add(ident)
                    stats["candidates"] += 1
                    if ident not in self.waiting:
                        self.waiting.add(ident)
                        self.push(time.time(), dict(id=ident, picks=picks, kind=kind.strip("?"), type=key[0], group=str(key[1]), tier=grade, edge=edge, sweep=self.sweep_no), 0)
            cur = j.get("cursor")
            if not cur or not j["events"]:
                break
        sizes = Counter((k[0][0] if how == "strict" else k[0], "A" if how == "strict" else "mixed") for how, k in tested)
        row = dict(sweep=self.sweep_no, start=t0, seconds=round(time.time() - t0, 1), **stats, groups={"/".join(k): v for k, v in sizes.items()},
                   best={"/".join(k): v for k, v in best.items()}, requests=self.requests)
        self.log("sweeps", row)
        return row


def main(argv):
    if argv[:1] not in (["once"], ["run"]) or (argv[0] == "run" and len(argv) != 2):
        sys.exit(__doc__)
    end = time.time() + (60 * float(argv[1]) if argv[0] == "run" else 0)
    s, start = Scan(), time.time()
    while True:
        r = s.sweep()
        print(json.dumps({k: v for k, v in r.items() if k != "best"}), flush=True)
        if time.time() >= end:
            break
    s.follow(block=True)
    rows = [json.loads(x) for x in open(OUT / "checks.jsonl")] if (OUT / "checks.jsonl").exists() else []
    for r in rows:
        if r["ts"] >= start and r["hit"] and r["tier"] == "A":
            print(f"{r['wait']:.0f}s  ${r['net']:.2f} on ${r['cost']:.2f} ({r['sets']} sets, {r['days']} days)  {r['type']}  {[(x[0], x[1]) for x in r['legs'][:4]]}")
    print("Read the rules of every leg before believing any line above. This tool never trades.")


if __name__ == "__main__":
    main(sys.argv[1:])
