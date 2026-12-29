"""Daily high-temperature markets against the National Blend of Models, under the plan in docs/EXPERIMENT_LOG.md.
python -m kalshiquant.weather fetch markets|highs|nbm|quotes | validate | final"""
import calendar, datetime as dt, hashlib, json, re, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
import httpx, numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from .config import DATA, ROOT, STATE
from .fees import fee
from .ingest import flat, num
from .kalshi import Kalshi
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


def fetch_highs():
    """Final daily maximum by station from the NOAA regional climate centers (ACIS)."""
    out = []
    for c, (s, _) in CITY.items():
        r = httpx.get("https://data.rcc-acis.org/StnData", timeout=60, params=dict(params=json.dumps(dict(sid="K" + s, sdate=str(HIST), edate=str(END), elems="maxt")))).json()
        out += [("KXHIGH" + c, a, num(b) if b != "M" else None) for a, b in r["data"]]
        time.sleep(1)
    pd.DataFrame(out, columns=["series", "day", "high"]).to_parquet(DIR / "highs.parquet")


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


if __name__ == "__main__":
    DIR.mkdir(exist_ok=True)
    {"markets": fetch_markets, "highs": fetch_highs, "nbm": fetch_nbm, "quotes": fetch_quotes}[sys.argv[2]]()
