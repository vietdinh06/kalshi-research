"""Live 15-minute BTC and ETH forecasts, checked against settlements. Never trades, not even on paper.
python -m kalshiquant.crypto_live freeze | run | stop

The coefficients are frozen in reports/crypto_frozen.json, so everything logged after that date is a forward test."""
import json, os, signal, sys, threading, time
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


def quote(api, ticker):
    m = api.get(f"/markets/{ticker}")["market"]
    return {k: float(m[v] or 0) for k, v in dict(bid="yes_bid_dollars", ask="yes_ask_dollars", bid_n="yes_bid_size_fp", ask_n="yes_ask_size_fp").items()}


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

    while not stop.is_set():
        t0 = time.time()
        for c, f in feeds.items():
            try:
                m = f.market()
                if not m:
                    continue
                minute = int(time.time()) // 60 * 60
                k = (minute - m["open"]) // 60
                if time.time() - minute < 3 or not 1 <= k <= 13:
                    continue  # give the exchange a moment to publish the finished minute
                f.candles(minute)
                x = f.row(z, minute)
                if x is None:
                    continue
                q = quote(api, m["ticker"])
                near = min(MINUTES, key=lambda a: abs(a - k))
                p = predict(x, (q["bid"] + q["ask"]) / 2, near, z["coins"][c])
                view[c] = dict(ticker=m["ticker"], strike=m["strike"], close=m["close"], price=float(x.close.iloc[0]), ts=time.time(), **q, p=p,
                               vol=float(x.sig.iloc[0] * np.sqrt(900)))
                if k in MINUTES and (m["ticker"], k) not in done and time.time() - minute < 40 and 0 < q["bid"] < q["ask"] < 1 and q["ask"] - q["bid"] <= .05 + 1e-9:
                    r = dict(coin=c, ticker=m["ticker"], k=k, ts=time.time(), minute=minute, close=m["close"], strike=m["strike"], price=float(x.close.iloc[0]), **q, p=p)
                    write(r)
                    done.add((m["ticker"], k))
                    rows.append(r | {"y": None})
            except Exception as e:  # keep going after a failed request, but show it
                errs += 1
                print(time.strftime("%F %T"), c, type(e).__name__, str(e)[:200], flush=True)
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
        tmp = VIEW.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(ts=time.time(), now=view, score=scoreboard(rows), errors=errs, since=rows[0]["ts"] if rows else None)))
        tmp.replace(VIEW)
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
