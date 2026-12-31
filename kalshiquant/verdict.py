"""Says whether a trade is good, unproven or bad. Research only: it reads public prices and never trades.
python -m kalshiquant.verdict check TICKER yes|no [PRICE] | once | run | stop

The bar for good, lowered on 2026-12-29 after the test results were known: the market type's rule made money on at least 100 held-out bets and in every
extra check its report recorded, and this price shows the tested edge right now. That is not proof, so `proven` says whether the older bar is met too:
the whole held-out range above zero and an independent check. When evidence is missing the answer is never good."""
import hashlib, json, math, os, re, signal, subprocess, sys, threading, time
from datetime import datetime
from pathlib import Path
import httpx
from . import pid
from .config import API, DATA, ROOT, STATE
from .crypto import COINS, STAKE
from .crypto_live import RULE, books, by_source
from .fees import fee
from .kalshi import PUBLIC, Kalshi
from .risk import Limits, size

REPORTS, OPPS, PAPER = ROOT / "reports", STATE / "opportunities.json", STATE / "paper.json"
VIEW, FORECASTS, SPORTS = STATE / "crypto_live.json", DATA / "live" / "crypto_forecasts.jsonl", STATE / "desk_sports.json"
OUT, LOG, PID, QUOTES = STATE / "verdicts.json", DATA / "live" / "verdicts.jsonl", STATE / "verdict.pid", STATE / "nfl_quotes.json"
TICKER = re.compile(r"[A-Z0-9]{2,40}(-[A-Z0-9.]{1,60}){1,6}")
LEAGUE = re.compile(r"KX(NFL|NBA|NHL|NCAAMB|NCAAWB|NCAAF|EPL|UCL)")
FRESH, GOOD_S = Limits().quote_age_s, 10    # oldest usable quote, and the oldest a good call may rest on
FIRE_S, SLIP = 30, .01                      # a crypto signal is current this long, and only while the price is this close to the one it saw
FORECAST_S, KICK_S, DRIFT = 45 * 60, 3 * 3600, .03  # an NFL forecast is void if older, further from kickoff or if the midpoint has moved more
CYCLE_S, LIST_S, BATCH = 80, 600, 100       # every NFL order book is read about this often, open contracts are listed this often, books per request
SCAN_S, SCAN_MAX, RETRY, TICK = 1800, 900, 120, 10
SPORT_S = 600                               # a sports signal counts for the 10 minutes after its decision time, one hour before the start
PER_HOUR, CHECKS, MIN_BETS = 3, 5, 100      # alerts an hour, live re-checks a tick, fewest held-out bets a good trade may rest on
NO_BOOK = "The live order book could not be read, so there is no current price."
PENDING = "No call yet: the price still needs a live check."
stop = threading.Event()
_cache = {}
c = lambda x: f"{100 * x:.1f}".removesuffix(".0") + "¢"
clean = lambda s: " ".join("".join(x if x.isprintable() else " " for x in str(s or "")).split())[:200]


def num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def cached(path, parse, empty, kind="json"):
    """parse(bytes) of a file, run again only when the file changes. Missing or broken files give `empty`. `kind` keeps two ways of reading one file apart."""
    try:
        s = path.stat()
        key = (s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino)
        if _cache.get((path, kind), (None,))[0] != key:
            _cache[path, kind] = (key, parse(path.read_bytes()))
        return _cache[path, kind][1]
    except (OSError, ValueError):
        return empty


def load(path):
    x = cached(path, json.loads, {})
    return x if isinstance(x, dict) else {}


def split(raw):
    """The JSON objects in a log, skipping damaged lines."""
    out = []
    for x in raw.decode(errors="replace").splitlines():
        try:
            x = json.loads(x)
        except ValueError:
            continue
        if isinstance(x, dict):
            out.append(x)
    return out


def lines(path):
    return cached(path, split, [], "lines")


def opp_rows():
    """Scan rows with usable numbers."""
    rows = load(OPPS).get("rows")
    ok = lambda x: isinstance(x, dict) and TICKER.fullmatch(str(x.get("ticker"))) and all(num(x.get(k)) for k in ("bid", "ask", "fair", "kick_ts"))
    return [x for x in rows if ok(x)] if isinstance(rows, list) else []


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
UNREAD = "Test results for this market type could not be read, so it counts as not passed."


def standing(series):
    """How a market type did in testing. ok: the report shows a sound pass. approved: independently checked too. good: clears the lower bar,
    so its trades may be called good. Also thr, kind (the tested formula) and text."""
    pct = lambda x: f"{100 * x:+.1f}%"
    coin = next((k for k, s in COINS.items() if s == series), None)
    file = "results.json" if series.startswith("KXNFL") else "crypto.json" if coin else "sports.json"
    sha, obj = cached(REPORTS / file, lambda b: (hashlib.sha256(b).hexdigest(), json.loads(b)), (None, None), "hashed")
    no = lambda text: dict(ok=False, approved=False, good=False, thr=None, kind=None, text=text)
    if not isinstance(obj, dict):
        return no(UNREAD)
    if file == "sports.json":
        rows = obj.get("rows")
        if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
            return no(UNREAD)
        x = next((x for x in rows if x.get("series") == series), None)
        if x and x.get("skipped") is True:
            return no("Not tested: too little price history for this market type.")
        if x and x.get("trades") == 0 and num(x.get("n")):
            return no(f"Did not pass: the simulated test found no bet worth its fees in {x['n']} held-out contracts.")
        # `strict` is this report's own harder limit, already split over all its market types.
        r = x and dict(x, thr=.01, more=num(x.get("strict")) and x["strict"] > 0, lean=True, final=True)
        n, roi, lo, hi = ((r or {}).get(k) for k in ("trades", "roi", "lo", "hi"))
    else:
        chosen = obj.get("chosen")
        if not isinstance(chosen, dict):
            return no(UNREAD)
        x = chosen.get(coin or series)
        if x is not None and not isinstance(x, dict):
            return no(UNREAD)
        # The crypto plan also needed a profit when filled one minute late.
        late = not coin or (num(x.get("late_roi")) and x["late_roi"] > 0) if x else False
        r = x and dict(x, more=late, lean=late and num(x.get("val_roi")) and x["val_roi"] > 0, final=obj.get("final"))
        n, roi, lo, hi = (r or {}).get("test_n", (r or {}).get("test_trades")), *((r or {}).get(f"test_{k}") for k in ("roi", "lo", "hi"))
    if not r:
        for p in sorted(REPORTS.glob("*.json")):
            if p.name not in ("results.json", "crypto.json", "sports.json", "crypto_frozen.json", "approved.json") and re.search(rf"\b{re.escape(series)}\b", cached(p, lambda b: b.decode(errors="replace"), "", "text")):
                return no(f"This market type has its own report ({p.stem}), which is not connected to these verdicts, so it counts as not passed.")
        return no("This market type has never been tested.")
    if not all(map(num, (n, roi, lo, hi))) or not lo <= roi <= hi:
        return no(UNREAD)
    least = max(MIN_BETS, r["min_bets"] if num(r.get("min_bets")) else 0)
    claims = r["final"] is True and r.get("passed") is True
    sound = r["final"] is True and num(r.get("thr")) and 0 < r["thr"] < 1 and n >= least
    ok = bool(sound and claims and lo > 0 and r["more"])
    good = ok or bool(sound and roi > 0 and r["lean"])
    ap = load(REPORTS / "approved.json").get("approved")
    approved = ok and isinstance(ap, list) and any(
        isinstance(a, dict) and Path(str(a.get("report"))).name == file and a.get("sha256") == sha and a.get("type") == series
        and isinstance(a.get("by"), str) and bool(a["by"].strip()) and bool(a.get("ts")) for a in ap)
    text = f"{'Passed' if ok else 'Promising, not proven' if good else 'Did not pass'}: {n} simulated held-out bets returned {pct(roi)} after fees ({pct(lo)} to {pct(hi)})."
    if claims and not good:
        text = "The report says this type passed, but it does not meet our minimums, so it counts as not passed."
    text += " An independent check is still needed." if ok and not approved else " It is among the best of about 30 rules tried, so it could be luck." if good and not ok else ""
    return dict(ok=ok, approved=approved, good=good, thr=r["thr"] if good else None, kind=r.get("kind"), text=text)


# ---------- our forecasts ----------
def fires():
    """The frozen crypto rule's one bet per window: the first logged decision minute that qualifies. Same as crypto_live.scoreboard."""
    usable = []
    for x in by_source(lines(FORECASTS))[0]:  # forecasts made from cached quotes are no basis for a call
        try:
            kind, thr = RULE[x["coin"]]
            p = x["p"][kind]
            if isinstance(x["ticker"], str) and all(map(num, (p, x["ts"], x["close"], x["strike"], x["bid"], x["ask"], x["bid_n"], x["ask_n"]))):
                usable.append((x, p, thr))
        except (KeyError, TypeError):
            continue  # a settlement, or one damaged line
    out = {}
    for x, p, thr in sorted(usable, key=lambda g: g[0]["ts"]):
        o = []
        for side, price, pr, n in (("yes", x["ask"], p, x["ask_n"]), ("no", 1 - x["bid"], 1 - p, x["bid_n"])):
            e = pr - price - .07 * price * (1 - price)
            if e > thr and .03 <= price <= .97:
                o.append((e, price, side, n))
        if o and x["ticker"] not in out:
            _, price, side, n = max(o)
            out[x["ticker"]] = dict(row=x, side=side, price=price, p=p, bet=min(int(STAKE / price), int(n)) >= 1)
    return out


def signal_model(f):
    return dict(p=f["p"], side=f["side"], seen={f["side"]: f["price"]}, mid=None, spread=.05, why=None)


def opps_ts():
    t = load(OPPS).get("ts")
    return t if num(t) else 0


def nfl_model(x, now):
    """A scan row as a forecast. `seen` holds the prices the scan saw, because the edge must exist there as well as now."""
    why = "our forecast is out of date" if not 0 <= now - opps_ts() <= FORECAST_S else \
        "the rule was only tested shortly before kickoff" if not 0 < x["kick_ts"] - now <= KICK_S else None
    st = standing(x["ticker"].split("-")[0])
    # The scan's `fair` is the Kalshi midpoint until a type fully passes. The lower bar rests on the tested formula, which must then be the model alone.
    p = x.get("model") if st["good"] and not st["ok"] and st["kind"] == "model alone" else x["fair"]
    return dict(p=p, side=None, seen=dict(yes=x["ask"], no=1 - x["bid"]), mid=(x["bid"] + x["ask"]) / 2, spread=.10, why=why)


def sports_rows():
    """The sports desk's latest signals for types that clear the bar, with usable numbers."""
    rows = load(SPORTS).get("rows")
    ok = lambda x: isinstance(x, dict) and TICKER.fullmatch(str(x.get("ticker"))) and all(num(x.get(k)) for k in ("chance", "bid", "ask", "quote_ts", "starts"))
    return [x for x in rows if ok(x) and standing(x["ticker"].split("-")[0])["good"]] if isinstance(rows, list) else []


def sports_model(x, now):
    """The chance is Kalshi's own price adjusted for a past bias, so it is void once that price moves by more than a cent."""
    why = None if 0 <= now - x["quote_ts"] <= SPORT_S and 3600 - SPORT_S <= x["starts"] - now <= 3600 else "the rule was only tested one hour before the start"
    return dict(p=x["chance"], side=None, seen=dict(yes=x["ask"], no=1 - x["bid"]), mid=(x["bid"] + x["ask"]) / 2, spread=.10, why=why, tight=True)


def model(ticker, series, now):
    """Our own yes probability if one is usable now, and what limits it. p is None when the midpoint is all we have."""
    if series in COINS.values():
        f = fires().get(ticker)
        if not f:
            return dict(p=None, note="the test rule sees no bet here so far")
        if not f["bet"]:
            return dict(p=None, note="the test rule liked a price here, but nothing was on offer")
        if 0 <= now - f["row"]["ts"] <= FIRE_S:
            return signal_model(f)
        t = time.strftime("%-I:%M %p", time.localtime(f["row"]["ts"]))
        return dict(p=None, note=f"the test rule already made its one bet here, {f['side'].upper()} at {c(f['price'])} at {t}")
    if x := next((x for x in opp_rows() if x["ticker"] == ticker), None):
        return nfl_model(x, now)
    x = next((x for x in sports_rows() if x["ticker"] == ticker), None)
    return sports_model(x, now) if x else dict(p=None)


# ---------- saved calls and limits ----------
def call_key(r):
    """One call per crypto window, otherwise one per contract and side."""
    return (r["ticker"],) if r["group"] == "Crypto" else (r["ticker"], r["side"])


def parse_log(raw):
    calls, sent = {}, {}
    for x in split(raw):
        try:
            if "call" in x:
                r = x["call"]
                if not (num(r["price"]) and num(r["fee"]) and num(r["ts"]) and r["side"] in ("yes", "no")):
                    continue
                k = call_key(r)
                if k not in calls or (r["verdict"] == "good" and calls[k]["verdict"] != "good"):
                    calls[k] = dict(r, outcome=None, net=None)
            elif "settle" in x:
                for r in calls.values():
                    if r["ticker"] == x["settle"]:
                        r["outcome"] = x["y"] if r["side"] == "yes" else 1 - x["y"]
                        r["net"] = round(r["outcome"] - r["price"] - r["fee"], 6)
            elif "alert" in x:
                sent[tuple(x["alert"])] = x["ts"]
        except (KeyError, TypeError):
            continue
    return calls, sent


def history():
    """(calls, alerts) from the log, or None if it exists but cannot be read."""
    return cached(LOG, parse_log, None) if LOG.exists() else ({}, {})


def game_of(ticker):
    return (ticker.split("-") + [""])[1] or ticker


def bet_group(ticker):
    """The tested rules take one bet per game and type, or per player and stat, or per crypto window."""
    p = ticker.split("-")
    return (ticker,) if p[0] in COINS.values() else tuple(p[:3] if len(p) > 3 else p[:2])


def stake(ticker, side, prob, price, age, displayed, now, calls):
    """Dollars allowed by risk.size after the paper account's bets and every trade already called good. Anything unreadable means none."""
    a = load(PAPER)
    try:
        if a["halt"] is not None:
            return 0.0, clean(a["halt"]) or "trading is halted"
        if not -5 <= now - PAPER.stat().st_mtime <= 7200:
            return 0.0, "the paper account has not been updated lately"
        held = [p for p in a["positions"] if p["status"] == "Open"]
        mine = [r for r in calls if r["verdict"] == "good" and (r["ticker"], r["side"]) != (ticker, side)]
        live = [r for r in mine if r.get("outcome") is None]
        nums = [a[k] for k in ("risk_today", "open_risk", "equity", "peak")] + [p[k] for p in held for k in ("qty", "price", "fee")] + [r["max_stake"] for r in mine]
        if not all(num(x) and x >= 0 for x in nums) or not a["equity"] or not a["peak"]:
            return 0.0, "the paper account has values that make no sense"
        total = lambda rs: sum(r["max_stake"] for r in rs)
        g = game_of(ticker)
        usd, why = size(prob, price, age, displayed, a["risk_today"] + total(r for r in mine if now - r["ts"] < 86400),
                        sum(p["qty"] * p["price"] + p["fee"] for p in held if game_of(p["ticker"]) == g) + total(r for r in live if game_of(r["ticker"]) == g),
                        a["open_risk"] + total(live), a["equity"], a["peak"])
    except (KeyError, TypeError, AttributeError, OSError):
        return 0.0, "the paper account could not be read"
    return math.floor(usd * 100 + 1e-6) / 100, why


# ---------- the verdict ----------
def judge(ticker, title, group, side, q, price=None, now=None, m=None, live=False, fees=None, calls=None):
    """q holds the YES quote: bid, ask, bid_n, ask_n, ts, closes, open. `live` means q was just fetched for this contract; only then can it be good.
    fees is dict(mult, maker) as confirmed by Kalshi, or None if unknown. fee, ev and ev_pct are per contract when buying `qty`, which is 1 unless there is a stake."""
    now, series = now or time.time(), ticker.split("-")[0]
    m = m if m is not None else model(ticker, series, now)
    st = standing(series)
    row = dict(ticker=ticker, title=clean(title), group=group, side=side, price=price, qty=1, fair=None, fee=None, ev=None, ev_pct=None, proven=st["approved"],
               verdict="unknown", reason="", evidence=st["text"], max_stake=0.0, ts=q.get("ts"), closes=q.get("closes"))

    def end(v, why):
        return row | dict(verdict=v, reason=why)

    if not q.get("open", True) or (q.get("closes") and now >= q["closes"]):
        return end("unknown", "This market is closed.")
    if q.get("why"):
        return end("unknown", q["why"])
    bid, ask = q.get("bid"), q.get("ask")
    if not (num(bid) and num(ask) and 0 < bid < ask < 1):
        return end("unknown", "Nobody is quoting one of the two sides, so there is nothing to compare with.")
    offer, best, mid = (ask, bid, (bid + ask) / 2) if side == "yes" else (1 - bid, 1 - ask, 1 - (bid + ask) / 2)
    offer, best, mid = round(offer, 6), round(best, 6), round(mid, 6)
    price = row["price"] = offer if price is None else price
    if not num(q.get("ts")) or not -5 <= now - q["ts"] <= FRESH:
        return end("unknown", "The price is too old to judge.")
    if fees is None:
        row["fair"] = mid
        return end("unknown", "The fee for this market could not be confirmed, so the cost is unknown.")
    rests = price < offer - 1e-9  # below the offer an order waits, and may pay the smaller maker fee

    def value(p, n=1):
        f = fee(price, n, fees["mult"], maker=rests, maker_fees=fees["maker"]) / n
        e = p - price - f
        row.update(qty=n, fair=round(p, 6), fee=round(f, 6), ev=round(e, 6), ev_pct=round(e / (price + f), 6))
        return e

    raw = lambda p, at: p - at - .07 * fees["mult"] * at * (1 - at)  # the tested rules use the fee before rounding
    p, note, crypto = m.get("p"), m.get("note"), series in COINS.values()
    # Unless a type fully passed, the midpoint is the better estimate, except where its tested rule would bet right now.
    if num(p) and 0 < p < 1 and not rests and m.get("side") in (None, side) and (st["good"] or crypto):
        p, seen = p if side == "yes" else 1 - p, m["seen"][side]
        bar = st["thr"] if st["good"] else RULE[next(k for k, s in COINS.items() if s == series)][1]
        moved = max(abs(offer - seen), abs(price - seen)) > SLIP + 1e-9 if crypto or m.get("tight") else abs((bid + ask) / 2 - m["mid"]) > DRIFT + 1e-9
        met = crypto and abs(price - seen) < 1e-6  # at its own price a logged signal has already met the rule
        edge = .03 <= price <= .97 and ask - bid <= m["spread"] + 1e-9 and (met or raw(p, price) > bar + 1e-12)
        before = crypto or raw(p, seen) > bar + 1e-12  # the edge must have been there when we forecast, not only after the price moved
        go = edge and before and not moved and not m.get("why")
        if not st["ok"]:
            if go and not st["good"]:
                e = value(p)
                return end("unproven", f"The test rule would bet here and make {c(e)} a contract after fees if our estimate is right, but it has not passed its test, so treat this as a guess.")
            note = m.get("why") or (f"the test rule liked {side.upper()} at {c(seen)}, but the price has moved since" if moved else "the test rule does not see enough edge here")
        else:
            e = value(p)
            if raw(p, price) <= 0:
                return end("bad", f"We think it is worth {c(p)}, so paying {c(price)} plus a {c(row['fee'])} fee loses {c(-e)} a contract if our estimate is right.")
            if m.get("why") or moved:
                return end("unknown", f"No call: {m.get('why') or 'the price has moved since our forecast'}.")
            if not edge:
                return end("unproven", f"It looks cheap, but not by enough for our test to cover it (more than {c(bar)} after fees, priced 3¢ to 97¢, narrow spread).")
            if not before:
                return end("unproven", "The edge only appeared after the price moved, and our test never covered that.")
        if go:
            e = value(p)
            if calls is None:
                h = history()
                if h is None:
                    return end("unproven", "Earlier calls could not be read, so the risk limits cannot be checked.")
                calls = h[0].values()
            calls = list(calls)
            if any(r["verdict"] == "good" and bet_group(r["ticker"]) == bet_group(ticker) and (r["ticker"], r["side"]) != (ticker, side) for r in calls):
                return end("unproven", "Another bet on the same game was already called good, and the tested rule takes only one.")
            usd, why = stake(ticker, side, p, price, max(0, now - q["ts"]), q["ask_n"] if side == "yes" else q["bid_n"], now, calls)
            n = int(usd / price)
            while n and n * price + fee(price, n, fees["mult"]) > usd + 1e-9:
                n -= 1
            if not n:
                return end("unproven", f"The price looks good, but the risk limits block it: {why}.")
            e = value(p, n)
            if e <= bar + 1e-12:
                return end("unproven", f"The risk limits allow only {n}, and at that size the fee takes too much of the edge.")
            if not live or now - q["ts"] > GOOD_S:
                return end("unknown", PENDING)
            row["max_stake"] = usd
            how = "This market type passed its test" + ("." if st["approved"] else ", but nobody has checked that independently yet.") if st["ok"] else "Not proven: this formula made money in testing, but that could have been luck."
            return end("good", f"Expected to make {c(e)} a contract after fees if our estimate is right. {how}")
    e, note = value(mid), f"; {note}" if note else ""
    if rests:  # it may never fill, and a fill would itself be news, so no gain is shown
        row.update(ev=None, ev_pct=None)
        if price < best - 1e-9:  # others already bid more, so this fills only after a fall we cannot price
            return end("unknown", f"No call: the live offer is {c(offer)}, so an order at {c(price)} would only fill if the market moved that far against you, and today's estimate would no longer hold{note}.")
        if e > 0:
            return end("unproven", f"The live offer is {c(offer)}, so an order at {c(price)} waits and tends to fill only when the market moves against you, which means no gain can be estimated{note}.")
        return end("bad", f"The live offer is {c(offer)}, and even if an order at {c(price)} filled, the {c(mid)} midpoint would not cover its price and fee{note}.")
    return end("bad", f"Our best estimate is the {c(mid)} Kalshi midpoint, so paying {c(price)} plus a {c(row['fee'])} fee loses about {c(-e)} a contract{note}.")


def when(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() if s else None


def quote(m, book=None):
    """A YES quote: prices, sizes and time from the order book only, status and closing time from the listing `m`, whose prices are cached and never used."""
    ends = [t for t in (when(m.get("close_time")), when(m.get("expected_expiration_time"))) if t]
    if m.get("close_time") and ends and min(ends) < time.time():
        ends = [when(m["close_time"])]  # a late game is still open after its expected end
    b = book or dict(bid=None, ask=None, bid_n=0.0, ask_n=0.0, ts=None, why=NO_BOOK)
    return b | dict(closes=min(ends) if ends else None, open=m.get("status") in ("active", "open"))


def read_books(tickers):
    """Order books for up to 100 contracts. Empty after any failure: a missing book means unknown, never an older or cached price."""
    try:
        return books(client(), tickers)
    except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
        shout("order books", e)
        return {}


def live_quotes(tickers):
    """{ticker: quote} fetched now in two requests. The books come second, so they are the freshest part."""
    ms = {m["ticker"]: m for m in (client().get("/markets", tickers=",".join(tickers), limit=BATCH) or {}).get("markets") or []}
    b = read_books(tickers) if ms else {}
    return {t: quote(ms[t], b.get(t)) for t in tickers if t in ms}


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


def series_info(series):
    """dict(fees, category). fees is None unless Kalshi confirmed a fee formula we handle within the hour; a failure is retried after 30 seconds."""
    now, hit = time.time(), _series.get(series)
    if hit and 0 <= now - hit[0] < (3600 if hit[1]["fees"] else 30):
        return hit[1]
    try:
        s = (client().get(f"/series/{series}") or {}).get("series") or {}
        mult, kind = s.get("fee_multiplier"), s.get("fee_type")
        known = kind in ("quadratic", "quadratic_with_maker_fees") and num(mult) and mult >= 0
        out = dict(fees=dict(mult=float(mult), maker=kind != "quadratic") if known else None, category=s.get("category"))
    except (RuntimeError, httpx.HTTPError, ValueError, AttributeError):
        out = dict(fees=None, category=None)
    _series[series] = (now, out)
    return out


def check(ticker, side, price=None):
    """One verdict on a live quote. ValueError on bad input or an unknown ticker; RuntimeError if Kalshi is down."""
    ticker, side, price = parse(ticker, side, price)
    series = ticker.split("-")[0]
    s = series_info(series)
    try:
        m = (client().get(f"/markets/{ticker}") or {}).get("market")
    except httpx.HTTPStatusError as e:
        raise ValueError(f"Kalshi rejected that ticker (HTTP {e.response.status_code}).") from None
    if not m or m.get("ticker") != ticker:
        raise ValueError(f"Kalshi has no market called {ticker}.")
    title = next((x.get("title") for x in opp_rows() if x["ticker"] == ticker), None)
    title = title or " · ".join(x for x in (clean(m.get("title")), clean(m.get("yes_sub_title"))) if x)
    return judge(ticker, title, group_of(series, s["category"]), side, quote(m, read_books([ticker]).get(ticker)), price, live=True, fees=s["fees"])


# ---------- alerts ----------
def notify(row):
    """The script is fixed text. Market titles only ever travel as arguments, after a first argument that cannot be an option."""
    script = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")
    body = f"{row['side'].upper()} at {c(row['price'])}, risk at most ${math.floor(row['max_stake'] * 100 + 1e-6) / 100:.2f}: {row['title']}"
    try:
        subprocess.run(["/usr/bin/osascript", *(x for s in script for x in ("-e", s)), "Kalshi: good trade" if row.get("proven") else "Kalshi: good trade, not proven", body], timeout=5, check=False, capture_output=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(time.strftime("%F %T"), "alert", type(e).__name__, flush=True)


# ---------- the loop ----------
def save(path, o):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, allow_nan=False))
    tmp.replace(path)


def shout(what, e):
    print(time.strftime("%F %T"), what, type(e).__name__, str(e)[:200], flush=True)


class Board:
    """Calls and alerts live only in the log file, so a restart changes nothing."""
    def __init__(self, alerts=True):
        self.alerts, self.quotes, self.tried = alerts, {}, {}
        self.listed, self.list_ts, self.asked, self.saved = {}, 0.0, {}, 0.0  # open NFL contracts, and when each book was last read
        self.scan, self.scan_ts = None, 0.0

    @property
    def calls(self):
        return (history() or ({}, {}))[0]

    def write(self, o):
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("ab+") as f:
            if f.seek(0, 2):
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")  # a crash left half a line; keep it away from this record
            f.write((json.dumps(o, allow_nan=False) + "\n").encode())

    def record(self, r):
        """Saves a call once. An unproven one is replaced if it later becomes good."""
        old = self.calls.get(call_key(r))
        if num(r["fee"]) and (r["verdict"] == "good" and (not old or old["verdict"] != "good") or r["verdict"] == "unproven" and not old):
            self.write(dict(call=r | dict(src="book")))  # older calls have no src and used cached quotes

    def settle(self, ticker, y):
        self.write(dict(settle=ticker, y=y))

    def confirm(self, r, q, extra=()):
        """The same trade judged again on quote q, fetched just now, after every other good call has used its share of the limits."""
        try:
            h = history()
            if q and h is not None:
                return judge(r["ticker"], r["title"], r["group"], r["side"], q, live=True, fees=series_info(r["ticker"].split("-")[0])["fees"], calls=[*h[0].values(), *extra])
        except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
            shout(r["ticker"], e)
        return r | dict(verdict="unknown", max_stake=0.0, reason="The price could not be checked again, so there is no call.")

    def requote(self, rows):
        try:
            return live_quotes([r["ticker"] for r in rows]) if rows else {}
        except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
            shout("requote", e)
            return {}

    def best(self, ticker, title, group, q, **k):
        """The better of the two sides."""
        rows = [judge(ticker, title, group, s, q, **k) for s in ("yes", "no")]
        # A side waiting for its live check must not lose to a bad one.
        rank = lambda r: (2.5 if r["reason"] == PENDING else ("unknown", "bad", "unproven", "good").index(r["verdict"]), -9 if r["ev"] is None else r["ev"])
        return max(rows, key=rank)

    def crypto(self, now):
        out, view, calls = [], load(VIEW).get("now"), self.calls
        name = lambda coin, x: f"{coin} 15 min: ends at or above ${x['strike']:,.2f}, closes {time.strftime('%-I:%M %p', time.localtime(x['close']))}"
        for t, f in fires().items():
            x, series = f["row"], COINS[f["row"]["coin"]]
            # A failed rule's bets go on the record at the price it saw. One that may be called good is recorded only from a live quote, in tick().
            if f["bet"] and (t,) not in calls and not standing(series)["good"]:
                q = dict(x, closes=x["close"])
                self.record(judge(t, name(x["coin"], x), "Crypto", f["side"], q, now=x["ts"], m=signal_model(f), fees=series_info(series)["fees"]))
        for coin, series in COINS.items():
            try:
                x = view[coin]
                if x.get("src") != "book":
                    continue  # written by a version that still used cached quotes
                q = dict(x, closes=x["close"], ts=x["ts"] if now - x["ts"] <= 45 else None)
                out.append(self.best(x["ticker"], name(coin, x), "Crypto", q, now=now, fees=series_info(series)["fees"]) | dict(ts=x["ts"]))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue  # no window for this coin just now
        return out

    def nfl(self, now):
        opps = opp_rows()
        names = sorted({x["ticker"].split("-")[0] for x in opps})
        if opps and now - self.list_ts > LIST_S:
            self.list_ts = now
            for s in names:
                try:
                    got = {m["ticker"]: {k: m.get(k) for k in ("close_time", "expected_expiration_time", "status")}
                           for m in client().pages("/markets", "markets", limit=1000, series_ticker=s, status="open")}
                    self.listed = {t: m for t, m in self.listed.items() if t.split("-")[0] != s} | got  # contracts no longer listed drop out
                except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
                    shout(s, e)
                    self.list_ts = now - LIST_S + 60  # try again in a minute
        self.reread([x["ticker"] for x in opps if x["ticker"] in self.listed], now)
        if opps and time.time() - self.saved > 30:
            self.saved = time.time()
            save(QUOTES, dict(ts=time.time(), fees={s: series_info(s)["fees"] for s in names}, quotes=self.quotes))
        now = time.time()
        rows = []
        for x in opps:
            # The scan does not say when it saw each price, so without a quote of our own the age is unknown.
            q = self.quotes.get(x["ticker"]) or dict(bid=x["bid"], ask=x["ask"], bid_n=0, ask_n=0, ts=None, closes=None)
            rows.append(self.best(x["ticker"], x.get("title"), "NFL", q, now=now, m=nfl_model(x, now), fees=series_info(x["ticker"].split("-")[0])["fees"]))
        return rows

    def sports(self, now):
        """The few contracts the sports desk forecast in the last 10 minutes, on order books read now."""
        rows = [x for x in sports_rows() if not sports_model(x, now)["why"]][:BATCH]
        live = live_quotes([x["ticker"] for x in rows]) if rows else {}
        return [self.best(x["ticker"], x.get("title"), group_of(x["ticker"].split("-")[0]), live[x["ticker"]], m=sports_model(x, now), fees=series_info(x["ticker"].split("-")[0])["fees"])
                for x in rows if x["ticker"] in live]

    def reread(self, tickers, now):
        """Reads the order books that are due, longest-unread first: a few batches a tick, or everything after a start."""
        self.quotes = {t: q for t, q in self.quotes.items() if t in self.listed}
        due = sorted(tickers, key=lambda t: self.asked.get(t, 0))
        late = sum(now - self.asked.get(t, 0) > FRESH for t in due)
        for i in range(0, max(late, math.ceil(len(due) / BATCH * TICK / CYCLE_S) * BATCH if due else 0), BATCH):
            part = due[i:i + BATCH]
            got = read_books(part) if part else None
            if not got:
                break  # the old quotes stay and soon count as too old; the next tick tries again
            self.asked |= dict.fromkeys(part, now)
            self.quotes |= {t: quote(self.listed[t], got.get(t)) for t in part}

    def results(self, now):
        known = {x["settle"]: x["y"] for x in lines(FORECASTS) if isinstance(x.get("settle"), str) and num(x.get("y"))}
        asked = 0
        for t, closes in {r["ticker"]: r.get("closes") for r in self.calls.values() if r["outcome"] is None}.items():
            if t in known:
                self.settle(t, known[t])
            elif now > (closes or 0) + 120 and now - self.tried.get(t, 0) > 300 and asked < 3:
                self.tried[t], asked = now, asked + 1
                m = (client().get(f"/markets/{t}") or {}).get("market") or {}
                if m.get("status") == "finalized" and m.get("settlement_value_dollars") not in (None, ""):
                    self.settle(t, float(m["settlement_value_dollars"]))

    def confirmed(self, rows):
        """Re-quotes every would-be good row, best first, and drops any whose quote has aged by the time all are done."""
        done, calls = [], self.calls
        wait = [i for i, r in enumerate(rows) if r["reason"] == PENDING]
        wait = sorted(wait, key=lambda i: (calls.get(call_key(rows[i]), {}).get("verdict") != "good", -rows[i]["ev"]))[:CHECKS]
        live = self.requote([rows[i] for i in wait])
        for i in wait:
            rows[i] = self.confirm(rows[i], live.get(rows[i]["ticker"]), done)
            if rows[i]["verdict"] == "good":
                done.append(rows[i])
        now = time.time()
        return [r if r["verdict"] != "good" or now - r["ts"] <= GOOD_S else r | dict(verdict="unknown", max_stake=0.0, reason=PENDING) for r in rows]

    def alert(self, rows, now):
        """One alert per bet, ever, and only if the trade is still good on yet another live quote."""
        for r in rows:
            h = history()
            if r["verdict"] != "good" or h is None:
                continue
            sent = h[1]
            if any(bet_group(t) == bet_group(r["ticker"]) for t, _ in sent) or sum(now - t < 3600 for t in sent.values()) >= PER_HOUR:
                continue
            r = self.confirm(r, self.requote([r]).get(r["ticker"]))
            if r["verdict"] == "good" and time.time() - r["ts"] <= GOOD_S:
                self.write(dict(alert=(r["ticker"], r["side"]), ts=now))  # saved first, so a crash cannot repeat it
                notify(r)

    def tick(self):
        rows = []
        for f in (self.crypto, self.nfl, self.sports):
            try:
                rows += f(time.time())
            except (RuntimeError, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
                shout(f.__name__, e)
        try:
            self.results(time.time())
        except (RuntimeError, httpx.HTTPError) as e:
            shout("results", e)
        rows = self.confirmed(rows)
        for r in rows:
            self.record(r)
        n = {v: sum(r["verdict"] == v for r in rows) for v in ("good", "unproven", "bad", "unknown")}
        order = lambda r: (("good", "unproven").index(r["verdict"]) if r["verdict"] in ("good", "unproven") else 2 if r["group"] == "Crypto" else 3 if r["verdict"] == "bad" else 4,
                           -(r["ev"] if r["ev"] is not None else -9))
        top = sorted(rows, key=order)[:200]
        if n["good"]:
            head = f"{n['good']} good trade{'s' * (n['good'] > 1)} right now. Best: {top[0]['side'].upper()} on {top[0]['title']}."
        elif n["unproven"]:
            head = f"No good trades right now. {n['unproven']} unproven: something looks cheap, but the evidence is not enough to call it good."
        elif not n["bad"]:
            head = "No fresh prices right now, so there is nothing to judge."
        else:
            st = [standing(s) for s in {r["ticker"].split("-")[0] for r in rows}]
            head = "No good trades right now." + (" The tested rules see no price worth taking." if any(s["good"] for s in st) else " No market type clears the bar, so nothing can be called good.")
        recent = sorted(self.calls.values(), key=lambda r: r["ts"], reverse=True)[:50]
        save(OUT, dict(ts=time.time(), headline=head, counts=n, rows=top, recent=recent))
        if self.alerts:
            self.alert(top, time.time())
        return head, n

    def scans(self):
        """Keep one NFL scan going about every 30 minutes. A failed one is tried again after two."""
        now = time.time()
        if self.scan:
            if self.scan.poll() is None and now - self.scan_ts < SCAN_MAX:
                return
            if self.scan.poll() is None:
                self.end_scan()
                print(time.strftime("%F %T"), "scan timed out", flush=True)
                self.scan_ts = now - SCAN_S + RETRY
            elif self.scan.returncode:
                print(time.strftime("%F %T"), "scan failed with code", self.scan.returncode, flush=True)
                self.scan_ts = now - SCAN_S + RETRY
            self.scan = None
        if now - max(self.scan_ts, opps_ts()) < SCAN_S or subprocess.run(["/usr/bin/pgrep", "-f", r"kalshiquant\.scan"], capture_output=True).returncode == 0:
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
        print(f"Risk at most ${r['max_stake']:.2f}, which buys {r['qty']}. The fee above is for that many.")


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
