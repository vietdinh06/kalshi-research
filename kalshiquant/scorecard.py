"""Grades every desk's forecasts against Kalshi's own price once the outcome is known. Public data only, never trades.
python -m kalshiquant.scorecard once

Reads data/live/desk_<name>.jsonl, data/live/crypto_forecasts.jsonl and data/sim/<account>.jsonl. Writes data/state/scorecard.json."""
import json, math, os, re, sys, time
from bisect import bisect_left
from datetime import datetime
from pathlib import Path
import httpx, numpy as np
from .config import API, DATA, STATE
from .crypto_live import RULE, by_source
from .kalshi import PUBLIC, Kalshi

RATE, CALLS, BATCH, RETRY_S = .3, 3, 100, 600  # Kalshi requests a second, requests per pass, tickers per request, wait before asking again
EVENTS, BET_EVENTS, EACH = 30, 100, 10  # fewest separate outcomes for a range; for bets also this many winners and losers
TRUE_RETURN, Z = .05, 1.6449 + .8416  # one-sided 5% test that finds a true 5% return 80% of the time
AFTER = {"5": 60, "15": 180, "60": 300}  # minutes after a bet: how many seconds off a stored quote may be
QUOTE_LAG = 300  # a price this much older than the forecast is not a fair rival
TICKER = re.compile(r"[A-Za-z0-9._-]{1,100}")


def num(x):
    if isinstance(x, bool) or x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def when(x):
    if isinstance(x, str) and num(x) is None:
        try:
            d = datetime.fromisoformat(x.replace("Z", "+00:00"))
            return d.timestamp() if d.tzinfo else None
        except ValueError:
            return None
    return num(x)


def value(x):
    """What YES paid, 0 to 1. None if there is no usable value."""
    x = num(x)
    return x if x is not None and 0 <= x <= 1 else None


def midpoint(bid, ask):
    """None unless both sides are quoted. Kalshi shows an empty side as 0 or 1."""
    bid, ask = num(bid), num(ask)
    return (bid + ask) / 2 if bid is not None and ask is not None and 0 < bid <= ask < 1 else None


# ---------- the statistics ----------
def spread_of(num_, den, n=2000, tail=.025):
    """95% range of sum(num_) / sum(den) when whole events are redrawn."""
    r, num_, den, out = np.random.default_rng(0), np.asarray(num_, float), np.asarray(den, float), []
    for left in range(0, n, 100):
        i = r.integers(0, len(num_), (min(100, n - left), len(num_)))
        a, b = num_[i].sum(1), den[i].sum(1)
        out.append(a[b > 0] / b[b > 0])
    out = np.concatenate(out)
    return tuple(float(x) for x in np.quantile(out, [tail, 1 - tail])) if len(out) > n / 2 else (None, None)


def by_event(events, *cols):
    _, i = np.unique(np.asarray(events, dtype=str), return_inverse=True)
    return [np.bincount(i, np.asarray(c, float)) for c in cols]


def accuracy(rows):
    """rows of (event, our chance, Kalshi's midpoint, what YES paid)."""
    out = dict(forecasts=len(rows), events=len({r[0] for r in rows}), our_error=None, kalshi_error=None, advantage=None, advantage_lo=None, advantage_hi=None)
    if not rows:
        return out
    e, p, m, y = zip(*rows)
    p, m, y = (np.asarray(x, float) for x in (p, m, y))
    ours, theirs = (p - y) ** 2, (m - y) ** 2
    out |= dict(our_error=float(ours.mean()), kalshi_error=float(theirs.mean()))
    if theirs.sum() > 0:
        gain = theirs - ours
        out["advantage"] = float(gain.sum() / theirs.sum())
        if out["events"] >= EVENTS:
            out["advantage_lo"], out["advantage_hi"] = spread_of(*by_event(e, gain, theirs))
    return out


def bets_needed(prices=(), stakes=()):
    """Independent bets needed to detect a true 5% return. prices include the fee. Cheap contracts and uneven stakes need more."""
    c, w = np.asarray(prices, float), np.asarray(stakes, float)
    if len(c) < EVENTS or w.sum() <= 0:
        c, w = np.array([.5]), np.array([1.0])  # assume 50-cent bets until there are enough of our own
    c = np.clip(c, .01, .9)
    var = len(c) * (w ** 2 * (1 - c) / c).sum() / w.sum() ** 2
    return int(math.ceil(Z ** 2 * var / TRUE_RETURN ** 2 / 100) * 100)


def returns(bets):
    """bets are dicts with event, cost, net and qty, already settled."""
    out = dict(bets=len(bets), bet_events=len({b["event"] for b in bets}), roi=None, roi_lo=None, roi_hi=None,
               bets_needed=bets_needed([b["cost"] / b["qty"] for b in bets], [b["cost"] for b in bets]))
    if bets:
        net, cost = by_event([b["event"] for b in bets], [b["net"] for b in bets], [b["cost"] for b in bets])
        out["roi"] = float(net.sum() / cost.sum())
        # a short winning streak would otherwise get a range that wrongly excludes a loss
        if len(net) >= BET_EVENTS and min((net > 0).sum(), (net < 0).sum()) >= EACH:
            out["roi_lo"], out["roi_hi"] = spread_of(net, cost)
    return out


def moves(bets, quotes):
    """Average change of the midpoint in our favour, in dollars before costs, some minutes after each bet."""
    avg, count = {}, {}
    for k, slack in AFTER.items():
        got = []
        for b in bets:
            q, t = quotes.get(b["ticker"], []), b["ts"] + 60 * int(k)
            i = bisect_left(q, (t,))
            near = min(q[max(0, i - 1):i + 1], key=lambda x: abs(x[0] - t), default=None)
            if b["mid"] is not None and near and abs(near[0] - t) <= slack:
                got.append((near[1] if b["side"] == "yes" else 1 - near[1]) - b["mid"])
        avg[k], count[k] = float(np.mean(got)) if got else None, len(got)
    return dict(move_after=avg, move_counts=count)


def pct(x):
    return f"{100 * x:+.1f}%"


def sentence(d):
    n, need = d["bet_events"], d["bets_needed"]
    if not d["forecasts"] and not d["bets"]:
        return f"Nothing has settled yet, so there is nothing to judge; about {need:,} independent bets are needed."
    if n < need or d["roi_lo"] is None:
        return f"Too early to tell: {n:,} of about {need:,} independent bets."
    s = f"{n:,} independent bets returned {pct(d['roi'])} after fees ({pct(d['roi_lo'])} to {pct(d['roi_hi'])})"
    if d["roi_lo"] > 0:
        return s + ", which is promising but is not a passed test."
    return s + (", a loss that is unlikely to be bad luck alone." if d["roi_hi"] < 0 else ", so no profit has been shown.")


# ---------- the logs ----------
class Log:
    """Reads only what was added since last time. A line still being written waits for the next pass."""
    def __init__(self, path):
        self.path, self.at, self.id, self.rows, self.bad = Path(path), 0, None, [], 0

    def read(self, keep):
        with self.path.open("rb") as f:
            s = os.fstat(f.fileno())
            if s.st_ino != self.id or s.st_size < self.at:
                self.at, self.id, self.rows, self.bad = 0, s.st_ino, [], 0
            f.seek(self.at)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.at += len(line)
                try:
                    x = json.loads(line)
                    x = keep(x) if isinstance(x, dict) else None
                except (ValueError, KeyError, TypeError, AttributeError):
                    self.bad += bool(line.strip())
                    continue
                if x:
                    self.rows.append(x)
        return self.rows


def desk_row(x):
    return dict(src=x.get("src"), ticker=str(x["ticker"]), event=str(x.get("event") or x["ticker"]), p=value(x.get("chance")), mid=midpoint(x.get("bid"), x.get("ask")),
                quoted=when(x.get("quote_ts")), made=when(x.get("forecast_ts")), closes=when(x.get("closes")))


def crypto_row(x):
    if "settle" in x:
        return dict(settle=str(x["settle"]), y=value(x["y"]))
    # BTC and ETH move together, so one 15-minute window is one event
    return dict(src=x.get("src"), ticker=str(x["ticker"]), event=str(x["close"]), p=value((x.get("p") or {}).get(RULE[x["coin"]][0])), mid=midpoint(x.get("bid"), x.get("ask")),
                quoted=when(x.get("ts")), made=when(x.get("minute")), closes=when(x["close"]))


def sim_row(x):
    if x["type"] == "bet":
        b = {k: x[k] for k in ("id", "ticker", "side")} | {k: num(x[k]) for k in ("ts", "qty", "cost")}
        if b["side"] not in ("yes", "no") or None in b.values() or b["qty"] <= 0 or b["cost"] <= 0:
            raise ValueError("unusable bet")
        return b | dict(bet=True, event=str(x.get("event") or x["ticker"]), mid=value(x.get("market_chance")), closes=when(x.get("closes")))
    if x["type"] == "settle":
        return dict(settle=x["id"], y=value(x["yes_value"]))
    return None


class Client(Kalshi):
    """One try per request, so a slow answer cannot hold up the desks."""
    def __init__(self):
        super().__init__(RATE)
        self.lim.lo, self.lim.hi, self.http = RATE / 4, RATE, httpx.Client(timeout=6)

    def get(self, path, **params):
        if not PUBLIC.fullmatch(path) or ".." in path:
            raise ValueError(f"Not a public market-data path: {path!r}")
        self.lim.wait()
        r = self.http.get(API + path, params=params)
        if r.status_code == 429 or r.status_code >= 500:
            self.lim.limited()
        r.raise_for_status()
        self.lim.ok()
        return r.json()


def save(path, o):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(o, allow_nan=False))
    tmp.replace(path)


class Card:
    def __init__(self, data=DATA, state=STATE, api=None):
        self.live, self.sim, self.state = Path(data) / "live", Path(data) / "sim", Path(state)
        self.cache, self.logs, self.asked, self.api, self.error = self.state / "scorecard_settled.json", {}, {}, api, None
        try:
            old = json.loads(self.cache.read_text())
        except (OSError, ValueError):
            old = {}
        self.final = {k: value(v) for k, v in old.items()} if isinstance(old, dict) else {}  # ticker: what YES paid, None if void

    def rows(self, path, keep):
        if not path.exists():
            return []
        return self.logs.setdefault(path, Log(path)).read(keep)

    def load(self):
        """{desk: (forecast rows, bets)} and the bets' own settlements."""
        out = {}
        for f in sorted(self.live.glob("desk_*.jsonl")):
            out[f.stem.removeprefix("desk_")] = (self.rows(f, desk_row), [])
        c = self.rows(self.live / "crypto_forecasts.jsonl", crypto_row)
        if c or "crypto" in out:
            # Rows without src="book" were made from cached quotes, 8 to 15 seconds old, so they are graded apart.
            known = {x["ticker"] for x in c if "p" in x}  # the crypto desk may log the same forecasts again
            again = [x for x in out.get("crypto", ([],))[0] if x["ticker"] not in known]
            book, old = by_source([x for x in c if "p" in x] + again)
            out["crypto"], out["crypto_cached"] = (book, []), (old, [])
            self.final |= {x["settle"]: x["y"] for x in c if "settle" in x and x["y"] is not None}
        for f in sorted(self.sim.glob("*.jsonl")):
            rows, bets = self.rows(f, sim_row), {}
            for x in rows:
                if "bet" in x:
                    bets.setdefault(x["id"], x)
                elif x["settle"] in bets:
                    self.final.setdefault(bets[x["settle"]]["ticker"], x["y"])
            out[f.stem] = (out.get(f.stem, ([],))[0], list(bets.values()))
        return out

    def settle(self, desks, now):
        """Ask Kalshi about closed markets not known to be final, longest-unasked first."""
        due = {x["ticker"]: x["closes"] for f, b in desks.values() for x in [*f, *b]
               if x["ticker"] not in self.final and (x["closes"] is None or now > x["closes"] + 60) and now - self.asked.get(x["ticker"], 0) > RETRY_S
               and TICKER.fullmatch(x["ticker"])}
        due = sorted(due, key=lambda t: (self.asked.get(t, 0), due[t] or 0))[:CALLS * BATCH]
        for i in range(0, len(due), BATCH):
            part = due[i:i + BATCH]
            self.asked |= dict.fromkeys(part, now)
            self.api = self.api or Client()
            for m in self.api.get("/markets", tickers=",".join(part), limit=1000)["markets"]:
                if m.get("ticker") not in part or m.get("status") != "finalized":
                    continue
                y = value(m.get("settlement_value_dollars"))
                y = y if y is not None else {"yes": 1.0, "no": 0.0}.get(m.get("result"))
                if y is not None or m.get("result") == "void":
                    self.final[m["ticker"]] = y

    def grade(self, forecasts, bets):
        rows, seen, left, waiting, quotes = [], set(), dict(no_price=0, no_forecast=0, bad_timing=0, void=0), 0, {}
        for x in forecasts:
            if x["mid"] is not None and x["quoted"] is not None:
                quotes.setdefault(x["ticker"], []).append((x["quoted"], x["mid"]))
            if (x["ticker"], x["made"]) in seen:
                continue
            seen.add((x["ticker"], x["made"]))
            if x["ticker"] not in self.final:
                waiting += 1
            elif x["mid"] is None:
                left["no_price"] += 1
            elif x["p"] is None:
                left["no_forecast"] += 1
            elif x["quoted"] is None or x["made"] is None or x["made"] - x["quoted"] > QUOTE_LAG or x["closes"] is not None and max(x["quoted"], x["made"]) >= x["closes"]:
                left["bad_timing"] += 1
            elif self.final[x["ticker"]] is None:
                left["void"] += 1
            else:
                rows.append((x["event"], x["p"], x["mid"], self.final[x["ticker"]]))
        for q in quotes.values():
            q.sort()
        done = []
        for b in bets:
            y = self.final.get(b["ticker"])
            if y is not None:
                done.append(b | dict(net=b["qty"] * (y if b["side"] == "yes" else 1 - y) - b["cost"]))
        d = accuracy(rows) | returns(done) | moves(bets, quotes)
        d |= dict(waiting=waiting, open_bets=sum(b["ticker"] not in self.final for b in bets), left_out=left)
        return d | dict(text=sentence(d))

    def once(self):
        now, before, self.error = time.time(), dict(self.final), None
        desks = self.load()
        try:
            self.settle(desks, now)
        except (httpx.HTTPError, ValueError, KeyError) as e:  # grade what is known, and say so
            self.error = f"{type(e).__name__}: {str(e)[:150]}"
        if self.final != before:
            save(self.cache, self.final)
        out = dict(ts=now, error=self.error, unreadable_lines=sum(x.bad for x in self.logs.values()), desks={k: self.grade(*v) for k, v in sorted(desks.items())})
        save(self.state / "scorecard.json", out)
        return out


_card = None


def once():
    global _card
    _card = _card or Card()
    return _card.once()


if __name__ == "__main__":
    if sys.argv[1:] != ["once"]:
        sys.exit(__doc__)
    o = once()
    print("Error:", o["error"]) if o["error"] else None
    for k, d in o["desks"].items():
        print(f"{k}: {d['forecasts']} settled forecasts on {d['events']} events, {d['waiting']} waiting, left out {d['left_out']}. {d['text']}")
