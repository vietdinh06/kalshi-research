"""15-minute BTC and ETH up/down markets, under the plan in docs/EXPERIMENT_LOG.md.
python -m kalshiquant.crypto kalshi | spot BTC | spot ETH | validate | final"""
import json, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
import httpx, numpy as np, pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LinearRegression, LogisticRegression
from .config import DATA, ROOT, STATE
from .fees import fee
from .ingest import flat
from .kalshi import Kalshi
warnings.filterwarnings("ignore")

DIR, REPORT = DATA / "crypto", ROOT / "reports" / "crypto.json"
COINS = {"BTC": "KXBTC15M", "ETH": "KXETH15M"}
T = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp())
VAL, FINAL, END = T("2026-12-06"), T("2026-12-16"), T("2026-12-29 12:00")
MINUTES, THR, STAKE = (2, 5, 8, 11, 13), (.01, .02, .04), 50.0
KINDS = ("recalibrated price", "formula alone", "price + formula", "price + formula + momentum")
lg = lambda p: np.log(np.clip(p, .003, .997) / (1 - np.clip(p, .003, .997)))


def fetch_kalshi():
    api, rows = Kalshi(6), []
    for c, s in COINS.items():
        for m in api.pages("/markets", "markets", limit=1000, series_ticker=s, status="settled"):
            rows.append(dict(coin=c, ticker=m["ticker"], open=T(m["open_time"][:19]), close=T(m["close_time"][:19]),
                             strike=float(m["floor_strike"] or 0), y=float(m["settlement_value_dollars"]), volume=float(m["volume_fp"])))
    m = pd.DataFrame(rows)
    m.to_parquet(DIR / "windows.parquet")
    jobs = [g for _, g in m.groupby(m.close // (18 * 900))]

    def run(g):
        r = api.get("/markets/candlesticks", market_tickers=",".join(g.ticker), start_ts=int(g.close.min()) - 900, end_ts=int(g.close.max()), period_interval=1)
        return [x for k in r["markets"] for x in flat(k["market_ticker"], k["candlesticks"])]
    with ThreadPoolExecutor(6) as ex:
        q = pd.DataFrame([x for r in ex.map(run, jobs) for x in r], columns="ticker ts bid ask last volume oi".split())
    q.to_parquet(DIR / "quotes.parquet")
    print(m.groupby("coin").agg(n=("ticker", "size"), first=("close", "min"), last=("close", "max")), len(q), "minute quotes")


def fetch_spot(coin):
    http, rows = httpx.Client(timeout=20), []
    for a in range(T("2026-11-11"), END + 3600, 300 * 60):
        f = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        for k in range(8):
            r = http.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles", params=dict(granularity=60, start=f(a), end=f(a + 299 * 60)))
            if r.status_code == 200:
                break
            time.sleep(1 + k)
        r.raise_for_status()
        rows += r.json()
        time.sleep(.15)
    d = pd.DataFrame(rows, columns="t low high open close volume".split()).drop_duplicates("t").sort_values("t")
    d.to_parquet(DIR / f"spot_{coin}.parquet")
    print(coin, len(d), "minutes, missing", (d.t.max() - d.t.min()) // 60 + 1 - len(d))


def spot(coin):
    """Indexed by the time each minute ended, so a row holds only what was known at that time."""
    d = pd.read_parquet(DIR / f"spot_{coin}.parquet")
    d.index = d.t + 60
    d = d.reindex(range(int(d.index.min()), int(d.index.max()) + 1, 60))
    d["miss"] = d.close.isna().rolling(1440, min_periods=1).sum()
    d["close"] = d.close.ffill()
    d["avg"] = d[["open", "high", "low", "close"]].mean(axis=1).fillna(d.close)
    d["r"] = np.log(d.close).diff().fillna(0)
    return d


def features(coin, w, d):
    """Volatility inputs, basis and recent returns at every decision minute."""
    r2 = d.r ** 2
    for n in (15, 60, 360, 1440):
        d[f"v{n}"] = np.log(r2.rolling(n).mean() + 1e-10)
    d["fwd"] = np.log(r2.rolling(15).mean().shift(-15) + 1e-10)
    h = (d.index % 86400) / 86400 * 2 * np.pi
    for k in (1, 2, 3):
        d[f"s{k}"], d[f"c{k}"] = np.sin(k * h), np.cos(k * h)
    d["wkend"] = (pd.to_datetime(d.index, unit="s").dayofweek >= 5).astype(float)
    for n in (5, 15, 60):
        d[f"m{n}"] = d.r.rolling(n).sum()
    # The strike is the index average over the minute before the open; compare it with Coinbase's average for that minute.
    w = w.sort_values("open").copy()
    w["gap"] = np.log(d.avg.reindex(w.open).values / w.strike)
    w["basis"] = w.gap.ewm(halflife=4).mean()  # known at the open
    return w, d


HAR = ["v15", "v60", "v360", "v1440", "s1", "c1", "s2", "c2", "s3", "c3", "wkend"]


def panel(coin, last, clean=False):
    """clean=True drops times with a missing exchange minute in the past day, when the price or volatility is stale."""
    w = pd.read_parquet(DIR / "windows.parquet")
    w = w[(w.coin == coin) & (w.strike > 0) & w.y.isin([0, 1]) & (w.close <= last) & (w.close - w.open == 900)]
    w, d = features(coin, w, spot(coin))
    tr = d[(d.index < VAL - 900) & d.fwd.notna() & d.v1440.notna()]
    har = LinearRegression().fit(tr[HAR], tr.fwd)
    smear = np.log(np.mean(np.exp(tr.fwd - har.predict(tr[HAR]))))
    q, out = pd.read_parquet(DIR / "quotes.parquet"), []
    for k in MINUTES:
        x = w.assign(k=k, ts=w.open + k * 60)
        x = x.merge(q[["ticker", "ts", "bid", "ask"]], on=["ticker", "ts"]).merge(
            q[["ticker", "ts", "bid", "ask"]].assign(ts=lambda z: z.ts - 60), on=["ticker", "ts"], how="left", suffixes=("", "_next"))
        x = x.merge(d[HAR + ["close", "m5", "m15", "m60", "miss"]].rename(columns={"close": "px"}), left_on="ts", right_index=True).dropna(subset=HAR + ["px", "basis"])
        out.append(x)
    x = pd.concat(out)
    x = x[x.miss == 0] if clean else x
    x["sig"] = np.exp((har.predict(x[HAR]) + smear) / 2) / np.sqrt(60)  # per square-root second
    tau = x.close - x.ts
    x["z"] = (np.log(x.px / x.strike) - x.basis) / (x.sig * np.sqrt(tau - 40))
    x["raw"] = norm.cdf(x.z)
    for n in (5, 15, 60):
        x[f"m{n}"] = x[f"m{n}"] / (x.sig * np.sqrt(n * 60))
    x["mid"] = (x.bid + x.ask) / 2
    x["period"] = np.where(x.close <= VAL, "fit", np.where(x.close <= FINAL, "validation", "final"))
    return x[(x.bid > 0) & (x.ask < 1) & (x.ask > x.bid) & (x.ask - x.bid <= .05 + 1e-9)].reset_index(drop=True)


def design(x, kind):
    a, m = lg(x.mid.values), x[["m5", "m15", "m60"]].clip(-4, 4).values
    z = np.clip(x.z.values, -4, 4)
    f = np.c_[z, z ** 3 / 10]  # the cubic term lets the tails differ from a normal curve
    return {"recalibrated price": a[:, None], "formula alone": f, "price + formula": np.c_[a, lg(x.raw.values) - a],
            "price + formula + momentum": np.c_[a, lg(x.raw.values) - a, m]}[kind]


def forecast(tr, te, kind):
    """One fit per decision minute, since the price and the formula deserve different weights as time runs out."""
    p = pd.Series(np.nan, te.index)
    for k in MINUTES:
        a, b = tr[tr.k == k], te[te.k == k]
        if len(b):
            p[b.index] = LogisticRegression(C=1.0).fit(design(a, kind), a.y).predict_proba(design(b, kind))[:, 1]
    return p


def bets(x, p, thr, late=False):
    o = []
    for side, c, n, pr, win in (("yes", x.ask, x.ask_next, p, x.y), ("no", 1 - x.bid, 1 - x.bid_next, 1 - p, 1 - x.y)):
        o.append(pd.DataFrame(dict(ticker=x.ticker, ts=x.ts, k=x.k, side=side, price=c, late=n, prob=pr, win=win)))
    o = pd.concat(o)
    o["ev"] = o.prob - o.price - .07 * o.price * (1 - o.price)
    o = o[(o.ev > thr) & o.price.between(.03, .97)].sort_values(["ts", "ev"], ascending=[True, False]).drop_duplicates("ticker")
    if late:
        o = o[o.late.between(.01, .99)].assign(price=lambda z: z.late)
    qty = np.floor(STAKE / o.price)
    o["cost"] = qty * o.price + [fee(a, b) for a, b in zip(o.price, qty)]
    o["pnl"] = qty * o.win - o.cost
    return o


def boot(num, den, ts, a=.05, n=5000):
    d = pd.DataFrame(dict(a=np.asarray(num, float), b=np.asarray(den, float), g=np.asarray(ts) // 21600)).groupby("g").sum().values
    if len(d) < 5:
        return float("nan"), float("nan")
    s = d[np.random.default_rng(11).integers(0, len(d), (n, len(d)))].sum(1)
    return tuple(float(v) for v in np.quantile(s[:, 0] / s[:, 1], [a / 2, 1 - a / 2]))


def brier(x, p):
    m, e = (x.mid - x.y) ** 2, (p - x.y) ** 2
    lo, hi = boot(m - e, m, x.ts)
    return dict(n=len(x), windows=int(x.ticker.nunique()), market=float(m.mean()), ours=float(e.mean()), gain=float(1 - e.sum() / m.sum()), lo=lo, hi=hi)


def result(o, a=.05):
    if not len(o):
        return dict(trades=0)
    lo, hi = boot(o.pnl, o.cost, o.ts, a)
    return dict(trades=len(o), net=float(o.pnl.sum()), roi=float(o.pnl.sum() / o.cost.sum()), lo=lo, hi=hi)


def main(final):
    if REPORT.exists() and json.loads(REPORT.read_text())["final"]:
        sys.exit("Already scored. New ideas need new data.")
    scores, rows, chosen = [], [], {}
    for coin in COINS:
        x = panel(coin, END if final else FINAL)
        tr, va = x[x.period == "fit"], x[x.period == "validation"]
        best = None
        for kind in KINDS:
            p = forecast(tr, va, kind)
            s = dict(coin=coin, kind=kind, period="validation", **brier(va, p))
            scores.append(s)
            print(f"{coin} {kind:27s} n={s['n']} market={s['market']:.4f} ours={s['ours']:.4f} gain={s['gain']:+.2%} [{s['lo']:+.2%},{s['hi']:+.2%}]")
            for thr in THR:
                r = dict(coin=coin, kind=kind, thr=thr, period="validation", **result(bets(va, p, thr)))
                rows.append(r)
                if r["trades"]:
                    l = result(bets(va, p, thr, late=True))
                    print(f"    >{thr:.2f} trades={r['trades']:4d} roi={r['roi']:+.1%} [{r['lo']:+.1%},{r['hi']:+.1%}]  one minute late {l.get('roi', 0):+.1%}")
                if r["trades"] >= 100 and (best is None or r["lo"] > best["lo"]):
                    best = r
        chosen[coin] = best and dict(kind=best["kind"], thr=best["thr"], val_roi=best["roi"], passed=False)
        if final and best:
            old, te = x[x.period != "final"], x[x.period == "final"]
            for kind in KINDS:
                scores.append(dict(coin=coin, kind=kind, period="final test", **brier(te, forecast(old, te, kind))))
            p = forecast(old, te, best["kind"])
            r, l = result(bets(te, p, best["thr"]), .025), result(bets(te, p, best["thr"], late=True))
            rows.append(dict(coin=coin, kind=best["kind"], thr=best["thr"], period="final test", **r))
            chosen[coin].update(passed=bool(r["trades"] and r["lo"] > 0 and l.get("roi", 0) > 0), late_roi=l.get("roi"), **{f"test_{a}": b for a, b in r.items()})
            print("FINAL", coin, chosen[coin])
    out = json.loads(json.dumps(dict(ts=time.time(), final=final, scores=scores, trades=rows, chosen=chosen)), parse_constant=lambda v: None)
    (STATE / "crypto.json").write_text(json.dumps(out))
    if final:
        REPORT.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    {"kalshi": fetch_kalshi, "spot": lambda: fetch_spot(sys.argv[2]), "validate": lambda: main(False), "final": lambda: main(True)}[sys.argv[1]]()
