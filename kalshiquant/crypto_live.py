"""Live 15-minute BTC and ETH forecasts, checked against settlements. Never trades, not even on paper.
python -m kalshiquant.crypto_live freeze | run | stop

The coefficients are frozen in reports/crypto_frozen.json, so everything logged after that date is a forward test."""
import json, signal, sys, threading, time
from types import SimpleNamespace
import httpx, numpy as np, pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LinearRegression, LogisticRegression
from . import pid
from .config import DATA, ROOT, STATE
from .crypto import COINS, END, HAR, KINDS, MINUTES, STAKE, VAL, design, features, panel, spot
from .fees import fee
from .kalshi import Kalshi

FROZEN, LOG = ROOT / "reports" / "crypto_frozen.json", DATA / "live" / "crypto_forecasts.jsonl"
PID, VIEW = STATE / "crypto_live.pid", STATE / "crypto_live.json"
RULE = {"BTC": ("price + formula + momentum", .04), "ETH": ("formula alone", .04)}  # as chosen in validation
stop = threading.Event()


def freeze():
    if FROZEN.exists():
        sys.exit("Already frozen.")
    out = {}
    for c in COINS:
        w = pd.read_parquet(DATA / "crypto" / "windows.parquet")
        _, d = features(c, w[(w.coin == c) & (w.strike > 0)], spot(c))
        tr = d[(d.index < VAL - 900) & d.fwd.notna() & d.v1440.notna()]  # same volatility fit as the backtest
        har = LinearRegression().fit(tr[HAR], tr.fwd)
        x = panel(c, END, clean=True)
        fits = {}
        for kind in KINDS:
            for k in MINUTES:
                a = x[x.k == k]
                m = LogisticRegression(C=1.0).fit(design(a, kind), a.y)
                fits[f"{kind}|{k}"] = [float(m.intercept_[0])] + m.coef_[0].tolist()
        out[c] = dict(har=[float(har.intercept_)] + har.coef_.tolist(), smear=float(np.log(np.mean(np.exp(tr.fwd - har.predict(tr[HAR]))))), fits=fits)
    FROZEN.write_text(json.dumps(dict(ts=time.time(), trained_to=END, coins=out), indent=1))


class Feed:
    def __init__(self, coin, api, http):
        self.coin, self.api, self.http, self.bars, self.strikes, self.cur = coin, api, http, {}, {}, None

    def candles(self, end):
        f = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        need = [end - 300 * 60 * i for i in range(5)] if len(self.bars) < 1450 else [end]
        for e in need:
            r = self.http.get(f"https://api.exchange.coinbase.com/products/{self.coin}-USD/candles",
                              params=dict(granularity=60, start=f(e - 299 * 60), end=f(e))).raise_for_status()
            self.bars |= {b[0]: b for b in r.json()}
        self.bars = {t: b for t, b in self.bars.items() if t > end - 1600 * 60}

    def market(self):
        ts = lambda s: int(pd.Timestamp(s).timestamp())
        if not self.cur or time.time() >= self.cur["close"]:
            for m in self.api.get("/markets", series_ticker=COINS[self.coin], status="settled", limit=30)["markets"]:
                self.strikes[ts(m["open_time"])] = float(m["floor_strike"])
            now, self.cur = time.time(), None
            for m in self.api.get("/markets", series_ticker=COINS[self.coin], status="open", limit=5)["markets"]:
                if m.get("floor_strike") and ts(m["open_time"]) <= now < ts(m["close_time"]):
                    self.cur = dict(ticker=m["ticker"], open=ts(m["open_time"]), close=ts(m["close_time"]), strike=float(m["floor_strike"]))
                    self.strikes[self.cur["open"]] = self.cur["strike"]
            self.strikes = dict(sorted(self.strikes.items())[-40:])
        return self.cur

    def row(self, frozen, minute):
        """Same inputs as the backtest, as of the minute mark `minute`."""
        m = self.cur
        d = pd.DataFrame(list(self.bars.values()), columns="t low high open close volume".split()).sort_values("t")
        d.index = d.t + 60
        d = d[d.index <= minute]
        if len(d) < 1400 or d.index.max() < minute:
            return None  # a missing minute means no forecast, never a stale price
        d = d.reindex(range(minute - 1500 * 60, minute + 1, 60))
        d["close"] = d.close.ffill().bfill()
        d["avg"] = d[["open", "high", "low", "close"]].mean(axis=1)
        d["r"] = np.log(d.close).diff().fillna(0)
        w = pd.DataFrame(dict(open=list(self.strikes), strike=list(self.strikes.values())))
        w, d = features(self.coin, w[w.open >= d.index.min()], d)
        x, z = d.iloc[[-1]].copy(), frozen["coins"][self.coin]
        sig = float(np.exp((z["har"][0] + x[HAR].values[0] @ np.array(z["har"][1:]) + z["smear"]) / 2) / np.sqrt(60))
        x["z"] = (np.log(x.close / m["strike"]) - w.basis.iloc[-1]) / (sig * np.sqrt(m["close"] - minute - 40))
        x["raw"] = norm.cdf(x.z)
        for n in (5, 15, 60):
            x[f"m{n}"] = x[f"m{n}"] / (sig * np.sqrt(n * 60))
        return x.assign(sig=sig)


def predict(x, mid, k, z):
    x = x.assign(mid=mid)
    out = {}
    for kind in KINDS:
        b = np.array(z["fits"][f"{kind}|{k}"])
        out[kind] = float(1 / (1 + np.exp(-(b[0] + design(x, kind)[0] @ b[1:]))))
    return out


class Timed:
    """Any Kalshi client, noting when each request was made, so a slow answer counts as old."""
    def __init__(self, api):
        self.api, self.sent = api, 0.0

    def get(self, path, **params):
        self.sent = time.time()
        r = self.api.get(path, **params)
        if r is None:
            raise RuntimeError(f"{path}: not found")
        return r


def books(api, tickers):
    """{ticker: bid, ask, bid_n, ask_n, ts} from the order book, at most 100 tickers. /markets is cached and runs 8 to 20 seconds behind.
    A side nobody quotes is None."""
    from .sim import Quotes  # here, because sim imports this file
    return Quotes.books(Timed(api), list(tickers))


def quote(api, ticker):
    """The live order book, or None when a side is empty: then there is no midpoint and so no forecast."""
    q = books(api, [ticker]).get(ticker)
    if not q or q["bid"] is None or q["ask"] is None or not 0 < q["bid"] < q["ask"] < 1:
        return None
    return {k: q[k] for k in ("bid", "ask", "bid_n", "ask_n")}


def by_source(rows):
    """(order-book rows, older rows with no source, which used cached quotes). The two are never judged together.
    A window that has both is left out of the first group, because its first decision may rest on a cached quote."""
    old = [x for x in rows if x.get("src") != "book"]
    mixed = {x.get("ticker") for x in old}
    return [x for x in rows if x.get("src") == "book" and x.get("ticker") not in mixed], old


def scoreboard(rows):
    """Accuracy and the frozen rule's hypothetical bets on settled windows."""
    out = {}
    for c, (kind, thr) in RULE.items():
        r = [x for x in rows if x["coin"] == c and x.get("y") is not None]
        net = cost = n = 0
        seen = set()
        for x in sorted(r, key=lambda x: x["ts"]):
            if x["ticker"] in seen:
                continue
            p, o = x["p"][kind], []
            for price, pr, win, size in ((x["ask"], p, x["y"], x["ask_n"]), (1 - x["bid"], 1 - p, 1 - x["y"], x["bid_n"])):
                ev = pr - price - .07 * price * (1 - price)
                if ev > thr and .03 <= price <= .97:
                    o.append((ev, price, win, size))
            if o:
                seen.add(x["ticker"])
                _, price, win, size = max(o)
                q = min(int(STAKE / price), int(size))  # never more than was on offer
                if q:
                    paid = q * price + fee(price, q)
                    net, cost, n = net + q * win - paid, cost + paid, n + 1
        e = lambda f: float(np.mean([(f(x) - x["y"]) ** 2 for x in r])) if r else None
        out[c] = dict(forecasts=len(r), windows=len({x["ticker"] for x in r}), market=e(lambda x: (x["bid"] + x["ask"]) / 2),
                      formula=e(lambda x: x["p"]["formula alone"]), rule=kind, thr=thr, bets=n, net=net, roi=net / cost if cost else None)
    return out


def forecast(f, api, z):
    """(what the page and the play-money desk see, the row to log or None) for one coin now, or None. Version 1 only."""
    m = f.market()
    if not m:
        return None
    minute = int(time.time()) // 60 * 60
    k = (minute - m["open"]) // 60
    if time.time() - minute < 3 or not 1 <= k <= 13:
        return None  # give the exchange a moment to publish the finished minute
    f.candles(minute)
    x = f.row(z, minute)
    q = quote(api, m["ticker"]) if x is not None else None
    if q is None:
        return None
    p = predict(x, (q["bid"] + q["ask"]) / 2, min(MINUTES, key=lambda a: abs(a - k)), z["coins"][f.coin])
    now, price = time.time(), float(x.close.iloc[0])
    seen = dict(ticker=m["ticker"], strike=m["strike"], close=m["close"], price=price, ts=now, **q, src="book", p=p, vol=float(x.sig.iloc[0] * np.sqrt(900)))
    if k not in MINUTES or now - minute >= 40 or q["ask"] - q["bid"] > .05 + 1e-9:
        return seen, None
    return seen, dict(coin=f.coin, ticker=m["ticker"], k=k, ts=now, minute=minute, close=m["close"], strike=m["strike"], price=price, **q, src="book", p=p)


def version2(f, r, wait=1.0):
    """(crypto_v2's forecasts for a logged row or None, what went wrong or None). For comparison only: nothing bets on them.
    It works on copies in its own thread, so an error or a hang costs the row nothing but its v2 field."""
    out = {}
    feed = SimpleNamespace(coin=f.coin, cur=dict(ticker=r["ticker"], open=r["close"] - 900, close=r["close"], strike=r["strike"]), bars=dict(f.bars), strikes=dict(f.strikes))

    def work():
        try:
            from . import crypto_v2
            out["p"] = crypto_v2.live(feed, r["minute"], (r["bid"] + r["ask"]) / 2)
            json.dumps(out["p"], allow_nan=False)
        except BaseException as e:
            out.clear()
            out["why"] = f"{type(e).__name__} {str(e)[:200]}"
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(wait)
    if t.is_alive():
        return None, "too slow"
    return out.get("p"), out.get("why")


def run():
    if not pid.claim(PID, "crypto_live"):
        sys.exit("Already running.")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    LOG.parent.mkdir(parents=True, exist_ok=True)
    api, http, z = Kalshi(3), httpx.Client(timeout=8), json.loads(FROZEN.read_text())
    feeds = {c: Feed(c, api, http) for c in COINS}
    rows = [json.loads(x) for x in LOG.read_text().splitlines()] if LOG.exists() else []
    settled = {}
    for x in rows:
        if "settle" in x:
            settled[x["settle"]] = x["y"]
    rows = [x | {"y": settled.get(x["ticker"])} for x in rows if "settle" not in x]
    done, view, errs = {(x["ticker"], x["k"]) for x in rows}, {}, 0

    def write(o):
        with LOG.open("a") as f:
            f.write(json.dumps(o) + "\n")

    def publish():
        book, old = by_source(rows)
        tmp = VIEW.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(ts=time.time(), now=view, score=scoreboard(book), since=book[0]["ts"] if book else None,
                                       score_cached=scoreboard(old), since_cached=old[0]["ts"] if old else None, errors=errs)))
        tmp.replace(VIEW)

    while not stop.is_set():
        t0, new = time.time(), []
        for c, f in feeds.items():
            try:
                got = forecast(f, api, z)
                if got is None:
                    continue
                view[c], row = got
                if row and (row["ticker"], row["k"]) not in done:
                    new.append((f, row))
            except Exception as e:  # keep going after a failed request, but show it
                errs += 1
                print(time.strftime("%F %T"), c, type(e).__name__, str(e)[:200], flush=True)
        publish()  # version 1 goes out before version 2 is even started
        for f, r in new:
            try:
                v2, why = version2(f, r)
            except Exception as e:
                v2, why = None, type(e).__name__
            if why:
                print(time.strftime("%F %T"), r["coin"], "version 2:", why, flush=True)
            r = r | dict(v2=v2)
            try:
                write(r)
            except OSError as e:
                errs += 1
                print(time.strftime("%F %T"), r["coin"], "log:", e, flush=True)
                continue
            done.add((r["ticker"], r["k"]))
            rows.append(r | {"y": None})
        for tk in {x["ticker"] for x in rows if x["y"] is None and time.time() > x["close"] + 20}:
            try:
                m = api.get(f"/markets/{tk}")["market"]
                if m["status"] == "finalized" and m.get("settlement_value_dollars") not in (None, ""):
                    y = float(m["settlement_value_dollars"])
                    write(dict(settle=tk, y=y))
                    for x in rows:
                        if x["ticker"] == tk:
                            x["y"] = y
            except Exception as e:
                errs += 1
                print(time.strftime("%F %T"), tk, type(e).__name__, str(e)[:200], flush=True)
        publish()
        stop.wait(max(1, 10 - (time.time() - t0)))
    pid.release(PID)


if __name__ == "__main__":
    a = sys.argv[1]
    if a == "stop":
        print("stopping" if pid.stop(PID, "crypto_live") else "not running")
    else:
        try:
            {"freeze": freeze, "run": run}[a]()
        finally:
            pid.release(PID)  # only removes our own
