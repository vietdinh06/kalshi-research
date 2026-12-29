"""Two play-money accounts, NFL and crypto, that bet our own formulas against live Kalshi prices. Public data, no real orders.
python -m kalshiquant.sim run | stop | once [--data DIR]

Rules: docs/experiments/sim.md. data/sim/<account>.jsonl is the record; everything else is rebuilt from it."""
import fcntl, json, math, os, signal, sys, threading, time
from datetime import datetime
from pathlib import Path
import httpx
from . import pid
from . import verdict as V
from .board import GAME, STAT, describe
from .config import API, DATA, STATE
from .crypto import COINS, MINUTES
from .crypto_live import RULE
from .fees import ev, fee
from .kalshi import PUBLIC, Kalshi

START, BUST, QUOTE_S, LOW, HIGH = 5000.0, 50.0, 5, .03, .97
RULES = {
    "nfl": dict(edge=.05, spread=.10, gap=.25, drift=.05, kelly=.5, bet=.025, event=.075, open=.90, every=300, scan_s=2700, before_s=300),
    "crypto": dict(edge=.02, spread=.05, gap=.20, drift=.01, kelly=.5, bet=.03, event=.05, open=.90, every=60, mark_s=20, fresh_s=5)}
NAME = {"nfl": "NFL", "crypto": "Crypto"}
TEXT = {
    "nfl": "Bets our own NFL model against the live Kalshi price whenever it sees more than 5 cents of edge after fees. This model lost to Kalshi in testing; the bets are here to show what that looks like.",
    "crypto": "Bets our frozen BTC and ETH formulas against the live 15-minute Kalshi price whenever they see more than 2 cents of edge after fees. Neither formula passed its test."}
NOTE = {
    "nfl": "Play money. The model behind these bets was less accurate than Kalshi's price in testing, where its bets returned -4.3%, so expect losses. Up to 2.5% of the account per bet and 7.5% per game.",
    "crypto": "Play money. In testing the BTC rule returned +11.3% and the ETH rule -11.8%, both too uncertain to trust, and this account bets more often than those rules did. Up to 3% of the account per bet and 5% per 15-minute window."}
stop = threading.Event()
stamp = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
cents = lambda x: f"{100 * x:.1f}".removesuffix(".0")


class Quotes(Kalshi):
    """The public client at 0.4 requests a second. One try per call: a failed quote means no bet, not a late one."""
    def __init__(self):
        super().__init__(.4)
        self.lim.lo, self.lim.hi, self.sent = .1, .4, 0.0
        self.http = httpx.Client(timeout=6)

    def get(self, path, **params):
        if not PUBLIC.fullmatch(path) or ".." in path:
            raise ValueError(f"Not a public market-data path: {path!r}")
        self.lim.wait()
        self.sent = time.time()
        r = self.http.get(API + path, params=params)
        if r.status_code == 429 or r.status_code >= 500:
            self.lim.limited()
        r.raise_for_status()
        self.lim.ok()
        return r.json()

    def markets(self, tickers):
        out = {}
        for i in range(0, len(tickers), 100):
            out |= {m["ticker"]: m for m in self.get("/markets", tickers=",".join(tickers[i:i + 100]), limit=1000)["markets"]}
        return out

    def books(self, tickers):
        """Best YES bid and offer with sizes. This endpoint is not cached. A side nobody quotes is None."""
        out = {}
        for i in range(0, len(tickers), 100):
            for b in self.get("/markets/orderbooks", tickers=tickers[i:i + 100])["orderbooks"]:
                best = lambda k: max(((float(p), float(n)) for p, n in b["orderbook_fp"].get(k) or []), default=(None, 0.0))
                (bid, bid_n), (no, ask_n) = best("yes_dollars"), best("no_dollars")
                out[b["ticker"]] = dict(bid=bid, ask=None if no is None else round(1 - no, 6), bid_n=bid_n, ask_n=ask_n, ts=self.sent)
        return out


# ---------- the account ----------
class Account:
    """State is a replay of the log. record() saves a line to disk before it changes anything."""
    def __init__(self, name, folder):
        self.name, self.R, self.path = name, RULES[name], Path(folder) / f"{name}.jsonl"
        self.cash = self.put_in = self.worst = self.peak = 0.0
        self.started, self.rules, self.busts, self.bad = None, None, 0, 0
        self.bets, self.open, self.closed, self.groups, self.events, self.curve = {}, {}, [], set(), {}, []
        if self.path.exists():
            for x in self.path.read_text().splitlines():
                try:
                    e = json.loads(x)
                except ValueError:
                    self.bad += bool(x.strip())  # a line cut off by a crash never took effect
                    continue
                self.apply(e)

    def begin(self, now):
        if self.started is None:
            self.record(dict(type="start", ts=now, amount=START))
            self.record(dict(type="point", ts=now, equity=START, marks={}))
        rules = json.loads(json.dumps(self.R | dict(text=TEXT[self.name])))
        if self.rules != rules:
            self.record(dict(type="rules", ts=now, rules=rules))

    def record(self, e):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "ab+") as f:
                if f.tell():
                    f.seek(-1, 2)
                    if f.read(1) != b"\n":
                        f.write(b"\n")
                f.write(json.dumps(e, allow_nan=False).encode() + b"\n")
                f.flush()
                os.fsync(f.fileno())
        except OSError as x:  # unsure what reached the disk, so stop; a restart replays the file
            raise SystemExit(f"Could not write {self.path}: {x}")
        self.apply(e)

    def apply(self, e):
        t = e["type"]
        if t == "start" and self.started is None:
            self.started, self.cash, self.put_in, self.peak = e["ts"], e["amount"], e["amount"], e["amount"]
        elif t == "rules":
            self.rules = e["rules"]
        elif t == "bet" and e["id"] not in self.bets:
            b = {k: v for k, v in e.items() if k != "type"} | dict(outcome=None, net=None, settled_ts=None)
            b["value"] = b["qty"] * b["mark"]
            self.bets[b["id"]] = self.open[b["id"]] = b
            self.groups.add(b["group"])
            self.events[b["event"]] = self.events.get(b["event"], 0.0) + b["cost"]
            self.cash -= b["cost"]
        elif t == "settle" and e["id"] in self.open:
            b = self.open.pop(e["id"])
            if e["yes_value"] is None:
                paid, b["outcome"] = b["cost"], None
            else:
                b["outcome"] = e["yes_value"] if b["side"] == "yes" else round(1 - e["yes_value"], 6)
                paid = b["qty"] * b["outcome"]
            b |= dict(mark=b["outcome"], value=paid, net=round(paid - b["cost"], 6), settled_ts=e["settled_ts"],
                      result={None: "void", 1: "won", 0: "lost"}.get(b["outcome"], "partial"))
            self.cash += paid
            self.closed.append(b)
        elif t == "bust":
            self.busts += 1
            self.cash += e["added"]
            self.put_in += e["added"]
            self.peak = 0.0
            self.curve[-1]["bust"] = True
        elif t == "point":
            for i, m in e["marks"].items():
                if i in self.open:
                    self.open[i] |= dict(mark=m, value=self.open[i]["qty"] * m)
            self.peak = max(self.peak, e["equity"])
            self.worst = max(self.worst, 1 - e["equity"] / self.peak if self.peak else 0)
            self.curve.append(dict(ts=round(e["ts"]), equity=round(e["equity"], 2), pnl=round(e["equity"] - self.put_in, 2)))

    @property
    def equity(self):
        return self.cash + sum(b["value"] for b in self.open.values())

    def point(self, now, marks):
        """Revalue the open bets, add a chart point, and start a new round if the money is gone."""
        marks = {i: m for i, m in marks.items() if i in self.open and m != self.open[i]["mark"]}
        eq = self.cash + sum(b["qty"] * marks.get(i, b["mark"]) for i, b in self.open.items())
        self.record(dict(type="point", ts=now, equity=round(eq, 6), marks=marks))
        if eq < BUST:
            self.record(dict(type="bust", ts=now, equity=round(eq, 6), added=round(START - eq, 6)))
            self.record(dict(type="point", ts=now, equity=round(self.equity, 6), marks={}))

    def size(self, chance, price, shown, event):
        """Whole contracts to buy. Every limit is a share of current equity, so a loss can only shrink it."""
        R, eq = self.R, self.equity
        c = price + .07 * price * (1 - price)
        room = min(R["kelly"] * (chance - c) / (1 - c) * eq, R["bet"] * eq, R["event"] * eq - self.events.get(event, 0.0),
                   R["open"] * eq - sum(b["cost"] for b in self.open.values()), self.cash)
        q = min(int(max(0.0, room) / c), int(shown))
        while q > 0 and q * price + fee(price, q) > room:
            q -= 1
        return q if q > 0 and q * price >= .2 * R["bet"] * eq else 0

    def buy(self, s, q):
        """One bet from signal s at fresh quote q, if it still qualifies right now. Returns the bet or the reason there is none."""
        now, R = time.time(), self.R
        i = f"{self.name}:{s['ticker']}"
        if i in self.bets or s["group"] in self.groups:
            return "already bet"
        if not q or not 0 <= now - q["ts"] <= QUOTE_S or q["bid"] is None or q["ask"] is None:
            return "no fresh quote"
        if now >= s["last"]:
            return "too late"
        o = offer(s["p"], q, R)
        if not o or o["side"] != s["side"]:
            return "edge is gone"
        if max(abs(q["bid"] - s["saw"][0]), abs(q["ask"] - s["saw"][1])) > R["drift"] + 1e-9:  # an old forecast against a new price invents an edge
            return "price moved"
        n = self.size(o["chance"], o["price"], o["shown"], s["event"])
        if not n or ev(o["chance"], o["price"], n) <= R["edge"]:
            return "stake too small"
        f, yes = fee(o["price"], n), o["side"] == "yes"
        b = dict(type="bet", id=i, ts=now, ticker=s["ticker"], title=s["title"], plain=s["plain"](o["side"]), side=o["side"], qty=n, price=o["price"], fee=f,
                 cost=round(n * o["price"] + f, 6), chance=round(o["chance"], 6), market_chance=round(o["mid"] if yes else 1 - o["mid"], 6),
                 why=f"{s['why']} Our formula says {cents(o['chance'])}%, the price is {cents(o['price'])} cents, so the edge after fees is {cents(o['edge'])} cents.",
                 closes=s["closes"], mark=round(q["bid"] if yes else 1 - q["ask"], 6), event=s["event"], group=s["group"], round=self.busts + 1, shown=o["shown"], quote_ts=q["ts"],
                 forecast_ts=s["made"], forecast_age=round(now - s["made"], 1), input_age=round(now - s["asof"], 1), saw_bid=s["saw"][0], saw_ask=s["saw"][1])
        self.record(b)
        return self.bets[i]

    def settle(self, markets, now):
        for i, b in list(self.open.items()):
            m = markets.get(b["ticker"])
            if not m or m.get("status") != "finalized":
                continue
            v = m.get("settlement_value_dollars")
            v = float(v) if v not in (None, "") else {"yes": 1.0, "no": 0.0}.get(m.get("result"))
            if v is None and m.get("result") != "void":
                continue  # finalized but no value yet
            if v is not None and not 0 <= v <= 1:
                continue
            self.record(dict(type="settle", id=i, ts=now, yes_value=v, settled_ts=stamp(m["settlement_ts"]) if m.get("settlement_ts") else now))

    def view(self, now):
        eq, net = self.equity, [b["net"] for b in self.closed]
        show = lambda b: {k: v for k, v in b.items() if k not in ("event", "group", "quote_ts", "shown")}
        realized, unrealized = sum(net), sum(b["value"] - b["cost"] for b in self.open.values())
        return dict(name=NAME[self.name], rule=TEXT[self.name], start=START, started=self.started, cash=round(self.cash, 2), equity=round(eq, 2),
                    pnl=round(eq - self.put_in, 2), pnl_pct=(eq - self.put_in) / self.put_in, realized=round(realized, 2), unrealized=round(unrealized, 2),
                    fees=round(sum(b["fee"] for b in self.bets.values()), 2), bets=len(self.bets), wins=sum(n > 0 for n in net), losses=sum(n < 0 for n in net),
                    staked=round(sum(b["cost"] for b in self.bets.values()), 2), worst_drop=self.worst, busts=self.busts, put_in=round(self.put_in, 2), note=NOTE[self.name],
                    curve=thin(self.curve, now), open=[show(b) for b in sorted(self.open.values(), key=lambda b: (b["closes"], b["ts"]))],
                    closed=[show(b) for b in self.closed[-200:]][::-1])


def thin(curve, now):
    """Recent points in full, older ones coarser. The first point, the last point and busts always stay."""
    out, seen = [], set()
    for i in range(len(curve) - 1, -1, -1):
        x = curve[i]
        age = now - x["ts"]
        step = 1 if age <= 6 * 3600 else 900 if age <= 7 * 86400 else 3600 if age <= 30 * 86400 else 21600
        key = (step, x["ts"] // step)
        if i in (0, len(curve) - 1) or x.get("bust") or step == 1 or key not in seen:
            out.append(x)
            seen.add(key)
    return out[::-1]


# ---------- signals ----------
def offer(p, q, R):
    """The better side at this quote, or None if it breaks a rule."""
    bid, ask = q["bid"], q["ask"]
    if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in (p, bid, ask)) or not (0 < p < 1 and 0 < bid < ask < 1):
        return None
    mid = (bid + ask) / 2
    if ask - bid > R["spread"] + 1e-9 or abs(p - mid) > R["gap"]:
        return None
    sides = [dict(side=s, chance=c, price=round(x, 6), shown=n, mid=mid, edge=c - x - .07 * x * (1 - x))
             for s, c, x, n in (("yes", p, ask, q.get("ask_n", 0)), ("no", 1 - p, 1 - bid, q.get("bid_n", 0))) if LOW <= round(x, 6) <= HIGH]
    best = max(sides, key=lambda o: o["edge"], default=None)
    return best if best and best["edge"] > R["edge"] else None


def nfl_signals(d, now):
    """Every contract the model likes at the last scan's prices, largest edge first."""
    R, out = RULES["nfl"], []
    if not 0 <= now - (d.get("ts") or 0) <= R["scan_s"]:
        return out
    for x in d.get("rows", []):
        g, p, kick = GAME.fullmatch(x["title"]), x.get("model"), x.get("kick_ts")
        if not g or not kick or not isinstance(p, (int, float)) or not LOW <= p <= HIGH or not now < kick - R["before_s"] or kick > now + 8 * 86400:
            continue
        o = offer(p, x, R)
        if not o:
            continue
        series, code = x["ticker"].split("-")[:2]
        what = g[1].split(":")[0] if series in STAT else "total" if series == "KXNFLTOTAL" else "result"
        out.append(dict(ticker=x["ticker"], title=x["title"], p=p, side=o["side"], saw=(x["bid"], x["ask"]), made=d["ts"], asof=d["ts"], edge=o["edge"], event=code, group=f"{code}|{what}",
                        last=kick - R["before_s"], closes=kick + 3 * 3600, why=x["why"] + ".", plain=lambda s, a=(series, g[1], g[2], g[3]): describe(a[0], a[1], s, a[2], a[3])))
    return sorted(out, key=lambda s: (-s["edge"], s["ticker"]))


def crypto_signals(d, now):
    """Live windows at a tested minute whose forecast is seconds old."""
    R, out = RULES["crypto"], []
    for coin, x in (d.get("now") or {}).items():
        minute = x["ts"] // 60 * 60
        if coin not in RULE or not x["ticker"].startswith(COINS[coin] + "-") or (minute - (x["close"] - 900)) / 60 not in MINUTES:
            continue
        if x["ts"] - minute < 3 or not 0 <= now - x["ts"] <= R["fresh_s"] or now - minute > R["mark_s"]:
            continue
        p = x["p"][RULE[coin][0]]
        if o := offer(p, x, R):
            at = datetime.fromtimestamp(x["close"]).strftime("%I:%M %p").lstrip("0")
            say = lambda s, c=coin, k=x["strike"], at=at: f"{c} ends {'at or above' if s == 'yes' else 'below'} ${k:,.2f} at {at}"
            out.append(dict(ticker=x["ticker"], title=f"{coin} 15-minute window ending {at}", p=p, side=o["side"], saw=(x["bid"], x["ask"]), made=x["ts"], asof=minute, edge=o["edge"], event=str(int(x["close"])),
                            group=x["ticker"], last=min(x["ts"] + R["fresh_s"], minute + R["mark_s"], x["close"] - 60), closes=x["close"], why=f"{coin} was at ${x['price']:,.2f}.", plain=say))
    return sorted(out, key=lambda s: (-s["edge"], s["ticker"]))


# ---------- the loop ----------
def revalue(a, api, now):
    """Fresh bids for the open bets, then a chart point. A failed request raises, so no made-up point is added."""
    live = [b for b in a.open.values() if a.name == "nfl" or now < b["closes"]]
    q, marks = api.books([b["ticker"] for b in live]) if live else {}, {}
    for b in live:
        x = q.get(b["ticker"])
        if x is None:
            raise RuntimeError(f"no quote for {b['ticker']}")
        if x["bid"] is None and x["ask"] is None:
            continue  # closed or paused: keep the last value
        marks[b["id"]] = round((x["bid"] or 0.0) if b["side"] == "yes" else 1 - (1.0 if x["ask"] is None else x["ask"]), 6)
    a.point(time.time(), marks)


def nfl_bets(a, api, opps):
    room = lambda s: s["group"] not in a.groups and a.events.get(s["event"], 0) < (a.R["event"] - .2 * a.R["bet"]) * a.equity
    if sum(b["cost"] for b in a.open.values()) > (a.R["open"] - .2 * a.R["bet"]) * a.equity:
        return []
    s, per = [], {}
    for x in nfl_signals(opps, time.time()):
        per[x["group"]] = per.get(x["group"], 0) + 1
        if room(x) and per[x["group"]] <= 2:  # a spare in case the first choice has moved
            s.append(x)
    s = s[:100]
    if not s:
        return []
    m = api.markets([x["ticker"] for x in s])
    ok = []
    for x in s:
        k = m.get(x["ticker"]) or {}
        if k.get("status") == "active" and k.get("expected_expiration_time"):
            end = stamp(k["expected_expiration_time"])  # Kalshi expects the end 3 hours after kickoff; trust whichever start is earlier
            ok.append(x | dict(last=min(x["last"], end - 3 * 3600 - a.R["before_s"]), closes=end))
    q = api.books([x["ticker"] for x in ok]) if ok else {}
    return [b for x in ok if isinstance(b := a.buy(x, q.get(x["ticker"])), dict)]


def crypto_bets(a, api, live):
    s = [x for x in crypto_signals(live, time.time()) if x["group"] not in a.groups]
    if not s:
        return []
    q = api.books([x["ticker"] for x in s])
    return [b for x in s if isinstance(b := a.buy(x, q.get(x["ticker"])), dict)]


class Sim:
    def __init__(self, folder, out):
        self.out = Path(out)
        self.acc = {n: Account(n, folder) for n in RULES}
        self.due = {n: 0.0 for n in RULES}
        self.api, self.check, self.wrote, self.errors = Quotes(), 0.0, 0.0, 0

    def attempt(self, label, f, *a):
        try:
            return f(*a)
        except Exception as e:  # keep going after a failed request, but show it
            self.errors += 1
            print(time.strftime("%F %T"), label, type(e).__name__, str(e)[:200], flush=True)

    def settle(self, a, due):
        if due:
            a.settle(self.api.markets([b["ticker"] for b in due]), time.time())

    def step(self, everything=False):
        n, c, now, changed = self.acc["nfl"], self.acc["crypto"], time.time(), False
        done = lambda: self.attempt("crypto settle", self.settle, c, [b for b in c.open.values() if time.time() > b["closes"] + 5])
        if self.attempt("crypto bets", crypto_bets, c, self.api, V.load(V.VIEW)):
            c.point(time.time(), {})  # the chart shows the fee and spread at once
            changed = True
        quiet = everything or now % 60 > 21  # the first seconds of a minute are kept free for crypto bets
        if quiet and now >= self.check:
            self.check, k = now + 20, len(c.closed)
            done()
            changed |= len(c.closed) > k
        if quiet and now >= self.due["crypto"]:
            self.due["crypto"], changed = now // 60 * 60 + 60, True
            self.attempt("crypto value", revalue, c, self.api, now)
        # the NFL pass takes about 10 seconds, so it must end before the next minute starts
        if everything or time.time() >= self.due["nfl"] and 22 < time.time() % 60 <= 45:
            self.due["nfl"], changed = now + n.R["every"] - 20, True
            self.attempt("nfl settle", self.settle, n, list(n.open.values()))
            self.attempt("nfl value", revalue, n, self.api, now)
            if self.attempt("nfl bets", nfl_bets, n, self.api, V.load(V.OPPS)):
                n.point(time.time(), {})
        if changed or now - self.wrote > 15:
            self.publish()

    def publish(self):
        now = self.wrote = time.time()
        tmp = self.out.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(ts=now, errors=self.errors, accounts={k: a.view(now) for k, a in self.acc.items()}), allow_nan=False))
        tmp.replace(self.out)


def main(cmd, folder=None):
    folder, state = (Path(folder), Path(folder)) if folder else (DATA / "sim", STATE)
    mine = state / "sim.pid"
    if cmd == "stop":
        return print("stopping" if pid.stop(mine, "sim") else "not running")
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # two writers could double-bet
        except OSError:
            sys.exit("Already running.")
        if not pid.claim(mine, "sim"):
            sys.exit("Already running.")
        try:
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, lambda *_: stop.set())
            sim = Sim(folder, state / "sim.json")
            for a in sim.acc.values():
                a.begin(time.time())
            if cmd == "once":
                return sim.step(everything=True)
            while not stop.is_set():
                sim.step()
                stop.wait(1)
            sim.publish()
        finally:
            pid.release(mine)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("run", "stop", "once") or a[1:] and (len(a) != 3 or a[1] != "--data"):
        sys.exit(__doc__)
    main(a[0], a[2] if len(a) == 3 else None)
