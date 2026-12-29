"""Daily US gas price markets, under the plan in docs/experiments/economics.md.
python -m kalshiquant.economics lists | fuel | quotes | validate | final"""
import json, sys, time
import httpx, numpy as np, pandas as pd
from scipy.stats import t as student
from sklearn.linear_model import LogisticRegression
from .config import DATA, ROOT
from .fees import fee
from .ingest import flat
from .kalshi import Kalshi, Limiter

DIR, REPORT = DATA / "economics", ROOT / "reports" / "economics.json"
GAS, NY = "KXAAAGASD", "America/New_York"
START, FIT, VAL, FINAL, END = (pd.Timestamp(s) for s in ("2026-03-26", "2026-06-01", "2026-08-16", "2026-09-16", "2026-12-29"))
HOUR, STRIKES, MIN_DAYS, PENALTY, HALF_LIFE, DF = 17, 9, 45, 10.0, 14, 5
THR, STAKE, MAX_SPREAD = .02, 50.0, .10
KEEP = ("ticker event_ticker yes_sub_title result open_time close_time settlement_ts settlement_value_dollars expiration_value "
        "floor_strike cap_strike strike_type volume_fp rules_primary").split()
lg = lambda p: np.log(np.clip(p, .01, .99) / (1 - np.clip(p, .01, .99)))


def client():
    api = Kalshi()
    api.lim = Limiter(.5, .1, .5)  # this topic's share of the common rate limit
    return api


def decision(day, hour=HOUR):
    """17:00 New York time on the day before the AAA value for `day` is published."""
    return int((pd.Timestamp(day) - pd.Timedelta(days=1) + pd.Timedelta(hours=hour)).tz_localize(NY).timestamp())


def fetch_lists():
    api, rows = client(), {}
    for src, path, extra in (("hist", "/historical/markets", {}), ("live", "/markets", {"status": "settled"})):
        for m in api.pages(path, "markets", limit=1000, series_ticker=GAS, **extra):
            rows[m["ticker"]] = {k: m.get(k) for k in KEEP} | {"series": GAS, "src": src}
    m = pd.DataFrame(rows.values())
    for c in ("floor_strike", "cap_strike", "volume_fp", "settlement_value_dollars"):
        m[c] = pd.to_numeric(m[c], errors="coerce")
    m.to_parquet(DIR / "gas_markets.parquet")
    print(len(m), "markets", m.event_ticker.nunique(), "releases")


def fetch_fuel():
    r = httpx.get("https://query1.finance.yahoo.com/v8/finance/chart/UGA", timeout=30, headers={"User-Agent": "research-client"},
                  params=dict(period1=1767225600, period2=1798560000, interval="1d")).raise_for_status().json()["chart"]["result"][0]
    day = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(NY).tz_localize(None).normalize()
    pd.DataFrame(dict(day=day, close=r["indicators"]["quote"][0]["close"])).dropna().to_parquet(DIR / "uga.parquet")
    print(len(day), "closes", day.min(), day.max())


def markets():
    f = DIR / "gas_markets.parquet"
    m = pd.read_parquet(f if f.exists() else DIR / "markets.parquet")
    m = m[m.series == GAS].copy()
    m["day"] = pd.to_datetime(m.event_ticker.str.split("-").str[1], format="%y%b%d")
    m["value"] = pd.to_numeric(m.expiration_value, errors="coerce")
    for c in ("open_time", "close_time", "settlement_ts"):
        m[c] = (pd.to_datetime(m[c], format="ISO8601", utc=True) - pd.Timestamp(0, tz="UTC")) / pd.Timedelta(seconds=1)
    return m[(m.day >= START) & (m.day <= END)].reset_index(drop=True)


def releases(m):
    """One row per AAA value: the number and when Kalshi had settled on it, which proves it was public."""
    g = m.groupby("day").agg(value=("value", "first"), known=("settlement_ts", "max"))
    return g.reindex(pd.date_range(g.index.min(), g.index.max()))


def daily_returns(fuel, days):
    s = fuel.set_index("day").close
    return np.log(s).diff().reindex(pd.date_range(min(s.index.min(), days.min()), days.max())).fillna(0.0)


def features(rel, fuel):
    """Row for day D uses AAA values and closes dated D-1 or earlier. Blank unless every AAA value used was settled by the decision."""
    d, r = rel.value.diff(), daily_returns(fuel, rel.index)
    x = pd.DataFrame(index=rel.index)
    x["d1"], x["d2"], x["d5"] = d.shift(1), d.shift(2).rolling(3).mean(), d.shift(5).rolling(3).mean()
    for n, a, b in (("r1", 1, 1), ("r2", 2, 3), ("r4", 4, 7), ("r8", 8, 14)):
        x[n] = r.shift(a).rolling(b - a + 1).sum().reindex(x.index)
    w = x.index.day_of_week
    x["sun"], x["mon"], x["mid"] = (w == 6) * 1.0, (w == 0) * 1.0, np.isin(w, (1, 2)) * 1.0
    cut = np.array([decision(k) for k in x.index])
    ok = np.ones(len(x), bool)
    for k in range(1, 9):
        ok &= (rel.known.shift(k) <= cut).values
    return x[ok].dropna()


def predict(rel, fuel):
    """Walk-forward mean and scale of the AAA value for each day."""
    x, y, out, err = features(rel, fuel), rel.value.diff(), [], []
    for k in x.index:
        tr = x.index[x.index < k]
        tr = tr[y[tr].notna()]
        if len(tr) < MIN_DAYS:
            continue
        a, b = x.loc[tr], y[tr]
        mu, sd = a.mean(), a.std().replace(0, 1)
        z = ((a - mu) / sd).values
        c = np.linalg.solve(z.T @ z + PENALTY * np.eye(z.shape[1]), z.T @ (b - b.mean()).values)
        fit = z @ c + b.mean()
        e = np.array(err) if len(err) >= 10 else np.r_[(b.values - fit), err]
        w = .5 ** (np.arange(len(e))[::-1] / HALF_LIFE)
        m = float(((x.loc[k] - mu) / sd).values @ c + b.mean())
        out.append((k, rel.value.shift(1)[k] + m, float(np.sqrt((w * e ** 2).sum() / w.sum()))))
        if pd.notna(y[k]):
            err.append(y[k] - m)
    return pd.DataFrame(out, columns=["day", "mean", "scale"]).set_index("day")


def above(mean, scale, strike):
    """P(value > strike). The t is rescaled so its standard deviation equals `scale`."""
    return np.clip(student.sf((strike - mean) / (scale * np.sqrt((DF - 2) / DF)), DF), .01, .99)


def chosen(m, rel):
    m = m[m.day >= FIT].copy()
    m["centre"] = m.day.map(2 * rel.value.shift(1) - rel.value.shift(2))
    m["dist"] = (m.floor_strike - m.centre).abs().round(6)
    m = m.sort_values(["day", "dist", "ticker"])
    return m[m.groupby("day").cumcount() < STRIKES]


def fetch_quotes():
    m, api, f = markets(), client(), DIR / "quotes.parquet"
    m = chosen(m, releases(m))
    old = pd.read_parquet(f) if f.exists() else pd.DataFrame(columns="ticker end_ts bid ask last volume oi".split())
    log = DIR / "quotes.done"
    done = set(log.read_text().split()) if log.exists() else set()
    m = m[~m.ticker.isin(done)]
    jobs = [(d, g.ticker.tolist(), "live") for d, g in m[m.src == "live"].groupby("day")]
    jobs += [(r.day, [r.ticker], "hist") for r in m[m.src == "hist"].sort_values("day", ascending=False).itertuples()]
    print(len(m), "contracts", len(jobs), "requests", flush=True)
    rows = []
    for i, (d, ts, src) in enumerate(jobs, 1):
        q = dict(start_ts=decision(d, HOUR - 3), end_ts=decision(d, HOUR + 1), period_interval=60)
        if src == "live":
            r = api.get("/markets/candlesticks", market_tickers=",".join(ts), **q) or {"markets": []}
            rows += [x for k in r["markets"] for x in flat(k["market_ticker"], k["candlesticks"])]
        else:
            r = api.get(f"/historical/markets/{ts[0]}/candlesticks", **q) or {}
            rows += list(flat(ts[0], r.get("candlesticks")))
        done |= set(ts)
        if i % 50 == 0 or i == len(jobs):
            new = pd.DataFrame(rows, columns=old.columns)
            (new if old.empty else pd.concat([old, new])).drop_duplicates(["ticker", "end_ts"]).to_parquet(f)
            log.write_text("\n".join(sorted(done)))
            print(i, "/", len(jobs), len(rows), "rows", flush=True)
    print("DONE", flush=True)


def at(q, day_of, hour, max_age=3):
    """Last hourly quote that ended by the given hour on the day before the release."""
    q = q.assign(cut=q.ticker.map(day_of).map(lambda d: decision(d, hour)))
    q = q[(q.end_ts <= q.cut) & (q.end_ts > q.cut - max_age * 3600)]
    return q.sort_values("end_ts").drop_duplicates("ticker", keep="last").set_index("ticker")


def load(until=END):
    """Usable strikes with quotes and forecasts, for releases up to `until`."""
    m, fuel = markets(), pd.read_parquet(DIR / "uga.parquet")
    m = m[m.day <= until]
    rel, q = releases(m), pd.read_parquet(DIR / "quotes.parquet")
    m, p = chosen(m, rel), predict(rel, fuel)
    q = q[q.ticker.isin(m.ticker)]
    day = m.set_index("ticker").day
    now, late = at(q, day, HOUR), at(q, day, HOUR + 1)
    m = m.join(now[["end_ts", "bid", "ask"]], on="ticker").join(late[["bid", "ask"]].add_suffix("_late"), on="ticker").join(p, on="day")
    m["mid"], m["spread"], m["y"] = (m.bid + m.ask) / 2, m.ask - m.bid, m.settlement_value_dollars
    ok = (m.bid > 0) & (m.ask < 1) & (m.spread > 0) & (m.spread <= MAX_SPREAD + 1e-9) & m["mean"].notna() & (m.open_time < m.day.map(decision)) & m.y.isin([0, 1])
    m["model"] = above(m["mean"], m.scale, m.floor_strike)
    m["week"] = m.day.dt.to_period("W").astype(str)
    return m[ok].reset_index(drop=True)


def blend(tr, te, cols=("mid", "model")):
    X = lambda d: np.column_stack([lg(d[c]) for c in cols])
    w = 1 / tr.groupby("day").ticker.transform("size")
    f = LogisticRegression(C=1e6, max_iter=1000).fit(X(tr), tr.y.astype(int), sample_weight=w)
    return f.predict_proba(X(te))[:, 1], [float(f.intercept_[0]), *map(float, f.coef_[0])]


def bets(d, prob):
    o = pd.concat([d.assign(side=s, price=a, prob=p, win=w, late=l) for s, a, p, w, l in
                   (("yes", d.ask, prob, d.y, d.ask_late), ("no", 1 - d.bid, 1 - prob, 1 - d.y, 1 - d.bid_late))])
    qty = np.floor(STAKE / o.price)
    o["cost"] = qty * o.price + [fee(a, b) for a, b in zip(o.price, qty)]
    o["ev"] = o.prob - o.cost / qty
    o["pnl"] = qty * o.win - o.cost
    o = o[(o.ev > THR) & o.price.between(.05, .95)].copy()
    o.loc[~o.late.between(.01, .99), "late"] = np.nan
    ql = np.floor(STAKE / o.late)
    o["cost_late"] = ql * o.late + [fee(a, b) if b == b else np.nan for a, b in zip(o.late, ql)]
    o["pnl_late"] = ql * o.win - o.cost_late
    return o


def ratio(num, den, unit, level=.99, n=20000):
    """Ratio of sums with an interval from resampling whole units."""
    d = pd.DataFrame(dict(a=np.asarray(num), b=np.asarray(den), u=np.asarray(unit))).groupby("u")[["a", "b"]].sum().values
    if len(d) < 5:
        return [float(d[:, 0].sum() / d[:, 1].sum()) if len(d) else None, None, None]
    i = np.random.default_rng(7).integers(0, len(d), (n, len(d)))
    s = d[i].sum(1)
    lo, hi = np.quantile(s[:, 0] / s[:, 1], [(1 - level) / 2, (1 + level) / 2])
    return [float(d[:, 0].sum() / d[:, 1].sum()), float(lo), float(hi)]


def trades(d, p, best=False):
    o = bets(d, p)
    if best:
        o = o.sort_values("ev", ascending=False).drop_duplicates("day")
    if o.empty:
        return dict(n=0, releases=0)
    l = o.dropna(subset=["pnl_late"])
    return dict(n=len(o), releases=int(o.day.nunique()), weeks=int(o.week.nunique()), net=float(o.pnl.sum()), staked=float(o.cost.sum()),
                by_release=ratio(o.pnl, o.cost, o.day), by_week=ratio(o.pnl, o.cost, o.week), late_n=len(l),
                late=float(l.pnl_late.sum() / l.cost_late.sum()) if len(l) else None)


def score(tr, te):
    p, coef = blend(tr, te)
    c, _ = blend(tr, te, ("mid",))
    em = (te.mid - te.y) ** 2
    out = dict(fit_releases=int(tr.day.nunique()), releases=int(te.day.nunique()), strikes=len(te), coef=coef, market_brier=float(em.mean()),
               median_spread=float(te.spread.median()))
    for name, q in (("price + forecast", p), ("forecast alone", te.model.values), ("recalibrated price", c)):
        out[name] = dict(gain=ratio(em - (q - te.y) ** 2, em, te.day), trades=trades(te, q), best_strike=trades(te, q, True))
    t = out["price + forecast"]["trades"]
    out["passed"] = bool(t["n"] >= 100 and t["releases"] >= 50 and min(t["by_release"][1] or -1, t["by_week"][1] or -1) > 0 and (t["late"] or -1) > 0)
    return out


def validate():
    d = load(FINAL - pd.Timedelta(days=1))
    out = score(d[d.day < VAL], d[d.day >= VAL])
    (DIR / "validation.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def final():
    if REPORT.exists():
        sys.exit("Already scored. New ideas need new data.")
    d = load()
    out = dict(ts=time.time(), final=True) | score(d[d.day < FINAL], d[d.day >= FINAL])
    REPORT.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    {"lists": fetch_lists, "fuel": fetch_fuel, "quotes": fetch_quotes, "validate": validate, "final": final}[sys.argv[1]]()
