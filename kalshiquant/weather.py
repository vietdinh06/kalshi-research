"""Daily high-temperature markets against the National Blend of Models, under the plan in docs/EXPERIMENT_LOG.md.
python -m kalshiquant.weather fetch markets|highs|nbm|quotes | validate | final"""
import calendar, datetime as dt, hashlib, json, re, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
import httpx, numpy as np, pandas as pd
from scipy.stats import norm
from sklearn.linear_model import LogisticRegression, Ridge
from .config import DATA, ROOT
from .fees import fee
from .ingest import flat, num
from .kalshi import Kalshi
from .luck import luck
warnings.filterwarnings("ignore")

DIR, REPORT = DATA / "weather", ROOT / "reports" / "weather.json"
# Kalshi series suffix -> (station in the settlement report, hours local standard time is behind UTC)
CITY = dict(NY=("NYC", 5), CHI=("MDW", 6), AUS=("AUS", 6), MIA=("MIA", 5), DEN=("DEN", 7), LAX=("LAX", 8), PHIL=("PHL", 5),
            TSFO=("SFO", 8), TSEA=("SEA", 8), TPHX=("PHX", 7), THOU=("HOU", 6), TDC=("DCA", 5), TDAL=("DFW", 6), TBOS=("BOS", 5),
            TATL=("ATL", 5), TLV=("LAS", 8), TMIN=("MSP", 6), TNOLA=("MSY", 6), TOKC=("OKC", 6), TSATX=("SAT", 6))
D = dt.date.fromisoformat
HIST, FIT, SPLIT, FINAL, END, LIVE = map(D, ("2025-06-01", "2026-02-11", "2026-07-01", "2026-10-01", "2026-12-28", "2026-11-13"))
# decision name -> (hour UTC relative to 00:00 UTC of the market day, NBM run hour, run is on the day before)
WHEN = {"evening": (-3, 18, True), "morning": (15, 12, False)}
KINDS, THR, STAKE = ("recalibrated price", "model alone", "price + model"), (.02, .04), 50.0
PRIMARY = ("evening", "price + model", .02)
NBM = "https://noaa-nbm-grib2-pds.s3.amazonaws.com/"
lg = lambda p: np.log(np.clip(p, .003, .997) / (1 - np.clip(p, .003, .997)))
utc = lambda d, h=0: calendar.timegm(d.timetuple()) + int(h * 3600)
days = lambda a, b: [a + dt.timedelta(i) for i in range((b - a).days + 1)]


def day_bounds(day, series):
    """The climate report runs midnight to midnight in local standard time all year, so 1 a.m. to 1 a.m. in summer."""
    off = CITY[series.removeprefix("KXHIGH")][1]
    return utc(day, off), utc(day, off + 24)


def slow(rate):
    api = Kalshi(rate)
    api.lim.hi, api.lim.lo = rate, rate / 4
    return api


# ---------- downloads
KEEP = "ticker event_ticker open_time close_time settlement_ts floor_strike cap_strike strike_type result expiration_value settlement_value_dollars volume_fp rules_primary".split()


def fetch_markets():
    api, rows = slow(1), {}
    for c in CITY:
        for src, path, extra in (("hist", "/historical/markets", {}), ("live", "/markets", {"status": "settled"})):
            for m in api.pages(path, "markets", limit=1000, series_ticker="KXHIGH" + c, **extra):
                rows[m["ticker"]] = {k: m.get(k) for k in KEEP} | {"series": "KXHIGH" + c, "src": src}
    pd.DataFrame(rows.values()).to_parquet(DIR / "markets.parquet")


def highs(first, last):
    """Final daily maximum by station from the NOAA regional climate centers (ACIS)."""
    out = []
    for c, (s, _) in CITY.items():
        r = httpx.get("https://data.rcc-acis.org/StnData", timeout=60, params=dict(params=json.dumps(dict(sid="K" + s, sdate=str(first), edate=str(last), elems="maxt")))).raise_for_status().json()
        out += [("KXHIGH" + c, a, num(b) if b != "M" else None) for a, b in r["data"]]
        time.sleep(1)
    return pd.DataFrame(out, columns=["series", "day", "high"])


def fetch_highs():
    highs(HIST, END).to_parquet(DIR / "highs.parquet")


HEAD = re.compile(r"^ ?(\S+)\s+NBM\s+V?\S*\s*NBS GUIDANCE\s+(\d+)/(\d+)/(\d{4})\s+(\d\d)00 UTC", re.M)


def parse_nbs(text, day):
    """(station, run epoch, maximum, spread) for the daytime maximum of `day`, valid at 00 UTC the next day."""
    m = HEAD.search(text)
    run = calendar.timegm((int(m[4]), int(m[2]), int(m[3]), int(m[5]), 0, 0))
    cell = {}
    for line in text[m.end():].splitlines():
        k = line[1:4]
        if k in ("UTC", "FHR", "TXN", "XND"):
            cell[k] = [line[5 + 3 * i:8 + 3 * i].strip() for i in range((len(line) - 5) // 3 + 1)]
    want = (utc(day, 24) - run) // 3600
    i = next(i for i, h in enumerate(cell["FHR"]) if h and int(h) == want)
    assert int(cell["UTC"][i]) == 0
    return m[1], run, float(cell["TXN"][i]), float(cell["XND"][i])


def block(http, key, name, guess):
    """Find one station's block in a 30 MB sorted text file with small range requests."""
    lo, hi, pos = 0, None, max(0, guess - 3000)
    for _ in range(40):
        for k in range(6):
            try:
                r = http.get(NBM + key, headers={"Range": f"bytes={pos}-{pos + 10500}"})
                if r.status_code < 500:
                    break
            except httpx.TransportError:
                pass
            time.sleep(1 + k)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        size = int(r.headers["content-range"].split("/")[1])
        hi = size if hi is None else hi
        ms = list(HEAD.finditer(r.text))
        for a in ms:
            if a[1] == name and a.start() + 3400 < len(r.text) or a[1] == name and pos + 10500 >= size:
                return r.text[a.start():a.start() + 3200], pos + a.start(), parsedate_to_datetime(r.headers["last-modified"]).timestamp()
            if a[1] == name:
                pos = pos + a.start() - 100
                break
        else:
            if ms[0][1] > name:
                hi = pos
                pos = max(lo, pos - 9000) if hi - pos < 1 and guess and _ < 4 else (lo + hi) // 2
            else:
                lo = pos + ms[-1].start()
                pos = lo if _ < 4 and guess else (lo + hi) // 2
    raise RuntimeError(f"{key} {name} not found")


def fetch_nbm():
    out, http = DIR / "nbm.parquet", httpx.Client(timeout=60, limits=httpx.Limits(max_connections=20))
    old = pd.read_parquet(out) if out.exists() else pd.DataFrame(columns="when day station run f sd posted".split())
    done, rows, guess = set(zip(old.when, old.day)), [], {}
    jobs = [(w, d) for d in days(HIST, END) for w in WHEN if (w, str(d)) not in done]

    def one(w, d, s):
        _, h, prev = WHEN[w]
        run = d - dt.timedelta(prev)
        key = f"blend.{run:%Y%m%d}/{h:02d}/text/blend_nbstx.t{h:02d}z"
        r = block(http, key, "K" + s, guess.get(s, 0))
        if r is None:
            return None
        guess[s] = r[1]
        name, t, f, sd = parse_nbs(r[0], d)
        assert name == "K" + s and t == utc(run, h)
        return w, str(d), s, t, f, sd, r[2]
    with ThreadPoolExecutor(10) as ex:
        for i, (w, d) in enumerate(jobs):
            for r in ex.map(lambda s: safe(one, w, d, s), [s for s, _ in CITY.values()]):
                if r:
                    rows.append(r)
            if i % 60 == 59 or i == len(jobs) - 1:
                old = pd.concat([old, pd.DataFrame(rows, columns=old.columns)])
                old.to_parquet(out)
                rows = []
                print(i + 1, "/", len(jobs), len(old), flush=True)


def safe(f, *a):
    try:
        return f(*a)
    except Exception as e:
        print("skip", a, repr(e)[:150], flush=True)


def events():
    """Usable market days, one row per contract. Sampling is by hash of the event, never by price or outcome."""
    m = pd.read_parquet(DIR / "markets.parquet")
    m = m[m.series.str.removeprefix("KXHIGH").isin(CITY)].copy()
    m["day"] = pd.to_datetime(m.event_ticker.str.split("-").str[-1], format="%y%b%d", errors="coerce").dt.date
    m = m[m.day.notna() & (m.day >= FIT) & (m.day <= END)]
    for c in ("floor_strike", "cap_strike"):
        m[c] = pd.to_numeric(m[c], errors="coerce")
    m["y"] = pd.to_numeric(m.settlement_value_dollars, errors="coerce")
    h = m.event_ticker.map(lambda e: hashlib.sha256(e.encode()).hexdigest()[:8])
    # Before the final period: every third day, and the ten cities with the lowest hash on each of those days.
    rank = h.groupby(m.day).rank(method="dense")
    return m[(m.day >= FINAL) | ((m.day.map(lambda d: (d - FIT).days % 3) == 0) & (rank <= 10))].assign(h=h)


def fetch_quotes():
    d, m, api = DIR / "quotes", events(), slow(1)
    d.mkdir(exist_ok=True)
    done = {f.stem for f in d.glob("*.parquet")}
    todo = m[~m.event_ticker.isin(done)].sort_values(["h", "ticker"])
    cols = "ticker end_ts bid ask last volume oi".split()
    rng = lambda day: dict(start_ts=utc(day, -9), end_ts=utc(day, 18), period_interval=60)
    live = todo[todo.src == "live"]
    for day, g in live.groupby("day"):
        rows = []
        for i in range(0, len(g), 60):
            r = api.get("/markets/candlesticks", market_tickers=",".join(g.ticker.iloc[i:i + 60]), **rng(day)) or {"markets": []}
            rows += [x for k in r["markets"] for x in flat(k["market_ticker"], k["candlesticks"])]
        rows = pd.DataFrame(rows, columns=cols)
        for e, k in g.groupby("event_ticker"):
            rows[rows.ticker.isin(k.ticker)].to_parquet(d / f"{e}.parquet")
    old, n = todo[todo.src == "hist"], 0
    for e, g in old.groupby("event_ticker", sort=False):
        rows = [x for t in g.ticker for x in flat(t, (api.get(f"/historical/markets/{t}/candlesticks", **rng(g.day.iloc[0])) or {}).get("candlesticks"))]
        pd.DataFrame(rows, columns=cols).to_parquet(d / f"{e}.parquet")
        n += len(g)
        if n % 300 < 6:
            print(n, "/", len(old), flush=True)
    print("DONE", flush=True)


# ---------- forecast
def available(b):
    """Bulletins posted in time for their decision."""
    day = pd.to_datetime(b.day).dt.date
    cut = [utc(d, WHEN[w][0]) for d, w in zip(day, b.when)]
    return b[b.posted <= np.array(cut)]


def misses(b, highs):
    """Bulletins with their miss and the average miss of the last 30 days known at the decision."""
    b = b.merge(highs.assign(station=highs.series.str.removeprefix("KXHIGH").map(lambda c: CITY[c][0])), on=["station", "day"])
    b["miss"] = b.high - b.f
    out = []
    for _, g in b.groupby(["when", "station"]):
        g = g.set_index(pd.to_datetime(g.day)).sort_index().asfreq("D")
        # The latest maximum in use is for two days before: the day before is not final at the evening decision.
        g["bias"] = g.miss.shift(2).rolling(30, min_periods=10).mean()
        out.append(g.dropna(subset=["f", "sd"]))
    b = pd.concat(out).reset_index(drop=True)
    return b.assign(bias=b.bias.fillna(0), lsd=np.log(b.sd.clip(lower=.5)))


def dummies(b):
    return np.array([[float(s == c) for c, _ in CITY.values()] for s in b.station])


def spread_model(tr, te):
    """Centre, scale and the pooled past scaled misses, from days in tr only."""
    X = lambda b: np.c_[dummies(b), b.bias]
    Z = lambda b: np.c_[dummies(b), b.lsd]
    m = Ridge(10).fit(X(tr), tr.miss)
    r = (tr.miss - m.predict(X(tr))).values
    s = Ridge(10).fit(Z(tr), np.log(np.abs(r) + .25))
    k = np.exp(s.predict(Z(tr)))
    z = r / k
    return te.f.values + m.predict(X(te)), np.exp(s.predict(Z(te))), np.sort(z)


def cdf(x, z, h=.25):
    """Smoothed distribution of past scaled misses."""
    return norm.cdf((np.asarray(x)[:, None] - z[None, ::max(1, len(z) // 1500)]) / h).mean(1)


def chance(kind, lo, hi, mu, k, z):
    """Chance of a contract, for a maximum in whole degrees: greater than lo, less than hi, or lo to hi inclusive."""
    a = np.where(kind == "greater", lo + .5, np.where(kind == "between", lo - .5, -999.))
    b = np.where(kind == "less", hi - .5, np.where(kind == "between", hi + .5, 999.))
    return np.clip(cdf((b - mu) / k, z) - cdf((a - mu) / k, z), .001, .999)


def forecasts(b):
    """Monthly refits, each on days whose maximum was known before the month began."""
    out = []
    b = b.assign(d=pd.to_datetime(b.day).dt.date)
    for w in WHEN:
        x = b[b.when == w]
        for month, te in x[x.d >= FIT].groupby(x.d.map(lambda d: d.replace(day=1))):
            tr = x[(x.d < month - dt.timedelta(1)) & x.miss.notna()]
            mu, k, z = spread_model(tr, te)
            out.append((te.assign(mu=mu, k=k), z))
    return out


# ---------- prices and bets
def quotes(m):
    q = pd.concat([pd.read_parquet(f) for f in (DIR / "quotes").glob("*.parquet")])
    q = q[q.ticker.isin(m.ticker)].sort_values("end_ts")
    out = []
    for w, (h, _, _) in WHEN.items():
        t = m[["ticker"]].assign(when=w, T=m.day.map(lambda d: utc(d, h)))
        for lag, name in ((0, ""), (3600, "_next")):
            x = q.merge(t[["ticker", "when", "T"]], on="ticker")
            x = x[(x.end_ts <= x["T"] + lag) & (x.end_ts > x["T"] + lag - 3 * 3600)].groupby("ticker").tail(1)
            t = t.merge(x[["ticker", "bid", "ask", "end_ts"]].rename(columns=lambda c: c if c == "ticker" else c + name), on="ticker", how="left")
        out.append(t)
    return pd.concat(out)


def panel(last):
    """Every usable contract up to `last`. Outcomes after it are never loaded into the panel."""
    m = events()
    m = m[m.day <= last]
    b = pd.read_parquet(DIR / "nbm.parquet")
    highs = pd.read_parquet(DIR / "highs.parquet")
    b = misses(available(b[b.day <= str(last)]), highs[highs.day <= str(last)])
    q, out = quotes(m), []
    for f, z in forecasts(b):
        x = m.assign(station=m.series.str.removeprefix("KXHIGH").map(lambda c: CITY[c][0])).merge(
            f[["when", "station", "d", "f", "mu", "k"]].rename(columns={"d": "day"}), on=["station", "day"]).merge(q, on=["ticker", "when"])
        if len(x):
            x["pm"] = chance(x.strike_type.values, x.floor_strike.values, x.cap_strike.values, x.mu.values, x.k.values, z)
            out.append(x)
    x = pd.concat(out)
    x["mid"] = (x.bid + x.ask) / 2
    ok = (x.bid > 0) & (x.ask < 1) & (x.ask > x.bid) & (x.ask - x.bid <= .10 + 1e-9) & x.y.isin([0, 1])
    return x[ok].reset_index(drop=True)


def blend(tr, te, kind):
    if kind == "model alone":
        return pd.Series(te.pm.values, te.index)
    X = lambda x: lg(x.mid.values)[:, None] if kind == "recalibrated price" else np.c_[lg(x.mid.values), lg(x.pm.values) - lg(x.mid.values)]
    return pd.Series(LogisticRegression(C=1.0).fit(X(tr), tr.y).predict_proba(X(te))[:, 1], te.index)


def bets(x, p, thr, late=False):
    o = pd.concat([x.assign(side=s, price=c, late=n, prob=pr, win=w) for s, c, n, pr, w in
                   (("yes", x.ask, x.ask_next, p, x.y), ("no", 1 - x.bid, 1 - x.bid_next, 1 - p, 1 - x.y))])
    o["ev"] = o.prob - o.price - .07 * o.price * (1 - o.price)
    o = o[(o.ev > thr) & o.price.between(.03, .97)].sort_values(["ev", "ticker"], ascending=[False, True]).drop_duplicates("event_ticker")
    if late:
        o = o[o.late.between(.01, .99)].assign(price=lambda v: v.late)
    qty = np.floor(STAKE / o.price)
    o["qty"], o["fee"] = qty, [fee(a, b) for a, b in zip(o.price, qty)]
    o["cost"] = qty * o.price + o.fee
    o["pnl"] = qty * o.win - o.cost
    return o


def boot(a, b, day, tail=.05, n=10000):
    """Interval for sum(a) / sum(b), resampling whole days."""
    d = pd.DataFrame(dict(a=np.asarray(a, float), b=np.asarray(b, float), g=np.asarray(day))).groupby("g").sum().values
    if len(d) < 5:
        return float("nan"), float("nan")
    s = d[np.random.default_rng(11).integers(0, len(d), (n, len(d)))].sum(1)
    return tuple(float(v) for v in np.quantile(s[:, 0] / s[:, 1], [tail / 2, 1 - tail / 2]))


def brier(x, p):
    a, b = (x.mid - x.y) ** 2, (p - x.y) ** 2
    lo, hi = boot(a - b, a, x.day)
    return dict(n=len(x), events=int(x.event_ticker.nunique()), days=int(x.day.nunique()), market=float(a.mean()), ours=float(b.mean()),
                gain=float(1 - b.sum() / a.sum()), lo=lo, hi=hi)


def result(x, p, thr, tail=.05):
    o, l = bets(x, p, thr), bets(x, p, thr, late=True)
    if not len(o):
        return dict(trades=0)
    lo, hi = boot(o.pnl, o.cost, o.day, tail)
    return dict(trades=len(o), days=int(o.day.nunique()), net=float(o.pnl.sum()), roi=float(o.pnl.sum() / o.cost.sum()), lo=lo, hi=hi,
                late_roi=float(l.pnl.sum() / l.cost.sum()) if len(l) else None, luck=chance_of_luck(o))


def chance_of_luck(o):
    """Report only, never part of the pass rule. Counts every combination tried, and moves all cities on a day together."""
    fair = np.where(o.side == "yes", o.mid, 1 - o.mid)
    r = luck(o.assign(fair=fair, event=o.day.map(str))[["price", "side", "qty", "fee", "event", "win", "fair"]], tried=len(WHEN) * len(KINDS) * len(THR))
    return {k: r[k] for k in ("p", "p_single", "luck_roi")}


def passes(r):
    return bool(r["trades"] >= 100 and r["lo"] > 0 and (r["late_roi"] or 0) > 0)


def score(x, split, primary_tail):
    """Fit the price step before `split`, score from it on."""
    scores, rows = [], []
    for w in WHEN:
        tr, te = x[(x.when == w) & (x.day < split)], x[(x.when == w) & (x.day >= split)]
        for kind in KINDS:
            p = blend(tr, te, kind)
            s = dict(when=w, kind=kind, **brier(te, p))
            scores.append(s)
            print(f"{w} {kind:19s} n={s['n']} events={s['events']} market={s['market']:.4f} ours={s['ours']:.4f} gain={s['gain']:+.2%} [{s['lo']:+.2%},{s['hi']:+.2%}]")
            for thr in THR:
                prim = (w, kind, thr) == PRIMARY
                r = dict(when=w, kind=kind, thr=thr, primary=prim, **result(te, p, thr, primary_tail if prim else .05))
                rows.append(r)
                if r["trades"]:
                    print(f"    >{thr:.2f}{' PRIMARY' if prim else ''} bets={r['trades']} net={r['net']:+.0f} roi={r['roi']:+.1%} [{r['lo']:+.1%},{r['hi']:+.1%}] late {r['late_roi'] or 0:+.1%} luck p={r['luck']['p']:.3f}")
    return scores, rows


def main(final):
    if REPORT.exists() and json.loads(REPORT.read_text())["final"]:
        sys.exit("Already scored. New ideas need new data.")
    x = panel(END if final else FINAL - dt.timedelta(1))
    scores, rows = score(x, FINAL if final else SPLIT, .01)
    out = dict(ts=time.time(), final=final, period="final test" if final else "validation", scores=scores, trades=rows)
    if final:
        r = next(r for r in rows if r["primary"])
        out["passed"] = passes(r)
        print("FINAL primary passed:", out["passed"])
    out = json.loads(json.dumps(out), parse_constant=lambda v: None)
    if final:
        REPORT.write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    if sys.argv[1] == "fetch":
        {"markets": fetch_markets, "highs": fetch_highs, "nbm": fetch_nbm, "quotes": fetch_quotes}[sys.argv[2]]()
    else:
        {"validate": lambda: main(False), "final": lambda: main(True)}[sys.argv[1]]()
