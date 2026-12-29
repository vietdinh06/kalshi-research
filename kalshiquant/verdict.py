"""Says whether a trade is good, unproven or bad. Research only: it reads public prices and never trades.
python -m kalshiquant.verdict check TICKER yes|no [PRICE] | once | run | stop

Pass or fail comes from the files in reports/. When evidence is missing the answer is never good."""
import json, math, os, re, signal, subprocess, sys, threading, time
from datetime import datetime
import httpx
from . import pid
from .config import API, DATA, ROOT, STATE
from .crypto import COINS, STAKE
from .crypto_live import RULE
from .fees import fee
from .kalshi import PUBLIC, Kalshi
from .risk import Limits, size

REPORTS, OPPS, PAPER = ROOT / "reports", STATE / "opportunities.json", STATE / "paper.json"
VIEW, FORECASTS = STATE / "crypto_live.json", DATA / "live" / "crypto_forecasts.jsonl"
OUT, LOG, PID = STATE / "verdicts.json", DATA / "live" / "verdicts.jsonl", STATE / "verdict.pid"
TICKER = re.compile(r"[A-Z0-9]{2,40}(-[A-Z0-9.]{1,60}){1,6}")
LEAGUE = re.compile(r"KX(NFL|NBA|NHL|NCAAMB|NCAAWB|NCAAF|EPL|UCL)")
FRESH, FIRE_S = Limits().quote_age_s, 60   # oldest usable quote; how long a crypto signal counts as current
FORECAST_S, KICK_S, DRIFT = 45 * 60, 3 * 3600, .03  # an NFL forecast is void if older, further from kickoff or if the price has moved more
NFL_S, SCAN_S, SCAN_MAX, TICK = 90, 1800, 900, 10
PER_HOUR = 3
stop = threading.Event()
_cache = {}
c = lambda x: f"{100 * x:.1f}".removesuffix(".0") + "¢"
clean = lambda s: " ".join("".join(x if x.isprintable() else " " for x in str(s or "")).split())[:200]


def cached(path, parse, empty):
    """A parsed file, read again only when it changes. Missing or broken files count as no evidence."""
    try:
        s = path.stat()
        key = (s.st_mtime_ns, s.st_size)
        if _cache.get(path, (None,))[0] != key:
            _cache[path] = (key, parse(path.read_text()))
        return _cache[path][1]
    except (OSError, ValueError):
        return empty


load = lambda path: cached(path, json.loads, {})


def lines(path):
    def parse(text):
        out = []
        for x in text.splitlines():
            try:
                out.append(json.loads(x))
            except ValueError:
                pass  # a half-written last line
        return out
    return cached(path, parse, [])


class Quick(Kalshi):
    """The same public client, but it gives up after three tries so a web request cannot hang."""
    def __init__(self):
        super().__init__(2)
        self.lim.hi = 2.0
        self.http = httpx.Client(timeout=8)

    def get(self, path, **params):
        if not PUBLIC.fullmatch(path) or ".." in path:  # the parent's guard, which this override would otherwise skip
            raise ValueError(f"Not a public market-data path: {path!r}")
        err = None
        for k in range(3):
            self.lim.wait()
            try:
                r = self.http.get(API + path, params=params)
            except httpx.TransportError as e:
                err = type(e).__name__
                continue
            if r.status_code == 404:
                return None
            if r.status_code == 429 or r.status_code >= 500:
                err = f"HTTP {r.status_code}"
                self.lim.limited()
                time.sleep(k + 1)
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"Kalshi did not answer ({err})")


_api, _lock = None, threading.Lock()


def client():
    global _api
    with _lock:
        _api = _api or Quick()
    return _api


# ---------- evidence ----------
def evidence(series):
    """(passed, threshold, sentence) for a market type, straight from the reports."""
    pct = lambda x: f"{100 * x:+.1f}%"
    coin = next((k for k, s in COINS.items() if s == series), None)
    nfl, cry, spo = (load(REPORTS / f"{n}.json") for n in ("results", "crypto", "sports"))
    try:
        r = (nfl.get("chosen") or {}).get(series) if series.startswith("KXNFL") else (cry.get("chosen") or {}).get(coin) if coin else None
        if r:
            done, n = (cry if coin else nfl).get("final") is True, r.get("test_n", r.get("test_trades"))
            ok = done and r["passed"] is True and r["test_lo"] > 0
            return ok, float(r["thr"]), f"{'Passed' if ok else 'Did not pass'}: {n} held-out test bets returned {pct(r['test_roi'])} after fees ({pct(r['test_lo'])} to {pct(r['test_hi'])})."
        r = next((x for x in spo.get("rows", []) if x["series"] == series), None)
        if r and r["skipped"]:
            return False, None, "Not tested: too little price history for this market type."
        if r and not r["trades"]:
            return False, None, f"Did not pass: the test found no bet worth its fees in {r['n']} held-out contracts."
        if r:
            ok = r["passed"] is True and (r["strict"] or 0) > 0
            return ok, .01, f"{'Passed' if ok else 'Did not pass'}: {r['trades']} held-out test bets returned {pct(r['roi'])} after fees ({pct(r['lo'])} to {pct(r['hi'])})."
    except (KeyError, TypeError, ValueError, AttributeError):
        return False, None, "Test results for this market type could not be read, so it counts as not passed."
    return False, None, "This market type has never been tested."


# ---------- our forecasts ----------
def fires():
    """The frozen crypto rule's one bet per window: the first logged decision minute that qualifies. Same as crypto_live.scoreboard."""
    out = {}
    for x in sorted((x for x in lines(FORECASTS) if "settle" not in x), key=lambda x: x["ts"]):
        kind, thr = RULE[x["coin"]]
        p, o = x["p"][kind], []
        for side, price, pr, n in (("yes", x["ask"], p, x["ask_n"]), ("no", 1 - x["bid"], 1 - p, x["bid_n"])):
            e = pr - price - .07 * price * (1 - price)
            if e > thr and .03 <= price <= .97:
                o.append((e, price, side, n))
        if o and x["ticker"] not in out:
            _, price, side, n = max(o)
            out[x["ticker"]] = dict(row=x, side=side, price=price, p=p, bet=min(int(STAKE / price), int(n)) >= 1)
    return out


def model(ticker, series, now):
    """Our own yes probability if one is usable now, and what limits it: dict(p, live, why). p is None when the midpoint is all we have."""
    if series in COINS.values():
        f = fires().get(ticker)
        if not f:
            return dict(p=None, note="the test rule sees no bet here so far")
        t = time.strftime("%-I:%M %p", time.localtime(f["row"]["ts"]))
        if f["bet"] and 0 <= now - f["row"]["ts"] <= FIRE_S:
            return dict(p=f["p"], side=f["side"], mid=None, spread=.05, why=None)
        return dict(p=None, note=f"the test rule already made its one bet here, {f['side'].upper()} at {c(f['price'])} at {t}")
    o = load(OPPS)
    r = next((x for x in o.get("rows", []) if x["ticker"] == ticker), None)
    if not r:
        return dict(p=None)
    why = None
    if not 0 <= now - o["ts"] <= FORECAST_S:
        why = "our forecast is out of date"
    elif not 0 < r["kick_ts"] - now <= KICK_S:
        why = "the rule was only tested shortly before kickoff"
    return dict(p=r["fair"], side=None, mid=(r["bid"] + r["ask"]) / 2, spread=.10, why=why)


def stake(ticker, prob, price, age, displayed, now):
    """Dollars allowed by risk.size, given the paper account. No readable, recent account means no stake."""
    a = load(PAPER)
    try:
        if a["halt"] or now - PAPER.stat().st_mtime > 7200:
            return 0.0, a["halt"] or "the paper account has not been updated lately"
        game = sum(p["qty"] * p["price"] + p["fee"] for p in a["positions"] if p["status"] == "Open" and p["ticker"].split("-")[1] == ticker.split("-")[1])
        usd, why = size(prob, price, age, displayed, a["risk_today"], game, a["open_risk"], a["equity"], a["peak"])
    except (KeyError, TypeError, OSError):
        return 0.0, "the paper account could not be read"
    return (usd, why) if int(usd / (price + .07 * price * (1 - price) + .01)) >= 1 else (0.0, why)


# ---------- the verdict ----------
def judge(ticker, title, group, side, q, price=None, now=None, m=None, live=False, mult=1.0, maker=True):
    """q holds the YES quote: bid, ask, bid_n, ask_n, ts, closes, open. `live` means q was just fetched for this contract; only then can it be good."""
    now, series = now or time.time(), ticker.split("-")[0]
    m = m if m is not None else model(ticker, series, now)
    passed, thr, ev_text = evidence(series)
    row = dict(ticker=ticker, title=clean(title), group=group, side=side, price=price, fair=None, fee=None, ev=None, ev_pct=None,
               verdict="unknown", reason="", evidence=ev_text, max_stake=0.0, ts=q.get("ts"), closes=q.get("closes"))

    def end(v, why):
        return row | dict(verdict=v, reason=why)

    if not q.get("open", True) or (q.get("closes") and now >= q["closes"]):
        return end("unknown", "This market is closed.")
    bid, ask = q.get("bid"), q.get("ask")
    if not (bid and ask and 0 < bid < ask < 1):
        return end("unknown", "There is no price on both sides, so there is nothing to compare with.")
    offer, mid = (ask, (bid + ask) / 2) if side == "yes" else (1 - bid, 1 - (bid + ask) / 2)
    offer, mid = round(offer, 6), round(mid, 6)
    price = row["price"] = offer if price is None else price
    if not q.get("ts") or not -5 <= now - q["ts"] <= FRESH:
        return end("unknown", "The price is too old to judge.")
    rests = price < offer - 1e-9  # below the offer an order waits, and may pay the smaller maker fee
    crypto = series in COINS.values()
    f = .07 * mult * price * (1 - price) if crypto and not rests else fee(price, 100, mult, maker=rests, maker_fees=maker) / 100

    def value(p):
        e = round(p - price - f, 6)
        row.update(fair=round(p, 6), fee=round(f, 6), ev=e, ev_pct=round(e / (price + f), 6))
        return e

    p = m.get("p")
    usable = p is not None and 0 < p < 1 and not rests and m.get("side") in (None, side)
    # A type that failed has no better estimate than the midpoint, except to show what the frozen crypto rule is doing.
    if usable and (passed or crypto):
        e, bar = value(p if side == "yes" else 1 - p), thr if passed else RULE[next(k for k, s in COINS.items() if s == series)][1]
        inside = .03 <= price <= .97 and ask - bid <= m["spread"] + 1e-9
        if e > bar and inside and not passed:
            return end("unproven", f"The test rule would bet here for {c(e)} a contract after fees, but it has not passed its test, so treat this as a guess.")
        if passed and e <= 0:
            return end("bad", f"We think it is worth {c(row['fair'])}, so paying {c(price)} plus a {c(f)} fee loses {c(-e)} a contract.")
        if passed:
            moved = m.get("mid") is not None and abs((bid + ask) / 2 - m["mid"]) > DRIFT
            if m.get("why") or moved:
                return end("unknown", f"No call: {m.get('why') or 'the price has moved since our forecast'}.")
            if e <= bar or not inside:
                return end("unproven", f"It looks {c(e)} a contract better than its price, but that is outside what our test covered (more than {c(bar)}, priced 3¢ to 97¢, narrow spread).")
            if not live:
                return end("unknown", "No call yet: the price still needs a live check.")
            usd, why = stake(ticker, row["fair"], price, max(0, now - q["ts"]), q["ask_n"] if side == "yes" else q["bid_n"], now)
            if usd <= 0:
                return end("unproven", f"The price looks good, but the risk limits block it: {why}.")
            row["max_stake"] = usd
            return end("good", f"Expected to make {c(e)} a contract after fees, and this market type passed its test.")
    e = value(mid)
    note = f"; {m['note']}" if m.get("note") else ""
    if rests:  # it may never fill, and a fill would itself be news, so no gain is shown
        row.update(ev=None, ev_pct=None)
        if e > 0:
            return end("unproven", f"The live offer is {c(offer)}, so an order at {c(price)} waits and would only fill if the market moved that far against you, which means no gain can be estimated{note}.")
        return end("bad", f"The live offer is {c(offer)}, and even if an order at {c(price)} filled, the {c(mid)} midpoint would not cover its price and fee{note}.")
    return end("bad", f"Our best estimate is the {c(mid)} Kalshi midpoint, so paying {c(price)} plus a {c(f)} fee loses about {c(-e)} a contract{note}.")


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def quote(m, now=None):
    n = lambda k: float(m.get(k) or 0)
    ends = [t for t in (when(m.get("close_time")), when(m.get("expected_expiration_time"))) if t]
    if m.get("close_time") and ends and min(ends) < (now or time.time()):
        ends = [when(m["close_time"])]  # a late game is still open after its expected end
    return dict(bid=n("yes_bid_dollars"), ask=n("yes_ask_dollars"), bid_n=n("yes_bid_size_fp"), ask_n=n("yes_ask_size_fp"),
                ts=now or time.time(), closes=min(ends) if ends else None, open=m.get("status") in ("active", "open"))


def group_of(series, category=None):
    g = LEAGUE.match(series)
    return "Crypto" if series in COINS.values() else g[1] if g else clean(category) or "Other"


def parse(ticker, side, price):
    # httpx resolves "..", so a loose ticker could reach a different address than /markets/.
    if not isinstance(ticker, str) or len(ticker) > 120 or ".." in ticker or not TICKER.fullmatch(ticker.strip().upper()):
        raise ValueError("That does not look like a Kalshi ticker. Example: KXNFLGAME-26DEC31BALCIN-BAL")
    if not isinstance(side, str) or side.strip().lower() not in ("yes", "no"):
        raise ValueError("Side must be yes or no.")
    if price is not None and price != "":
        try:
            price = float("nan") if isinstance(price, bool) else float(price)
        except (TypeError, ValueError):
            raise ValueError("Price must be a number in dollars, such as 0.45.") from None
        if not .001 <= price <= .999:  # also rejects nan
            raise ValueError("Price must be in dollars between 0 and 1, such as 0.45 for 45 cents.")
        price = round(price, 4)
    return ticker.strip().upper(), side.strip().lower(), None if price == "" else price


_series = {}


def check(ticker, side, price=None):
    """One verdict on a live quote. ValueError on bad input or an unknown ticker; RuntimeError if Kalshi is down."""
    ticker, side, price = parse(ticker, side, price)
    api, series = client(), ticker.split("-")[0]
    try:
        if series not in _series:
            _series[series] = (api.get(f"/series/{series}") or {}).get("series") or {}
        m = (api.get(f"/markets/{ticker}") or {}).get("market")
    except httpx.HTTPStatusError as e:
        raise ValueError(f"Kalshi rejected that ticker (HTTP {e.response.status_code}).") from None
    if not m or m.get("ticker") != ticker:
        raise ValueError(f"Kalshi has no market called {ticker}.")
    s = _series[series]
    title = next((x["title"] for x in load(OPPS).get("rows", []) if x["ticker"] == ticker), None)
    title = title or " · ".join(x for x in (clean(m.get("title")), clean(m.get("yes_sub_title"))) if x)
    row = judge(ticker, title, group_of(series, s.get("category")), side, quote(m), price, live=True,
                mult=float(s.get("fee_multiplier") or 1), maker=s.get("fee_type") != "quadratic")
    if s.get("fee_type") not in (None, "quadratic", "quadratic_with_maker_fees"):
        row |= dict(fee=None, ev=None, ev_pct=None, max_stake=0.0, verdict="unknown", reason="This market uses a fee formula we do not handle.")
    return row


# ---------- alerts ----------
def notify(row):
    """The script is fixed text. Market titles only ever travel as arguments, after a first argument that cannot be an option."""
    script = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")
    body = f"{row['side'].upper()} at {c(row['price'])}, risk at most ${row['max_stake']:.0f}: {row['title']}"
    try:
        subprocess.run(["/usr/bin/osascript", *(x for s in script for x in ("-e", s)), "Kalshi: good trade", body], timeout=5, check=False, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(time.strftime("%F %T"), "alert", type(e).__name__, flush=True)


# ---------- the loop ----------
class Board:
    def __init__(self, alerts=True):
        self.alerts, self.quotes, self.nfl_ts, self.live, self.tried = alerts, {}, 0.0, {}, {}
        self.scan, self.scan_ts, self.calls, self.sent = None, 0.0, {}, {}
        for x in lines(LOG):
            if "call" in x:
                self.calls[self.key(x["call"])] = x["call"] | dict(outcome=None, net=None)
            elif "settle" in x:
                self.settle(x["settle"], x["y"], False)
            elif "alert" in x:
                self.sent[tuple(x["alert"])] = x["ts"]

    @staticmethod
    def key(r):  # crypto: once per window; others: once per contract, side and verdict
        return (r["ticker"],) if r["group"] == "Crypto" else (r["ticker"], r["side"], r["verdict"])

    def write(self, o):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a") as f:
            f.write(json.dumps(o, allow_nan=False) + "\n")

    def record(self, r):
        if r["verdict"] in ("good", "unproven") and self.key(r) not in self.calls:
            self.write(dict(call=r))
            self.calls[self.key(r)] = r | dict(outcome=None, net=None)

    def settle(self, ticker, y, save=True):
        if save:
            self.write(dict(settle=ticker, y=y))
        for r in self.calls.values():
            if r["ticker"] == ticker:
                r["outcome"] = y if r["side"] == "yes" else 1 - y
                r["net"] = round(r["outcome"] - r["price"] - r["fee"], 6)

    def fresh(self, ticker, now, age=30):
        """A quote fetched for this one contract, at most `age` seconds old, or None."""
        q = self.live.get(ticker)
        if not q or now - q["ts"] > age:
            m = (client().get(f"/markets/{ticker}") or {}).get("market")
            if not m:
                return None
            q = self.live[ticker] = quote(m)
        return q

    def best(self, ticker, title, group, q, **k):
        """The better of the two sides."""
        rows = [judge(ticker, title, group, s, q, **k) for s in ("yes", "no")]
        # An unknown side with a positive value is waiting for a live check, so it must not lose to a bad one.
        rank = lambda r: (("unknown", "bad", "unproven", "good").index(r["verdict"]) if r["verdict"] != "unknown" or (r["ev"] or 0) <= 0 else 2.5, -9 if r["ev"] is None else r["ev"])
        return max(rows, key=rank)

    def crypto(self, now):
        out, view = [], load(VIEW).get("now") or {}
        name = lambda coin, x: f"{coin} 15 min: ends at or above ${x['strike']:,.2f}, closes {time.strftime('%-I:%M %p', time.localtime(x['close']))}"
        for t, f in fires().items():
            x, side = f["row"], f["side"]
            if not f["bet"] or (t,) in self.calls:
                continue
            q = dict(x, closes=x["close"])
            r = judge(t, name(x["coin"], x), "Crypto", side, q, now=x["ts"], m=dict(p=f["p"], side=side, mid=None, spread=.05, why=None))
            if evidence(COINS[x["coin"]])[0]:  # passed: it needs a live price, and it stays off the record if it was missed
                lq = self.fresh(t, now, 10) if now - x["ts"] <= FIRE_S else None
                r = judge(t, r["title"], "Crypto", side, lq, now=time.time(), live=True) if lq else r | dict(verdict="unknown")
            self.record(r)
        for coin in COINS:
            x = view.get(coin)
            if not x:
                continue
            q, t = dict(x, closes=x["close"], ts=x["ts"] if now - x["ts"] <= 45 else 0), x["ticker"]
            f = fires().get(t)
            passed = evidence(COINS[coin])[0]
            if f and f["bet"] and now - f["row"]["ts"] <= FIRE_S:  # the bet is current: show it at the price the rule saw
                r = self.calls.get((t,)) if passed else judge(t, name(coin, x), "Crypto", f["side"], dict(f["row"], closes=x["close"]), now=now)
                if r:
                    out.append({k: v for k, v in r.items() if k not in ("outcome", "net")})
                    continue
            r = self.best(t, name(coin, x), "Crypto", q, now=now)
            out.append(r | dict(ts=x["ts"]))
        return out

    def nfl(self, now):
        opps = load(OPPS).get("rows", [])
        if opps and now - self.nfl_ts > NFL_S:
            self.nfl_ts, got = now, {}
            for s in sorted({x["ticker"].split("-")[0] for x in opps}):
                try:
                    for m in client().pages("/markets", "markets", limit=1000, series_ticker=s, status="open"):
                        got[m["ticker"]] = quote(m)
                except (RuntimeError, httpx.HTTPError, TypeError) as e:
                    print(time.strftime("%F %T"), s, type(e).__name__, str(e)[:200], flush=True)
            self.quotes |= got  # a missing series keeps its old quotes, which soon count as stale
            now = time.time()
        out, asked, taken = [], 0, set()
        at = load(OPPS).get("ts", 0)
        for x in opps:
            t = x["ticker"]
            s = t.split("-")[0]
            q = self.quotes.get(t) or dict(bid=x["bid"], ask=x["ask"], bid_n=0, ask_n=0, ts=at, closes=None)
            why = "our forecast is out of date" if not 0 <= now - at <= FORECAST_S else \
                "the rule was only tested shortly before kickoff" if not 0 < x["kick_ts"] - now <= KICK_S else None
            m = dict(p=x["fair"], side=None, mid=(x["bid"] + x["ask"]) / 2, spread=.10, why=why)
            out.append((self.best(t, x["title"], "NFL", q, now=now, m=m), x, m))
        # Would-be good rows get their own live quote, best first. The tested rule takes one per game, or per player and stat.
        out.sort(key=lambda o: -(o[0]["ev"] if o[0]["ev"] is not None else -9))
        rows = []
        for r, x, m in out:
            passed, thr, _ = evidence(r["ticker"].split("-")[0])
            if passed and r["verdict"] == "unknown" and not m["why"] and r["ev"] and r["ev"] > thr and asked < 5:
                asked += 1
                q = self.fresh(r["ticker"], now)
                if q:
                    r = judge(r["ticker"], x["title"], "NFL", r["side"], q, m=m, live=True)
                grp = (r["ticker"].split("-")[0], r["ticker"].split("-")[1], x["title"].split(":")[0] if ":" in x["title"] else "")
                if r["verdict"] == "good" and grp in taken:
                    r |= dict(verdict="unproven", max_stake=0.0, reason="A better bet on the same game is already listed, and the tested rule takes only one.")
                if r["verdict"] == "good":
                    taken.add(grp)
            rows.append(r)
        return rows

    def results(self, now):
        known = {x["settle"]: x["y"] for x in lines(FORECASTS) if "settle" in x}
        asked = 0
        for r in [r for r in self.calls.values() if r["outcome"] is None]:
            t = r["ticker"]
            if r["outcome"] is not None:
                continue  # settled a moment ago through its other side
            if t in known:
                self.settle(t, known[t])
            elif now > (r["closes"] or 0) + 120 and now - self.tried.get(t, 0) > 300 and asked < 3:
                self.tried[t], asked = now, asked + 1
                m = (client().get(f"/markets/{t}") or {}).get("market") or {}
                if m.get("status") == "finalized" and m.get("settlement_value_dollars") not in (None, ""):
                    self.settle(t, float(m["settlement_value_dollars"]))

    def alert(self, rows, now):
        for r in rows:
            k = (r["ticker"], r["side"])
            if r["verdict"] != "good" or k in self.sent or sum(now - t < 3600 for t in self.sent.values()) >= PER_HOUR:
                continue
            self.sent[k] = now
            self.write(dict(alert=k, ts=now))  # saved first, so a crash cannot repeat it
            notify(r)

    def tick(self):
        now, rows = time.time(), []
        for f in (self.crypto, self.nfl):
            try:
                rows += f(time.time())
            except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
                print(time.strftime("%F %T"), f.__name__, type(e).__name__, str(e)[:200], flush=True)
        for r in rows:
            self.record(r)
        try:
            self.results(now)
        except (RuntimeError, httpx.HTTPError) as e:
            print(time.strftime("%F %T"), "results", type(e).__name__, str(e)[:200], flush=True)
        if self.alerts:
            self.alert(rows, now)
        n = {v: sum(r["verdict"] == v for r in rows) for v in ("good", "unproven", "bad", "unknown")}
        order = lambda r: (("good", "unproven").index(r["verdict"]) if r["verdict"] in ("good", "unproven") else 2 if r["group"] == "Crypto" else 3 if r["verdict"] == "bad" else 4,
                           -(r["ev"] if r["ev"] is not None else -9))
        call = lambda r: f"{r['side'].upper()} on {r['title']}"
        top = sorted(rows, key=order)[:200]
        if n["good"]:
            head = f"{n['good']} good trade{'s' * (n['good'] > 1)} right now. Best: {call(top[0])}."
        elif n["unproven"]:
            head = f"No good trades right now. {n['unproven']} unproven: a test rule would bet, but it has not passed."
        elif not n["bad"]:
            head = "No fresh prices right now, so there is nothing to judge."
        else:
            passed = any(evidence(s)[0] for s in {r["ticker"].split("-")[0] for r in rows})
            head = "No good trades right now." + ("" if passed else " No market type has passed its test yet, so nothing can be called good.")
        recent = sorted(self.calls.values(), key=lambda r: r["ts"], reverse=True)[:50]
        tmp = OUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(ts=time.time(), headline=head, counts=n, rows=top, recent=recent), allow_nan=False))
        tmp.replace(OUT)
        return head, n

    def scans(self):
        """Keep one NFL scan going about every 30 minutes."""
        now = time.time()
        if self.scan:
            if self.scan.poll() is None and now - self.scan_ts < SCAN_MAX:
                return
            if self.scan.poll() is None:
                self.end_scan()
                print(time.strftime("%F %T"), "scan timed out", flush=True)
            elif self.scan.returncode:
                print(time.strftime("%F %T"), "scan failed with code", self.scan.returncode, flush=True)
            self.scan = None
        if now - max(self.scan_ts, load(OPPS).get("ts") or 0) < SCAN_S or subprocess.run(["/usr/bin/pgrep", "-f", r"kalshiquant\.scan"], capture_output=True).returncode == 0:
            return
        self.scan_ts = now
        self.scan = subprocess.Popen([sys.executable, "-m", "kalshiquant.scan"], cwd=ROOT, env=os.environ | {"OMP_NUM_THREADS": "3"})

    def end_scan(self):
        if self.scan and self.scan.poll() is None:
            self.scan.terminate()
            try:
                self.scan.wait(10)
            except subprocess.TimeoutExpired:
                self.scan.kill()
                self.scan.wait()


def run():
    if not pid.claim(PID, "verdict"):
        sys.exit("Already running.")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    b, last = Board(), None
    try:
        while not stop.is_set():
            t0 = time.time()
            try:
                b.scans()
                head, n = b.tick()
                if head != last:
                    print(time.strftime("%F %T"), head, n, flush=True)
                    last = head
            except Exception as e:  # keep going, but show it
                print(time.strftime("%F %T"), type(e).__name__, str(e)[:200], flush=True)
            stop.wait(max(1, TICK - (time.time() - t0)))
    finally:
        b.end_scan()
        pid.release(PID)  # only removes our own


def show(r):
    d = lambda x: "unknown" if x is None else c(x)
    print(f"{r['verdict'].upper()}: {r['side'].upper()} on {r['title']} ({r['ticker']})")
    print(r["reason"])
    print(f"Price {d(r['price'])}, our estimate {d(r['fair'])}, fee {d(r['fee'])}, expected result {d(r["ev"]) + " a contract" if r["ev"] is not None else "not estimated"}.")
    print("Testing:", r["evidence"])
    if r["verdict"] == "good":
        print(f"Risk at most ${r['max_stake']:.2f}.")


def main(a):
    if a[:1] == ["check"] and len(a) in (3, 4):
        try:
            show(check(*a[1:]))
        except (ValueError, RuntimeError) as e:
            sys.exit(str(e))
    elif a == ["once"]:
        if pid.running(PID, "verdict"):
            sys.exit("The loop is already running and keeps verdicts.json current.")
        print(*Board(alerts=False).tick())
    elif a == ["run"]:
        run()
    elif a == ["stop"]:
        print("stopping" if pid.stop(PID, "verdict") else "not running")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
