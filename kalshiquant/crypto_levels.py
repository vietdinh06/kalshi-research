"""BTC and ETH "above X at the hour" markets, under the plan in docs/experiments/crypto_levels.md.
python -m kalshiquant.crypto_levels spot BTC | spot ETH | dvol | strikes | markets | candles | check | final"""
import hashlib, json, sys, time
import httpx, numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression, LogisticRegression
from .config import DATA, ROOT
from .fees import fee
from .ingest import flat
from .kalshi import Kalshi

DIR, OLD, REPORT = DATA / "crypto_levels", DATA / "crypto", ROOT / "reports" / "crypto_levels.json"
T = lambda s, tz="UTC": int(pd.Timestamp(s, tz=tz).timestamp())
FIT, FINAL = T("2025-07-08"), T("2026-07-01", "America/New_York")
PERIODS = {"final": ("2026-07-01", "2026-11-10"), "recent": ("2026-11-24", "2026-12-28")}
LEFT = {"hourly": (45, 20), "5 PM": (240, 60)}  # minutes before the close
GRID, THR, STAKE = {"BTC": (100,), "ETH": (5, 20)}, .04, 50.0
HAR = ["v15", "v60", "v360", "v1440", "s1", "c1", "s2", "c2", "s3", "c3", "wkend", "iv"]
lg = lambda p: np.log(np.clip(p, .003, .997) / (1 - np.clip(p, .003, .997)))


def client():
    k = Kalshi(.5)
    k.lim.lo, k.lim.hi = .1, .5  # this topic's share of the common limit
    return k


# Downloads

def fetch_spot(coin):
    http, rows = httpx.Client(timeout=20), []
    f = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
    for a in range(T("2025-07-01"), T("2026-11-12"), 300 * 60):
        for k in range(10):
            try:
                r = http.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles", params=dict(granularity=60, start=f(a), end=f(a + 299 * 60)))
                if r.status_code == 200:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1 + k)
        r.raise_for_status()
        rows += r.json()
        time.sleep(.12)
    d = pd.DataFrame(rows, columns="t low high open close volume".split()).drop_duplicates("t").sort_values("t")
    d.to_parquet(DIR / f"spot_{coin}.parquet")
    print(coin, len(d), "minutes, missing", (d.t.max() - d.t.min()) // 60 + 1 - len(d))


def fetch_dvol():
    rows = []
    for c in GRID:
        end = T("2026-12-29 12:00") * 1000
        while end:
            j = httpx.get("https://www.deribit.com/api/v2/public/get_volatility_index_data", timeout=30, params=dict(
                currency=c, start_timestamp=T("2025-07-01") * 1000, end_timestamp=end, resolution=3600)).json()["result"]
            rows += [(c, x[0] // 1000 + 3600, x[4]) for x in j["data"]]  # stamped when the hour has ended
            end = j.get("continuation")
            time.sleep(.3)
    d = pd.DataFrame(rows, columns=["coin", "ts", "iv"]).drop_duplicates(["coin", "ts"]).sort_values("ts")
    d.to_parquet(DIR / "dvol.parquet")
    print(d.groupby("coin").ts.agg(["size", "min", "max"]))


def fetch_strikes():
    """15-minute strikes: the index average over the minute before each window opened."""
    api, rows = client(), []
    for c in GRID:
        cur = None
        while True:
            j = api.get("/historical/markets", series_ticker=f"KX{c}15M", limit=1000, **({"cursor": cur} if cur else {}))
            rows += [(c, T(m["open_time"][:19]), float(m.get("floor_strike") or 0)) for m in j["markets"]]
            cur = j.get("cursor")
            if not cur or rows[-1][1] < FINAL - 86400:
                break
    d = pd.DataFrame(rows, columns=["coin", "open", "strike"])
    d.to_parquet(DIR / "strikes15.parquet")
    print(d.groupby("coin").open.agg(["size", "min", "max"]))


# Forecast

def spot(coin):
    """Indexed by the time each minute ended, so a row holds only what was known at that time."""
    d = pd.concat([pd.read_parquet(p / f"spot_{coin}.parquet") for p in (DIR, OLD)]).drop_duplicates("t").sort_values("t")
    d.index = d.t + 60
    return prepare(d.reindex(range(int(d.index.min()), int(d.index.max()) + 1, 60)))


def prepare(d):
    d = d.copy()
    gone = d.close.isna()
    d["miss"] = gone.rolling(1440, min_periods=1).sum()
    d["gone"] = gone.cumsum()
    d["avg"] = d[["open", "high", "low", "close"]].mean(axis=1)  # stays empty when the minute is missing
    d["close"] = d.close.ffill()
    d["r"] = np.log(d.close).diff().fillna(0)
    for n in (15, 60, 360, 1440):
        d[f"v{n}"] = np.log((d.r ** 2).rolling(n).mean() + 1e-10)
    h = (d.index.values % 86400) / 86400 * 2 * np.pi
    for k in (1, 2, 3):
        d[f"s{k}"], d[f"c{k}"] = np.sin(k * h), np.cos(k * h)
    d["wkend"] = (pd.to_datetime(d.index, unit="s").day_of_week >= 5).astype(float)
    return d


def add_iv(d, iv):
    """Last implied volatility known by each minute, at most three hours old."""
    a = pd.merge_asof(pd.DataFrame({"ts": d.index.astype("int64")}), iv[["ts", "iv"]].astype({"ts": "int64"}).sort_values("ts"), on="ts", tolerance=10800)
    d["iv"] = np.log(a.iv.values)
    return d


def gaps(d, s):
    """Coinbase against the index at every 15-minute strike, averaged over strikes already known."""
    s = s[s.strike > 0].drop_duplicates("open").sort_values("open")
    g = pd.DataFrame(dict(at=s.open.values.astype("int64"), gap=np.log(d.avg.reindex(s.open).values / s.strike.values))).dropna()
    g["basis"] = g.gap.ewm(halflife=4).mean()
    return g


class Move:
    """Volatility regression and the shape of standardized moves for one coin and time left, learned from the fit period."""
    def __init__(self, d, left):
        self.left, f = left, d.r.pow(2).rolling(left).mean().shift(-left)
        x = d.assign(fwd=np.log(f + 1e-10), end=d.avg.shift(-left), later=d.gone.shift(-left))
        x = x[((x.index + left * 60) % 3600 == 0) & (x.index >= FIT) & (x.index + left * 60 < FINAL) & (x.miss == 0) & (x.later == x.gone)].dropna(subset=HAR + ["fwd", "end"])
        self.n, self.har = len(x), LinearRegression().fit(x[HAR].values, x.fwd)
        self.r2 = float(self.har.score(x[HAR].values, x.fwd))
        self.u = np.sort(np.abs(np.log(x.end / x.close).values / self.width(x)))

    def width(self, x):
        """One forecast standard deviation of the log move to the settlement average."""
        return np.exp(self.har.predict(x[HAR].values) / 2) / np.sqrt(60) * np.sqrt(self.left * 60 - 40)

    def above(self, z):
        """Chance of a standardized move above z, from the symmetric empirical distribution."""
        z = np.asarray(z, float)
        tail = (1 - np.searchsorted(self.u, np.abs(z)) / len(self.u)).clip(1 / len(self.u)) / 2
        return np.where(z > 0, tail, 1 - tail)


class Coin:
    def __init__(self, c, last=None):
        d = spot(c)
        d = d if last is None else d[d.index <= last]
        iv = pd.read_parquet(DIR / "dvol.parquet")
        self.d = add_iv(d, iv[iv.coin == c])
        s = pd.concat([pd.read_parquet(DIR / "strikes15.parquet"), pd.read_parquet(OLD / "windows.parquet")[["coin", "open", "strike"]]])
        self.g = gaps(self.d, s[s.coin == c])
        self.m = {k: Move(self.d, k) for ks in LEFT.values() for k in ks}

    def at(self, ts, left):
        """Price in index terms and forecast width at each time; empty when anything needed is missing."""
        ts = pd.Series(np.asarray(ts, "int64"))
        x = self.d.reindex(ts.values)
        b = pd.merge_asof(pd.DataFrame({"at": ts}).sort_values("at"), self.g, on="at", tolerance=7200).set_index("at").basis
        x["basis"] = b[~b.index.duplicated()].reindex(ts.values).values
        ok = (x.miss == 0) & x[HAR + ["basis", "close"]].notna().all(axis=1)
        out = pd.DataFrame(dict(px=np.where(ok, x.close * np.exp(-x.basis), np.nan), width=np.nan), index=range(len(ts)))
        if ok.any():
            out.loc[ok.values, "width"] = self.m[left].width(x[ok])
        return out


# Sample

def digest(s):
    return int(hashlib.sha256(s.encode()).hexdigest()[:12], 16)


def events():
    """The pre-registered sample: names, closing times and target distances. Uses no prices."""
    rows = []
    for period, (a, b) in PERIODS.items():
        for day in pd.date_range(a, b):
            code, hours = day.strftime("%y%b%d").upper(), [h for h in range(24) if h != 17]
            pick = [(h, c) for h in hours for c in GRID]
            if period == "final":
                hours = sorted(hours, key=lambda h: digest(f"{code}{h:02d}"))[:9]
                pick = [(h, list(GRID)[digest(f"coin{code}{h:02d}") % 2]) for h in hours]
            for h, c in pick + [(17, c) for c in GRID]:
                t = (day + pd.Timedelta(hours=h)).tz_localize("America/New_York", ambiguous="NaT", nonexistent="NaT")
                if t is not pd.NaT:
                    e = f"KX{c}D-{code}{h:02d}"
                    rows.append(dict(period=period, day=str(day.date()), coin=c, kind="5 PM" if h == 17 else "hourly", event=e, close=int(t.timestamp()),
                                     target=(-1, -.5, .5, 1)[digest("target" + e) % 4]))
    return pd.DataFrame(rows)


def aim(ev, coins):
    """Price level each event's strike should be near, from the first decision time."""
    ev = ev.copy()
    for (c, k), g in ev.groupby(["coin", "kind"]):
        f = coins[c].at(g.close - LEFT[k][0] * 60, LEFT[k][0])
        ev.loc[g.index, "level"] = (f.px * np.exp(g.target.values * f.width)).values
    return ev


def near(event, level, step):
    """Name of the closest strike. The $20 grid used in early July 2026 runs 810, 830, 850."""
    o = 10 if step == 20 else 0
    return f"{event}-T{round((level + .01 - o) / step) * step + o - .01:.2f}"


def topup():
    """Adds early-July ETH events the first download missed because it assumed the wrong $20 grid."""
    m, ev = (pd.read_parquet(DIR / f"{k}.parquet") for k in ("markets", "events"))
    x = ev[~ev.event.isin(m.event) & (ev.coin == "ETH") & (ev.period == "final") & (ev.kind == "hourly")]
    got = client().get("/historical/markets", tickers=",".join(near(r.event, r.level, 20) for r in x.itertuples()), limit=1000)["markets"]
    a = pd.DataFrame([{c: g.get(c) for c in m.columns if c in g} | dict(event=g["event_ticker"]) for g in got]).merge(x, on="event")
    for c in ("floor_strike", "cap_strike", "volume_fp", "settlement_value_dollars", "expiration_value"):
        a[c] = pd.to_numeric(a.get(c)).astype("float64") if c in a else np.nan
        m[c] = pd.to_numeric(m[c]).astype("float64")
    a["off"] = (a.floor_strike - a.level).abs()
    m = pd.concat([m, a[[c for c in m.columns if c in a]]]).drop_duplicates("ticker").sort_values("close")
    m.to_parquet(DIR / "markets.parquet")
    print("added", len(a), "of", len(x), "missing; largest distance", a.off.max())


def fetch_markets():
    api, coins = client(), {c: Coin(c) for c in GRID}
    ev = aim(events(), coins)
    print(len(ev), "events,", int(ev.level.isna().sum()), "without a forecast", flush=True)
    ev = ev.dropna(subset=["level"]).reset_index(drop=True)
    ev.to_parquet(DIR / "events.parquet")
    keep = lambda m, **k: k | {a: m.get(a) for a in "ticker event_ticker open_time close_time strike_type floor_strike cap_strike result expiration_value settlement_value_dollars volume_fp rules_primary".split()}
    path = {"final": "/historical/markets", "recent": "/markets"}
    meta = {}
    # Hourly strikes sit on a fixed grid, so ask for the nearest names directly, 100 at a time.
    for period, g in ev[ev.kind == "hourly"].groupby("period"):
        want = []
        for r in g.itertuples():
            for s in GRID[r.coin]:
                want.append((r.event, near(r.event, r.level, s)))
                if period == "recent" and s == GRID[r.coin][0]:
                    want.append((r.event, f"{r.event.replace('D-', '-', 1)}-B{int(r.level // s) * s + s // 2}"))
        for i in range(0, len(want), 100):
            for m in api.get(path[period], tickers=",".join(t for _, t in want[i:i + 100]), limit=1000)["markets"]:
                meta[m["ticker"]] = keep(m, period=period)
    for r in ev[ev.kind == "5 PM"].itertuples():
        j = api.get(path[r.period], event_ticker=r.event, limit=1000) or {}
        ms = [m for m in j.get("markets", []) if T(m["open_time"][:19]) <= r.close - 240 * 60 and m["strike_type"] == "greater"]
        if ms:
            m = min(ms, key=lambda m: (abs(float(m["floor_strike"]) - r.level), m["ticker"]))
            meta[m["ticker"]] = keep(m, period=r.period)
    m = pd.DataFrame(meta.values())
    m["event"] = m.event_ticker.where(m.event_ticker.str.contains("D-"), m.event_ticker.str.replace("-", "D-", n=1))
    m = m.merge(ev, on=["event", "period"])
    m["off"] = (m.floor_strike.astype(float) - m.level).abs()
    m = m.sort_values("off").drop_duplicates(["event", "strike_type"]).sort_values("close")
    m = m.astype({c: "float64" for c in ("floor_strike", "cap_strike", "volume_fp", "settlement_value_dollars", "expiration_value")}, errors="ignore")
    m.to_parquet(DIR / "markets.parquet")
    print(m.groupby(["period", "coin", "kind", "strike_type"]).size(), flush=True)


def fetch_candles():
    """Resumable: markets that already have a file entry are skipped."""
    api, m, t0, p = client(), pd.read_parquet(DIR / "markets.parquet"), time.time(), DIR / "quotes.parquet"
    if not p.exists():
        rows, live = [], m[m.period == "recent"]
        for (kind, _), x in live.groupby(["kind", (live.close - 1) // 21600]):  # the batch call allows 10,000 candles
            r = api.get("/markets/candlesticks", market_tickers=",".join(x.ticker), start_ts=int(x.close.min()) - (LEFT[kind][0] + 1) * 60, end_ts=int(x.close.max()), period_interval=1)
            rows += [y for k in r["markets"] for y in flat(k["market_ticker"], k["candlesticks"])]
        save(rows)
        print("recent done", len(rows), round(time.time() - t0), "s", flush=True)
    rows = pd.read_parquet(p).values.tolist()
    have, hist = {r[0] for r in rows}, m[m.period == "final"].sample(frac=1, random_state=1)
    for n, r in enumerate(hist[~hist.ticker.isin(have)].itertuples()):
        j = api.get(f"/historical/markets/{r.ticker}/candlesticks", start_ts=r.close - (LEFT[r.kind][0] + 1) * 60, end_ts=r.close, period_interval=1) or {}
        rows += [list(y) for y in flat(r.ticker, j.get("candlesticks"))]
        if n % 100 == 0:
            print(n, "/", len(hist), round(time.time() - t0), "s", flush=True)
            save(rows)
    save(rows)
    print("DONE", flush=True)


def save(rows):
    pd.DataFrame(rows, columns="ticker ts bid ask last volume oi".split()).to_parquet(DIR / "quotes.parquet")


# Test

def panel(coins, m, q):
    """One row per market and decision time with the quote of exactly that minute, the next minute's quote, and the forecast."""
    q, out = q[["ticker", "ts", "bid", "ask"]].drop_duplicates(["ticker", "ts"]), []
    for (c, kind), g in m.groupby(["coin", "kind"]):
        for left in LEFT[kind]:
            x = g.assign(left=left, ts=g.close - left * 60).reset_index(drop=True)
            f = coins[c].at(x.ts, left)
            up = lambda k: coins[c].m[left].above(np.log(k / f.px) / f.width)
            lo = x.floor_strike.astype(float)
            p = np.where(x.strike_type == "greater", up(lo), up(lo - .01) - up(x.cap_strike.astype(float)))
            x["p"] = np.where(f.width.notna(), p, np.nan)
            out.append(x.merge(q, on=["ticker", "ts"], how="left").merge(q.assign(ts=q.ts - 60), on=["ticker", "ts"], how="left", suffixes=("", "_next")))
    x = pd.concat(out, ignore_index=True)
    x["mid"], x["y"] = (x.bid + x.ask) / 2, x.settlement_value_dollars.astype(float)
    x["usable"] = (x.bid > 0) & (x.ask < 1) & (x.ask > x.bid) & (x.ask - x.bid <= .05 + 1e-9) & x.p.notna() & x.y.isin([0, 1])
    return x


def bets(x, thr=THR, late=False, prob="p"):
    """One bet per event: the best side at the first decision time where the rule fires."""
    o = [pd.DataFrame(dict(event=x.event, day=x.day, ts=x.ts, coin=x.coin, kind=x.kind, side=s, price=c.round(4), late=n.round(4), prob=p, win=w)) for s, c, n, p, w in
         (("yes", x.ask, x.ask_next, x[prob], x.y), ("no", 1 - x.bid, 1 - x.bid_next, 1 - x[prob], 1 - x.y))]
    o = pd.concat(o)
    o["ev"] = o.prob - o.price - .07 * o.price * (1 - o.price)
    o = o[(o.ev > thr) & o.price.between(.03, .97)].sort_values(["ts", "ev"], ascending=[True, False]).drop_duplicates("event")
    if late:
        o = o[o.late.between(.01, .99)].assign(price=lambda z: z.late)
    qty = np.floor(STAKE / o.price)
    o["cost"] = qty * o.price + [fee(a, b) for a, b in zip(o.price, qty)]
    o["pnl"] = qty * o.win - o.cost
    return o


def boot(num, den, day, a=.01, n=10000):
    d = pd.DataFrame(dict(a=np.asarray(num, float), b=np.asarray(den, float), g=np.asarray(day))).groupby("g")[["a", "b"]].sum().values
    if len(d) < 5:
        return None, None
    s = d[np.random.default_rng(12).integers(0, len(d), (n, len(d)))].sum(1)
    return tuple(float(v) for v in np.quantile(s[:, 0] / s[:, 1], [a / 2, 1 - a / 2]))


def result(o):
    if not len(o):
        return dict(bets=0)
    lo, hi = boot(o.pnl, o.cost, o.day)
    return dict(bets=len(o), days=int(o.day.nunique()), net=float(o.pnl.sum()), roi=float(o.pnl.sum() / o.cost.sum()), lo=lo, hi=hi,
                won=float(o.win.mean()), price=float(o.price.mean()), forecast=float(o.prob.mean()))


def brier(x, prob="p"):
    m, e = (x.mid - x.y) ** 2, (x[prob] - x.y) ** 2
    lo, hi = boot(m - e, m, x.day)
    return dict(quotes=len(x), events=int(x.event.nunique()), market=float(m.mean()), ours=float(e.mean()), gain=float(1 - e.sum() / m.sum()), lo=lo, hi=hi)


def load():
    coins = {c: Coin(c) for c in GRID}
    return coins, panel(coins, pd.read_parquet(DIR / "markets.parquet"), pd.read_parquet(DIR / "quotes.parquet"))


def check():
    """Data checks. Never compares a price or forecast with an outcome."""
    m = pd.read_parquet(DIR / "markets.parquet")
    v, lo, hi, y = (m[c].astype(float) for c in ("expiration_value", "floor_strike", "cap_strike", "settlement_value_dollars"))
    read = np.where(m.strike_type == "greater", v > lo, (v >= lo) & (v <= hi)).astype(float)
    print("settlements that differ from our reading:", int((read != y).sum()), "of", len(m), "| not 0 or 1:", int((~y.isin([0, 1])).sum()))
    s = pd.concat([pd.read_parquet(DIR / "strikes15.parquet"), pd.read_parquet(OLD / "windows.parquet")[["coin", "open", "strike"]]]).drop_duplicates(["coin", "open"])
    j = m.merge(s[s.strike > 0], left_on=["coin", "close"], right_on=["coin", "open"])
    print("settlement value against the 15-minute strike of the same minute, largest gap in bp:", float((j.expiration_value.astype(float) / j.strike - 1).abs().max() * 1e4), "on", len(j))
    coins, x = load()
    for c, k in coins.items():
        print(c, {a: dict(n=b.n, r2=round(b.r2, 2), rms=round(float(np.sqrt((b.u ** 2).mean())), 2)) for a, b in k.m.items()}, "gap sd bp", round(float(k.g.gap.std() * 1e4), 2))
    print(x.assign(quote=x.bid.notna(), two_sided=(x.bid > 0) & (x.ask < 1), fc=x.p.notna(), spread=x.ask - x.bid)
          .groupby(["period", "coin", "kind", "strike_type", "left"])[["quote", "two_sided", "fc", "usable", "spread"]].agg("mean").assign(n=x.groupby(["period", "coin", "kind", "strike_type", "left"]).size()).round(3).to_string())
    print("events in both periods:", len(set(x.event[x.period == "final"]) & set(x.event[x.period == "recent"])))


def score(x):
    a, r = x[x.usable & (x.strike_type == "greater")], x[x.usable & (x.strike_type == "between")]
    out = dict(accuracy={}, primary={}, late={}, exploratory={})
    for p in PERIODS:
        g = a[a.period == p]
        out["accuracy"][p], out["primary"][p], out["late"][p] = brier(g), result(bets(g)), result(bets(g, late=True))
        for t in (.02, .06):
            out["exploratory"][f"{p}, over {t:.2f}"] = result(bets(g, t))
        for (c, k), h in g.groupby(["coin", "kind"]):
            out["exploratory"][f"{p}, {c} {k}"] = result(bets(h)) | dict(accuracy=brier(h))
    if len(r):
        out["exploratory"]["recent, ranges"] = result(bets(r)) | dict(accuracy=brier(r))
    f, n = a[a.period == "final"], a[a.period == "recent"].copy()
    d = lambda z: np.c_[lg(z.mid.values), lg(z.p.values) - lg(z.mid.values)]
    b = LogisticRegression(C=1.0).fit(d(f), f.y)
    n["blend"] = b.predict_proba(d(n))[:, 1]
    out["exploratory"]["recent, price + model"] = result(bets(n, prob="blend")) | dict(accuracy=brier(n, "blend"), weights=b.coef_[0].tolist())
    q, l, z = out["primary"]["final"], out["late"]["final"], out["primary"]["recent"]
    out["passed"] = bool(q["bets"] >= 100 and q["lo"] > 0 and l.get("roi", -1) > 0 and z.get("roi", -1) > 0)
    return out


def final():
    if REPORT.exists():
        sys.exit("Already scored. New ideas need new data.")
    _, x = load()
    out = dict(ts=time.time(), final=True, plan="docs/experiments/crypto_levels.md") | score(x)
    REPORT.write_text(json.dumps(out, indent=1))
    print(REPORT.read_text())


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    {"spot": lambda: fetch_spot(sys.argv[2]), "dvol": fetch_dvol, "strikes": fetch_strikes, "markets": fetch_markets, "topup": topup, "candles": fetch_candles, "check": check, "final": final}[sys.argv[1]]()
