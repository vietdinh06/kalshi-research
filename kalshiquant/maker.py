"""Do resting orders earn money where taking the price does not? A rule that re-tunes itself weekly on public trades. Plan: docs/EXPERIMENT_LOG.md.
Research only: it reads public records and never places an order.
  python -m kalshiquant.maker fetch | check | final"""
import datetime as dt, hashlib, json, re, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np, pandas as pd
from .kalshi import Kalshi

DIR, REPORT = Path("data/maker"), Path("reports/maker.json")
MLB = [f"KXMLB{x}" for x in "HR KS TOTAL SPREAD HIT TB HRR RFI F5TOTAL".split()]
COIN = ["KXSOL15M", "KXXRP15M", "KXDOGE15M"]
PER_DAY = {**{s: 6 for s in MLB}, **{s: 3 for s in COIN}, "KXWTI": 6, "WEATHER": 8}
LEARN, CHECK, FINAL, END = "2026-05-01", "2026-08-01", "2026-09-01", "2026-11-01"
WEATHER_END = "2026-10-01"  # later days are the weather model's locked final period
EDGES = [.02, .10, .30, .50, .70, .90, .98]
SWEEP, MIN_EVENTS, SAFETY, QTY = 600, 50, 1.0, 100
MONDAY = pd.Timestamp("2026-04-20", tz="UTC").timestamp()
HALF_FEE = pd.Timestamp("2026-08-07T05:00:00Z").timestamp()
VARIANTS = ("maker_worst", "maker_average", "taker")
MON = {m: i + 1 for i, m in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split())}


def sec(x):
    return pd.to_datetime(x, utc=True, format="ISO8601").astype("datetime64[ns, UTC]").astype("int64") / 1e9


# ---------- data ----------
def rank(t):
    return hashlib.sha256(("maker" + t).encode()).hexdigest()


def sample(m, family):
    """The day's first markets by hash. Neither volume nor outcome is looked at, except that untraded markets have nothing to fetch."""
    m = m[(m.close_time >= LEARN) & (m.close_time < (WEATHER_END if family == "WEATHER" else END)) & (m.volume_fp.astype(float) > 0)].copy()
    m["day"], m["h"] = m.close_time.str[:10], m.ticker.map(rank)
    m = m.sort_values("h").groupby("day").head(PER_DAY[family]).sort_values("ticker").reset_index(drop=True)
    return m.assign(family=family)


KEEP = ["ticker", "event_ticker", "open_time", "close_time", "expected_expiration_time", "settlement_ts", "settlement_value_dollars", "volume_fp"]


def listing(api, family):
    if family == "WEATHER":
        return sample(pd.read_parquet("data/weather/markets.parquet")[KEEP], family)
    out = []
    for x in api.pages("/historical/markets", "markets", series_ticker=family, limit=1000):
        if x["close_time"] < LEARN:  # newest first, but a few old ones can be mixed in
            old = old + 1 if out and out[-1] is None else 1
            out.append(None)
            if old > 3000:
                break
        else:
            out.append({k: x.get(k) for k in KEEP})
    return sample(pd.DataFrame([x for x in out if x]), family)


def tape(api, ticker):
    return [(ticker, x["created_time"], float(x["yes_price_dollars"]), float(x["count_fp"]), x["taker_side"] == "yes")
            for x in api.pages("/historical/trades", "trades", ticker=ticker, limit=1000) if not x.get("is_block_trade")]


def fetch():
    DIR.mkdir(parents=True, exist_ok=True)
    api = Kalshi(6)
    api.lim.hi = 8.0  # leaves room for the live programs

    def lists(f):
        p = DIR / f"markets_{f}.parquet"
        if not p.exists():
            listing(api, f).to_parquet(p)
        print(f, len(pd.read_parquet(p)), flush=True)
    with ThreadPoolExecutor(5) as pool:
        list(pool.map(lists, PER_DAY))
    for f in PER_DAY:
        T = pd.read_parquet(DIR / f"markets_{f}.parquet").ticker.tolist()
        for i in range(0, len(T), 200):
            p = DIR / f"trades_{f}_{i:05d}.parquet"
            if p.exists():
                continue
            with ThreadPoolExecutor(6) as pool:
                rows = [r for part in pool.map(lambda t: tape(api, t), T[i:i + 200]) for r in part]
            d = pd.DataFrame(rows, columns=["ticker", "ts", "yes", "count", "taker_yes"])
            d["ts"] = sec(d.ts)
            d.to_parquet(tmp := p.with_suffix(".tmp"))
            tmp.rename(p)
        print("trades", f, dt.datetime.now().strftime("%H:%M"), flush=True)


# ---------- from trades to bets ----------
def start(ticker):
    """Scheduled first pitch from the ticker, in Eastern time."""
    y, mon, d, h, m = re.match(r"[A-Z0-9]+-(\d\d)([A-Z]{3})(\d\d)(\d\d)(\d\d)", ticker).groups()
    return dt.datetime(2000 + int(y), MON[mon], int(d), int(h), int(m), tzinfo=ZoneInfo("America/New_York")).timestamp()


def phase(family, ticker, close, ts):
    if family in MLB:
        return np.where(ts < start(ticker), "before", "during")
    left = close - ts
    a, b = (60, 300) if family in COIN else (6 * 3600, 24 * 3600)
    return np.where(left < a, "last", np.where(left < b, "middle", "early"))


def swept(ts, price):
    """Was each resting bid run over: a trade below its price at the same moment or within 10 minutes? Trades all hit bids, in time order."""
    low = pd.Series(price).groupby(ts).transform("min").to_numpy()
    back = pd.Series(low[::-1], index=pd.to_datetime((ts[-1] - ts[::-1]) * 1e9))
    return back.rolling(f"{SWEEP}s", closed="both").min().to_numpy()[::-1] < price - 1e-9


def bets_of(m, t):
    """One order per variant and cell in one market, at its first fill. `price` is what the bettor pays for its own side.
    Never average over the cell: later, lower prices would leak in, which showed 4 cents of false profit on simulated fair prices."""
    out = []
    ph = phase(m.family, m.ticker, m.close, t.ts.to_numpy())
    for taker_yes in (True, False):
        k = (t.taker_yes == taker_yes).to_numpy()
        if not k.any():
            continue
        ts, yes = t.ts.to_numpy()[k], t.yes.to_numpy()[k]
        own = 1 - yes if taker_yes else yes  # the maker's side and price
        i = np.lexsort((-np.round(own, 4), ts))  # one order that hits several bids fills the highest first
        ts, own, when = ts[i], own[i], ph[k][i]
        run = swept(ts, own)
        for variant, side_yes, price, use in (("maker_worst", not taker_yes, own, run), ("maker_average", not taker_yes, own, run | True),
                                              ("taker", taker_yes, 1 - own, run | True)):
            cell = np.digitize(np.round(price, 4), EDGES)
            ok = use & (cell > 0) & (cell < len(EDGES))
            for c, p in {(c, p) for c, p in zip(cell[ok], when[ok])}:
                z = ok & (cell == c) & (when == p)
                out.append((variant, m.ticker, m.event_ticker, m.family, "yes" if side_yes else "no", int(c), p, float(price[np.argmax(z)]), float(ts[np.argmax(z)]),
                            m.value if side_yes else 1 - m.value, m.close, m.settled))
    return out


COLS = ["variant", "ticker", "event", "family", "side", "bucket", "phase", "price", "filled", "win", "close", "settled"]
CELL = ["family", "side", "bucket", "phase"]


def build(family):
    m = pd.read_parquet(DIR / f"markets_{family}.parquet")
    m = m[pd.to_numeric(m.settlement_value_dollars, errors="coerce").notna()].copy()
    m["value"], m["close"], m["settled"] = m.settlement_value_dollars.astype(float), sec(m.close_time), sec(m.settlement_ts)
    m = {r.ticker: r for r in m.itertuples()}
    out = []
    for p in sorted(DIR.glob(f"trades_{family}_*.parquet")):
        for tick, t in pd.read_parquet(p).sort_values(["ticker", "ts"], kind="stable").groupby("ticker", sort=False):
            if tick in m:
                out += bets_of(m[tick], t)
    return pd.DataFrame(out, columns=COLS)


def finish(b):
    b = b.copy()
    half = b.family.isin(MLB) & (b.filled >= HALF_FEE)  # Kalshi's public list of fee changes; back to full on 2026-12-14
    b["fee"] = np.where(b.variant == "taker", np.ceil(np.round(np.where(half, 3.5, 7) * QTY * b.price * (1 - b.price), 6)) / 100, 0.0)
    b["game"] = b.event.str.split("-", n=1).str[1]  # bets on one game, or one time slot, move together
    b["pnl"] = b.win - b.price - b.fee / QTY
    b["day"] = pd.to_datetime(b.close, unit="s").dt.strftime("%Y-%m-%d")
    return b


def bets():
    with ThreadPoolExecutor(4) as pool:
        return finish(pd.concat(pool.map(build, PER_DAY), ignore_index=True))


# ---------- the self-tuning rule ----------
def cells(past):
    """Shrunken profit per contract and its error for each cell, from settled bets only. One event is one observation."""
    e = past.groupby(CELL + ["event"], observed=True).pnl.mean().groupby(level=CELL).agg(["mean", "var", "size"])
    e = e[e["size"] >= MIN_EVENTS]
    if not len(e):
        return e.assign(est=[], err=[])
    v = (e["var"] + 1e-4) / e["size"]
    w = 1 / v
    mu = (w * e["mean"]).sum() / w.sum()
    q, c = (w * (e["mean"] - mu) ** 2).sum(), w.sum() - (w ** 2).sum() / w.sum()
    tau2 = max(0.0, (q - len(e) + 1) / c) if c > 0 else 0.0  # true spread between cells
    w = 1 / (v + tau2)
    mu, mu_var = (w * e["mean"]).sum() / w.sum(), 1 / w.sum()
    keep = tau2 / (tau2 + v)
    return e.assign(est=mu + keep * (e["mean"] - mu), err=np.sqrt(keep * v + (1 - keep) ** 2 * mu_var))


def walk(b, first, last):
    """Bets on markets closing in the period. A bet's cell is chosen from markets settled before the Monday of the week it was filled in."""
    lo, hi = (pd.Timestamp(x, tz="UTC").timestamp() for x in (first, last))
    span = b[(b.close >= lo) & (b.close < hi)]
    week = (span.filled - MONDAY) // (7 * 86400)
    out = []
    for w, g in span.groupby(week):
        c = cells(b[b.settled < MONDAY + w * 7 * 86400])
        good = c[c.est - SAFETY * c.err > 0]
        out.append(g.merge(good[["est"]].reset_index(), on=CELL))
    return pd.concat(out, ignore_index=True) if out else span.assign(est=[])


def summary(x, seed=7):
    """Return on money staked, with a 95% range from resampling whole days."""
    if not len(x):
        return {"bets": 0}
    x = x.assign(cost=x.price + x.fee / QTY)
    g = x.groupby("day")[["pnl", "cost"]].sum().to_numpy()
    i = np.random.default_rng(seed).integers(0, len(g), (5000, len(g)))
    r = g[i].sum(1)
    lo, hi = np.percentile(r[:, 0] / r[:, 1], [2.5, 97.5])
    return {"bets": len(x), "events": int(x.event.nunique()), "days": len(g), "win_rate": float(x.win.mean()), "avg_price": float(x.price.mean()),
            "cents_per_contract": float(100 * x.pnl.mean()), "return": float(x.pnl.sum() / x.cost.sum()), "low": float(lo), "high": float(hi)}


def score(first, last):
    b = bets()
    out = {}
    for v in VARIANTS:
        d = b[b.variant == v]
        w = walk(d, first, last)
        span = d[(d.close >= pd.Timestamp(first, tz="UTC").timestamp()) & (d.close < pd.Timestamp(last, tz="UTC").timestamp())]
        out[v] = {"chosen": summary(w), "everything": summary(span), "by_family": {f: summary(g) for f, g in w.groupby("family")},
                  "learned": {"/".join(map(str, k)): [round(float(r.est), 4), round(float(r.err), 4), int(r["size"])]
                              for k, r in cells(d[d.settled < pd.Timestamp(first, tz="UTC").timestamp()]).sort_values("est", ascending=False).head(15).iterrows()}}
        if len(w):
            from .luck import luck
            out[v]["luck"] = luck(w.assign(qty=QTY, event=w.game)[["ticker", "price", "side", "qty", "fee", "event", "win"]], tried=len(VARIANTS))
    return out


def main(what):
    if what == "fetch":
        return fetch()
    rep = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    if what == "final" and "final" in rep:
        raise SystemExit("The final period was already scored. It is scored once.")
    span = {"check": (CHECK, FINAL), "final": (FINAL, END)}[what]
    rep[what] = {"scored": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), **score(*span)}
    REPORT.write_text(json.dumps(rep, indent=1, default=float))
    for v in VARIANTS:
        print(v, rep[what][v]["chosen"], "| everything", rep[what][v]["everything"], "| luck", rep[what][v].get("luck"))


if __name__ == "__main__":
    main(sys.argv[1])
