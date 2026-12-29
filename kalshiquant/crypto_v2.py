"""Version 2 of the 15-minute BTC and ETH formula, under the plan in docs/experiments/crypto_v2.md. Forecasts only, never trades.
python -m kalshiquant.crypto_v2 data | bitstamp | diagnose | compare [names] | confirm | freeze

Live use beside the frozen version 1: live(feed, minute, mid) takes a crypto_live.Feed."""
import json, sys, time
import httpx, numpy as np, pandas as pd
from lightgbm import LGBMClassifier
from scipy.optimize import minimize
from scipy.stats import norm, t as student
from sklearn.linear_model import LinearRegression, LogisticRegression
from .config import DATA, ROOT

DIR, REPORT = DATA / "crypto_v2", ROOT / "reports" / "crypto_v2.json"
RESULTS, CONFIRMED = DIR / "variants.jsonl", DIR / "confirmation.json"
T = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp())
START, REAL, DEV, CONF, CUT = T("2025-07-08"), T("2026-06-28"), T("2026-08-01"), T("2026-12-06"), T("2026-12-16")  # nothing after CUT is ever read
MINUTES, COINS, BP = (2, 5, 8, 11, 13), ("BTC", "ETH"), 1e-4
FOLDS = [DEV, T("2026-09-01"), T("2026-10-01"), T("2026-11-01"), T("2026-12-01"), CONF]
other = {"BTC": "ETH", "ETH": "BTC"}
lg = lambda p: np.log(p / (1 - p))
clip = lambda p: np.clip(p, .003, .997)


# Data

def fetch_data():
    """Own copies, cut before the reserved windows. The filter runs inside the file reader, so later outcomes are never loaded."""
    f = [("t", "<", CUT)]
    for c in COINS:
        a = [pd.read_parquet(DATA / d / f"spot_{c}.parquet", filters=f) for d in ("crypto_levels", "crypto")]
        d = pd.concat(a).drop_duplicates("t", keep="last").sort_values("t")
        d.to_parquet(DIR / f"spot_{c}.parquet")
        print(c, len(d), "minutes, missing", (d.t.max() - d.t.min()) // 60 + 1 - len(d))
    s = pd.read_parquet(DATA / "crypto_levels" / "strikes15.parquet", filters=[("open", "<=", CUT)])
    w = pd.read_parquet(DATA / "crypto" / "windows.parquet", filters=[("close", "<=", CUT)])
    w = w[w.close - w.open == 900]
    s = pd.concat([s, w[["coin", "open", "strike"]]]).drop_duplicates(["coin", "open"], keep="last")
    s = s[s.strike > 0].sort_values(["coin", "open"])
    nxt = s.assign(open=s.open - 900).rename(columns={"strike": "end"})
    s = s.merge(nxt, on=["coin", "open"], how="left").merge(w[["coin", "open", "ticker", "y"]], on=["coin", "open"], how="left")
    y = (s.end >= s.strike).astype(float).where(s.end.notna())
    both = s.y.notna() & y.notna()
    print("windows", len(s), "| result from the next strike agrees with Kalshi's on", int((y == s.y)[both].sum()), "of", int(both.sum()))
    s["y"] = s.y.fillna(y)
    s.to_parquet(DIR / "windows.parquet")
    q = pd.read_parquet(DATA / "crypto" / "quotes.parquet", columns=["ticker", "ts", "bid", "ask"], filters=[("ts", "<=", CUT)])
    q.to_parquet(DIR / "quotes.parquet")


def fetch_bitstamp():
    http = httpx.Client(timeout=20)
    for c in COINS:
        rows = []
        for a in range(REAL - 86400, CUT, 60000):
            for i in range(8):
                r = http.get(f"https://www.bitstamp.net/api/v2/ohlc/{c.lower()}usd/", params=dict(step=60, limit=1000, start=a))
                if r.status_code == 200:
                    break
                time.sleep(2 + i)
            r.raise_for_status()
            rows += [{k: float(v) for k, v in x.items()} for x in r.json()["data"]["ohlc"]]
            time.sleep(.4)
        d = pd.DataFrame(rows).rename(columns={"timestamp": "t"}).astype({"t": int}).drop_duplicates("t").sort_values("t")
        d = d[d.t < CUT]
        d.to_parquet(DIR / f"bitstamp_{c}.parquet")
        print(c, len(d), "Bitstamp minutes, missing", (d.t.max() - d.t.min()) // 60 + 1 - len(d))


# Inputs. The same functions serve the backtest and the live forecast.

TOD, HAR = ["s1", "c1", "s2", "c2", "s3", "c3", "wkend"], ["v15", "v60", "v360", "v1440"]
RANGE, FAST, LEAD = ["p5", "p15", "p60", "p360", "p1440"], ["v5", "jump"], ["o_v15", "o_v60"]
LAGS, HALF = 30, (1, 4, 8)  # the live feed keeps at least 30 past strikes


def minutes(bars):
    """Bars (t = start of the minute) to inputs indexed by the time each minute ended, so a row holds only what was known then."""
    d = bars.set_index(bars.t.astype(int) + 60).sort_index()
    d = d.reindex(range(int(d.index.min()), int(d.index.max()) + 1, 60))
    d["miss"] = d.close.isna().rolling(1440, min_periods=1).sum()
    d.loc[d.index[:1440], "miss"] = 1440  # a full day of history is needed
    d["lavg"] = np.log(d[["open", "high", "low", "close"]].mean(axis=1))
    r = np.log(d.close.ffill()).diff().fillna(0)
    r2, hl = r ** 2, (np.log(d.high / d.low) ** 2 / (4 * np.log(2))).fillna(0)
    for n in (5, 15, 60, 360, 1440):
        d[f"v{n}"], d[f"p{n}"] = np.log(r2.rolling(n).mean().clip(lower=0) + 1e-10), np.log(hl.rolling(n).mean().clip(lower=0) + 1e-10)
    d["jump"] = np.log(r2.rolling(15).max() + 1e-10) - d.v60
    for n in (1, 5, 15):
        d[f"m{n}"] = r.rolling(n).sum()
    h = (d.index % 86400) / 86400 * 2 * np.pi
    for k in (1, 2, 3):
        d[f"s{k}"], d[f"c{k}"] = np.sin(k * h), np.cos(k * h)
    end = (d.index // 86400 + 3) % 7 >= 5  # day 0 was a Thursday
    d["wkend"], d["cell"] = end.astype(float), (d.index % 86400) // 900 + 96 * end
    d["r2"], d["lpx"] = r2, np.log(d.close)
    return d


def gaps(d, strikes):
    """Weighted averages of the recent gap between the exchange's average and the strike, by window open. Known at the open."""
    g = np.log(strikes)
    g = d.lavg.reindex(g.index) - g
    g = g.reindex(range(int(g.index.min()), int(g.index.max()) + 1, 900))
    lag = np.array([g.shift(i).values for i in range(LAGS)])
    ok = ~np.isnan(lag)
    w = {h: .5 ** (np.arange(LAGS) / h) for h in HALF}
    with np.errstate(invalid="ignore", divide="ignore"):
        return pd.DataFrame({f"g{h}": (np.where(ok, lag, 0) * w[h][:, None]).sum(0) / (ok * w[h][:, None]).sum(0) for h in HALF}, index=g.index)


def rows(coin, w, tab, stamp=None):
    """One row per forecast. w: ticker-level frame with open, strike, ts. Any missing minute in either coin's past day drops the row."""
    d, o = tab[coin], tab[other[coin]]
    x = w.join(gaps(d, w.drop_duplicates("open").set_index("open").strike.sort_index()), on="open")
    x = x.merge(d.drop(columns=["t", "open", "high", "low", "close", "volume"]), left_on="ts", right_index=True).merge(o[["miss", "v15", "v60", "m1", "m5", "m15"]].add_prefix("o_"), left_on="ts", right_index=True)
    x = x[(x.miss == 0) & (x.o_miss == 0) & x.g4.notna() & x.lpx.notna()]
    x["coin"], x["tau"], x["ld"], x["avgpull"] = coin, x.open + 900 - x.ts, x.lpx - np.log(x.strike), x.lavg - x.lpx
    x["k"] = 15 - x.tau // 60
    if stamp is not None:
        s = stamp[coin]
        x = x.join(gaps(s, w.drop_duplicates("open").set_index("open").strike.sort_index()).g4.rename("sg4"), on="open").join(s.lpx.rename("slpx"), on="ts")
        x["second"] = ((x.slpx - x.sg4) - (x.lpx - x.g4)).fillna(0)
    return x.reset_index(drop=True)


def load(stamp=False):
    tab = {c: minutes(pd.read_parquet(DIR / f"spot_{c}.parquet", filters=[("t", "<", CUT)])) for c in COINS}
    st = {c: minutes(pd.read_parquet(DIR / f"bitstamp_{c}.parquet", filters=[("t", "<", CUT)])) for c in COINS} if stamp else None
    w, out = pd.read_parquet(DIR / "windows.parquet", filters=[("open", "<", CUT)]), []
    for c in COINS:
        a = w[w.coin == c].drop(columns="coin")
        out.append(rows(c, pd.concat([a.assign(ts=a.open + 60 * k) for k in MINUTES]), tab, st))
    x = pd.concat(out, ignore_index=True)
    return tab, x[x.y.notna() & x.end.notna()].reset_index(drop=True)


# Model

def spec(**k):
    return dict(vol=HAR + TOD, cells=False, left=False, noise=False, link="logit", extra=[], gap=False, days=None, constant=True, trees=False) | k


def fit_vol(d, coin, o, s, lo, hi, h):
    """Log-linear regression for the average squared one-minute return over the next h minutes (HAR, Corsi 2009)."""
    ok = (d.index >= lo) & (d.index <= hi - h * 60) & (d.miss == 0)
    if any(c in LEAD for c in s["vol"]):
        d = d.join(o[["v15", "v60", "miss"]].add_prefix("o_"))
        ok &= d.o_miss == 0
    f = d.r2.rolling(h).mean().shift(-h)
    t = d.assign(f=np.log(f.clip(lower=0) + 1e-10))[ok & f.notna() & (d.miss.shift(-h) == 0)]
    X, y, cell, cells = t[s["vol"]].values, t.f.values, t.cell.values.astype(int), np.zeros(192)
    for _ in range(3 if s["cells"] else 1):
        m = LinearRegression().fit(X, y - cells[cell])
        if s["cells"]:
            e = y - m.predict(X)
            cells = np.bincount(cell, e, 192) / np.maximum(np.bincount(cell, minlength=192), 1)
    e = y - m.predict(X) - cells[cell]
    return dict(b=[float(m.intercept_)] + m.coef_.tolist(), smear=float(np.log(np.mean(np.exp(e)))), cells=cells.tolist() if s["cells"] else None)


def sigma(x, s, p):
    """Volatility per square-root second for rows of one coin."""
    out = np.zeros(len(x))
    for k in np.unique(x.k):
        m, v = (x.k == k).values, p["vol"][str(near(k)) if s["left"] else "all"]
        a = v["b"][0] + x.loc[m, s["vol"]].values @ np.array(v["b"][1:]) + v["smear"]
        out[m] = np.exp((a + (np.array(v["cells"])[x.cell[m].astype(int)] if v["cells"] else 0)) / 2) / np.sqrt(60)
    return out


near = lambda k: min(MINUTES, key=lambda a: abs(a - k))
SCALED = {"m1": 60, "m5": 300, "m15": 900, "o_m1": 60, "o_m5": 300, "o_m15": 900}


def design(x, s, p, sig, noise):
    b = x[["g1", "g4", "g8"]].values @ np.array(p["gap"][1:]) + p["gap"][0]
    den = np.sqrt(sig ** 2 * (x.tau - 40) + noise ** 2).values
    z = ((x.ld - b) / den).values
    e = [np.clip(x[c].values / ((sig * np.sqrt(SCALED[c])) if c in SCALED else den), -4, 4) for c in s["extra"]]
    return np.clip(z, -4, 4) if s["link"] == "logit" else z, np.array(e).T.reshape(len(x), len(e))


def tcdf(z, e, q, k):
    """Student t with one shape for all minutes: q = [log(dof - 2), log scale, shift, extras...]."""
    n = 2 + np.exp(q[0])
    return student.cdf((z + q[2] + e @ q[3:]) * np.exp(q[1]) * np.sqrt(n / (n - 2)), n)


def fit(tab, x, s, hi):
    """Everything from data that ended by `hi`."""
    lo, out = hi - s["days"] * 86400 if s["days"] else START, {}
    for c in COINS:
        t = x[(x.coin == c) & (x.open + 900 <= hi) & (x.open >= max(lo, REAL))].reset_index(drop=True)
        p = dict(vol={str(k): fit_vol(tab[c], c, tab[other[c]], s, lo, hi, 15 - k if s["left"] else 15) for k in (MINUTES if s["left"] else [0])})
        if not s["left"]:
            p["vol"] = {"all": p["vol"]["0"]}
        p["gap"] = [0.0, 0.0, 1.0, 0.0]
        if s["gap"]:
            one = t[t.k == MINUTES[0]]
            target = tab[c].lavg.reindex(one.open + 900).values - np.log(one.end.values)
            ok = ~np.isnan(target)
            m = LinearRegression().fit(one.loc[ok, ["g1", "g4", "g8"]], target[ok])
            p["gap"] = [float(m.intercept_)] + m.coef_.tolist()
        sig, best = sigma(t, s, p), None
        for n in (np.arange(0, 6.1, .5) * BP if s["noise"] else [0.0]):
            z, e = design(t, s, p, sig, n)
            if s["link"] == "logit":
                f, loss = {}, 0
                for k in MINUTES:
                    i = (t.k == k).values
                    D = np.c_[z[i], z[i] ** 3 / 10, e[i]]
                    m = LogisticRegression(alpha=1.0, fit_intercept=s["constant"]).fit(D, t.y[i])
                    f[str(k)], loss = [float(np.ravel(m.intercept_)[0])] + m.coef_[0].tolist(), loss + ll(t.y[i], m.predict_proba(D)[:, 1]).sum()
            else:
                m = minimize(lambda q: ll(t.y.values, tcdf(z, e, q, None)).mean(), [1.5, 0, 0] + [0] * e.shape[1], method="L-BFGS-B", bounds=[(-2, 5), (-1, 1), (-1, 1)] + [(-1, 1)] * e.shape[1])
                f, loss = m.x.tolist(), m.fun * len(t)
            if best is None or loss < best:
                best, p["link"], p["noise"] = loss, f, float(n)
        out[c] = p
    return out


def predict(x, s, params):
    """Chance of UP for every row, from saved numbers only."""
    r = pd.Series(np.nan, x.index)
    for c in COINS:
        a, p = x[x.coin == c], params[c]
        if not len(a):
            continue
        z, e = design(a, s, p, sigma(a, s, p), p["noise"])
        if s["link"] == "t":
            r[a.index] = tcdf(z, e, np.array(p["link"]), None)
        else:
            b = np.array([p["link"][str(near(k))] for k in a.k])
            r[a.index] = 1 / (1 + np.exp(-(b[:, 0] + (np.c_[z, z ** 3 / 10, e] * b[:, 1:]).sum(1))))
    return r


# Scoring

def ll(y, p):
    p = clip(p)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def walk(tab, x, s):
    """Development forecasts: each month uses fits from earlier days only."""
    out = pd.Series(np.nan, x.index)
    for a, b in zip(FOLDS, FOLDS[1:]):
        te = x[(x.open >= a) & (x.open + 900 <= b)]
        params = fit(tab, x, s, a)
        out[te.index] = predict(te, s, params)
        if s["trees"]:
            tr = x[x.open + 900 <= a]
            m = LGBMClassifier(n_estimators=150, learning_rate=.03, num_leaves=8, min_child_samples=500, n_jobs=3, verbose=-1, random_state=11, monotone_constraints=[1] + [0] * 11)
            m.fit(tree_inputs(tr, s, params), tr.y)
            q = lg(clip(out[te.index].values)) / 2 + lg(clip(m.predict_proba(tree_inputs(te, s, params))[:, 1])) / 2
            out[te.index] = 1 / (1 + np.exp(-q))
    return out


def tree_inputs(x, s, params):
    out = []
    for c, g in x.groupby("coin"):
        sig = sigma(g, s, params[c])
        z = design(g, s | dict(extra=["m1", "m5", "m15", "avgpull"]), params[c], sig, params[c]["noise"])
        out.append(pd.DataFrame(np.c_[z[0], z[1], g.k, np.log(sig), g.v5 - g.v60, g.v15 - g.v360, g.jump, g.cell % 96, g.wkend], g.index))
    return pd.concat(out).loc[x.index].values


def draws(diff, ts, n=5000, seed=11):
    """Resampled means of each column of diff, whole six-hour blocks at a time."""
    g = pd.DataFrame(diff).assign(n=1.0).groupby(np.asarray(ts) // 21600).sum().values
    s = g[np.random.default_rng(seed).integers(0, len(g), (n, len(g)))].sum(1)
    return s[:, :-1] / s[:, -1:]


def better(x, new, old):
    """Gain in log loss of new over old, as a share of old, with a 95% range. Positive is better."""
    a, b = ll(x.y, new), ll(x.y, old)
    q = np.quantile(draws((b - a).values, x.ts), [.025, .975]) / b.mean()
    return float((b - a).mean() / b.mean()), float(q[0]), float(q[1])


def calibration(x, p):
    m = LogisticRegression(alpha=1e-6).fit(lg(clip(p)).values[:, None], x.y)
    return float(m.coef_[0][0]), float(m.intercept_[0])


SPECS = {
    "0 old": spec(days=23),
    "1 all history": spec(),
    "2 gap error": spec(noise=True),
    "3 student t": spec(link="t"),
    "4 high-low vol": spec(vol=HAR + RANGE + TOD),
    "5 quarter-hour vol": spec(vol=HAR, cells=True),
    "6 fast vol": spec(vol=HAR + FAST + TOD),
    "7 time left": spec(left=True),
    "8 other coin": spec(vol=HAR + TOD + LEAD, extra=["o_m1", "o_m5"]),
    "9 momentum": spec(extra=["m1", "m5", "m15"]),
    "10 fitted gap": spec(gap=True, extra=["avgpull"]),
    "11 bitstamp": spec(extra=["second"]),
    "12 winners together": spec(vol=HAR + RANGE + FAST + TOD),
    "13 with trees": spec(vol=HAR + RANGE + FAST + TOD, trees=True),
    "14 no direction": spec(vol=HAR + RANGE + FAST + TOD, constant=False),
    "15 no direction, quarter-hour": spec(vol=HAR + RANGE + FAST, cells=True, constant=False),
    "16 number 15 without fast vol": spec(vol=HAR + RANGE, cells=True, constant=False),
}


def score(x, p):
    return dict(n=len(x), windows=int(x.drop_duplicates(["coin", "open"]).shape[0]), logloss=float(ll(x.y, p).mean()), brier=float(((p - x.y) ** 2).mean()),
                **dict(zip(("slope", "intercept"), calibration(x, p))))


def compare(names):
    tab, x = load(stamp=(DIR / "bitstamp_ETH.parquet").exists())
    dev = (x.open >= DEV) & (x.open + 900 <= CONF)
    f = DIR / "dev_forecasts.parquet"
    P = pd.read_parquet(f) if f.exists() else pd.DataFrame(index=x.index)
    for n in names:
        t0 = time.time()
        P[n] = walk(tab, x, SPECS[n])
        r = dict(ts=time.time(), name=n, spec=SPECS[n], **score(x[dev], P[n][dev]))
        for ref in ("0 old", "1 all history"):
            if ref in P and ref != n:
                r["over " + ref] = better(x[dev], P[n][dev], P[ref][dev])
        with RESULTS.open("a") as g:
            g.write(json.dumps(r) + "\n")
        show = "  ".join(f"{k} {v[0]:+.2%} [{v[1]:+.2%},{v[2]:+.2%}]" for k, v in r.items() if k.startswith("over"))
        print(f"{n:20s} ll={r['logloss']:.5f} brier={r['brier']:.5f} slope={r['slope']:.3f} int={r['intercept']:+.3f}  {show}  ({time.time() - t0:.0f}s)", flush=True)
        P.to_parquet(f)


def diagnose(name="0 old"):
    tab, x = load()
    s = SPECS[name]
    base = fit(tab, x, SPECS["1 all history"], DEV)
    x["p"] = walk(tab, x, s)
    x = x[x.p.notna()].copy()
    x["sig"] = pd.concat([pd.Series(sigma(g, SPECS["1 all history"], base[c]), g.index) for c, g in x.groupby("coin")])
    x["z"] = ((x.ld - x.g4) / (x.sig * np.sqrt(x.tau - 40))).abs()
    x["hour"], x["vol"] = x.ts % 86400 // 7200 * 2, x.groupby("coin").sig.transform(lambda v: pd.qcut(v, 5, labels=False))
    x["dist"], x["bin"] = pd.cut(x.z, [0, .25, .5, 1, 1.5, 2, 3, 99]), pd.cut(x.p, np.arange(0, 1.01, .1))
    x["month"] = pd.to_datetime(x.ts, unit="s").dt.month
    for by in ("coin", "month", "k", "hour", "vol", "dist"):
        print("\n", by)
        for v, g in x.groupby(by, observed=True):
            fav = np.where(g.p >= .5, g.p, 1 - g.p), np.where(g.p >= .5, g.y, 1 - g.y)
            print(f"  {str(v):12s} n={len(g):6d} ll={ll(g.y, g.p).mean():.4f} slope={calibration(g, g.p)[0]:.3f} favourite said {fav[0].mean():.3f} won {fav[1].mean():.3f}")
    print("\n", x.groupby("bin", observed=True).agg(n=("y", "size"), said=("p", "mean"), won=("y", "mean")).round(4))


# Confirmation, freeze and live use

CHOICE, OLD = "14 no direction", "0 old"


def quoted(x):
    """Rows with a usable Kalshi quote at the same minute, with its midpoint."""
    q = pd.read_parquet(DIR / "quotes.parquet", filters=[("ts", "<=", CUT)])
    m = x[["ticker", "ts"]].merge(q, on=["ticker", "ts"], how="left")
    ok = (m.bid > 0) & (m.ask < 1) & (m.ask > m.bid) & (m.ask - m.bid <= .05 + 1e-9)
    return pd.Series(((m.bid + m.ask) / 2).where(ok).values, x.index)


def fit_blend(x, p, mid):
    """Kalshi's price plus the formula, one fit per coin and minute, in the same form as version 1."""
    out = {}
    for c in COINS:
        for k in MINUTES:
            i = (x.coin == c) & (x.k == k) & mid.notna() & p.notna()
            a = lg(clip(mid[i]))
            m = LogisticRegression(alpha=1.0).fit(np.c_[a, lg(clip(p[i])) - a], x.y[i])
            out[f"{c}|{k}"] = [float(m.intercept_[0])] + m.coef_[0].tolist()
    return out


def blend(coin, k, p, mid, fits):
    b, a = fits[f"{coin}|{near(k)}"], lg(clip(mid))
    return 1 / (1 + np.exp(-(b[0] + b[1] * a + b[2] * (lg(clip(p)) - a))))


def confirm():
    if CONFIRMED.exists():
        sys.exit("Already scored. New ideas need new data.")
    tab, x = load()
    te = x[x.open >= CONF]
    new, old = (predict(te, SPECS[n], fit(tab, x, SPECS[n], CONF)) for n in (CHOICE, OLD))
    mid, dev = quoted(x), walk(tab, x, SPECS[CHOICE])  # dev holds only forecasts made with earlier data
    both = blend_rows(te, new, mid[te.index], fit_blend(x[x.open < CONF], dev[x.open < CONF], mid[x.open < CONF]))
    out = dict(ts=time.time(), choice=CHOICE, all=dict(old=score(te, old), new=score(te, new), new_over_old=better(te, new, old)))
    q = te[mid[te.index].notna()]
    m = {"kalshi": mid[q.index], "old": old[q.index], "new": new[q.index], "blend": both[q.index]}
    out["quoted"] = {k: score(q, v) for k, v in m.items()} | {f"{k}_over_kalshi": better(q, m[k], m["kalshi"]) for k in ("old", "new", "blend")}
    for c in COINS:
        a = te[te.coin == c]
        b = q[q.coin == c]
        out[c] = dict(new_over_old=better(a, new[a.index], old[a.index]), **{f"{k}_over_kalshi": better(b, m[k][b.index], m["kalshi"][b.index]) for k in ("old", "new", "blend")})
    e = lambda p: ((p - q.y) ** 2)
    base = e(m["kalshi"])
    out["brier_over_kalshi"] = {k: [float((base - e(m[k])).mean() / base.mean()), *(np.quantile(draws((base - e(m[k])).values, q.ts), [.025, .975]) / base.mean()).tolist()] for k in ("old", "new", "blend")}
    out["confirmed"] = out["all"]["new_over_old"][1] > 0
    CONFIRMED.write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


def blend_rows(x, p, mid, fits):
    return pd.Series([blend(c, k, a, b, fits) if b == b else np.nan for c, k, a, b in zip(x.coin, x.k, p, mid)], x.index)


def freeze():
    if REPORT.exists():
        sys.exit("Already frozen.")
    res, (tab, x), s = json.loads(CONFIRMED.read_text()), load(), SPECS[CHOICE]
    p = walk(tab, x, s)
    late = x[x.open >= CONF]
    p[late.index] = predict(late, s, fit(tab, x, s, CONF))
    REPORT.write_text(json.dumps(dict(ts=time.time(), trained_to=CUT, name=CHOICE, spec=s, coins=fit(tab, x, s, CUT),
                                      blend=fit_blend(x, p, quoted(x)), confirmation=res), indent=1))


def live(feed, minute, mid=None, frozen=None):
    """Version 2 beside version 1: takes the same crypto_live.Feed and minute mark as Feed.row.
    Returns {"formula v2": chance of UP, "price + formula v2": the blend, when a midpoint is given}, or None if any minute of the past day is missing."""
    z, w = frozen or json.loads(REPORT.read_text()), feed.cur
    k = (minute - w["open"]) // 60
    b = pd.DataFrame([v for t, v in feed.bars.items() if t + 60 <= minute], columns="t low high open close volume".split()).astype(float)
    past = {o: v for o, v in feed.strikes.items() if o <= w["open"] and v > 0} | {w["open"]: w["strike"]}
    if not 1 <= k <= 13 or len(b) < 1441:
        return None
    d = minutes(b)
    if d.index[-1] != minute or d.miss.iloc[-1] > 0:
        return None
    a = pd.DataFrame(dict(open=list(past), strike=list(past.values()), ts=minute))
    # Version 2 needs nothing from the other coin, so its own table fills that place.
    x = rows(feed.coin, a, {feed.coin: d, other[feed.coin]: d})
    x = x[x.open == w["open"]].reset_index(drop=True)
    if len(x) != 1:
        return None
    p = float(predict(x, z["spec"], z["coins"])[0])
    return {"formula v2": p} | ({"price + formula v2": float(blend(feed.coin, k, p, mid, z["blend"]))} if mid is not None else {})


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    a = sys.argv[1:]
    {"data": fetch_data, "bitstamp": fetch_bitstamp, "diagnose": lambda: diagnose(*a[1:]), "compare": lambda: compare(a[1:] or list(SPECS)),
     "confirm": confirm, "freeze": freeze}[a[0]]()
