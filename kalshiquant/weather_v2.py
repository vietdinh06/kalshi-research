"""High-temperature forecasts, version 2: more public sources and today's station readings, logged beside version 1 and Kalshi. Public data only; it never bets.
Plan and rules: docs/experiments/weather_v2.md.

python -m kalshiquant.weather_v2 fetch ifs|iowa|global   download the tuning and validation inputs, resumable
python -m kalshiquant.weather_v2 tune | validate         choose the variant, then compare it on 2026-07 to 09
python -m kalshiquant.weather_v2 freeze                  write reports/weather_v2.json, once
python -m kalshiquant.weather_v2 run | once [morning] | stop   live log, 15 minutes after each decision time at most

Forecast data by Open-Meteo.com (CC BY 4.0). Station guidance, readings and local forecasts: NOAA, through the Iowa Environmental Mesonet."""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "2")
import datetime as dt, hashlib, io, json, re, shutil, signal, sys, threading, time, warnings, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import httpx, numpy as np, pandas as pd
from sklearn.linear_model import Ridge
from . import pid, weather as W, weather_desk as K
from .config import DATA, ROOT, STATE
from .sim import append
warnings.filterwarnings("ignore")

DIR, REPORT = DATA / "weather_v2", ROOT / "reports" / "weather_v2.json"
LOG, PID = DATA / "live" / "weather_v2.jsonl", STATE / "weather_v2.pid"
CAP, FREE, WINDOW_S = 100_000_000, 20_000_000_000, 900
D = dt.date.fromisoformat
FIRST, TUNE, VALID, LAST = map(D, ("2026-02-01", "2026-04-01", "2026-07-01", "2026-09-30"))  # nothing after LAST is read by tune, validate or freeze
START = {"evening": FIRST, "morning": D("2026-03-01")}
H = 3600
# source: (seconds from a run to the time it counts as known, hours from 00:00 UTC of the market day to the run used in the evening, and in the morning)
RUNS = dict(ifs=(8 * H, -12, 6), gfs=(6 * H, -12, 6), nam=(6 * H, -12, 0), lav=(2 * H, -6, 12))
PFM_WAIT, OBS_WAIT, OLD_WAIT, PFM_AGE = 900, 900, 8 * H, 24 * H
GROUPS = dict(ifs=["ifs"], pfm=["pfm"], mos=["gfs", "nam"], lav=["lav"], old=["icon", "gem", "gfsraw"], obs=["obs"])
GONE = ("nam",)  # NOAA ended this guidance on 2026-11-03, after the validation period, so the frozen model is fitted without it
OLD = dict(icon="icon_seamless", gem="gem_seamless", gfsraw="gfs_seamless")
VARIANTS = {"evening": [(), ("ifs",), ("pfm",), ("mos",), ("lav",), ("old",), ("ifs", "pfm", "mos", "lav", "old")]}
VARIANTS["morning"] = VARIANTS["evening"] + [("obs",), VARIANTS["evening"][-1] + ("obs",)]
STATIONS = [s for s, _ in W.CITY.values()]
SERIES = {s: "KXHIGH" + c for c, (s, _) in W.CITY.items()}
PLACE = dict(NYC=(40.7789, -73.9692), MDW=(41.786, -87.752), AUS=(30.194, -97.670), MIA=(25.793, -80.291), DEN=(39.862, -104.673), LAX=(33.942, -118.409), PHL=(39.872, -75.241),
             SFO=(37.619, -122.375), SEA=(47.449, -122.309), PHX=(33.434, -112.012), HOU=(29.645, -95.279), DCA=(38.852, -77.038), DFW=(32.897, -97.038), BOS=(42.365, -71.010),
             ATL=(33.640, -84.427), LAS=(36.080, -115.152), MSP=(44.881, -93.217), MSY=(29.993, -90.258), OKC=(35.393, -97.601), SAT=(29.534, -98.470))
OFFICE = dict(NYC="OKX", MDW="LOT", AUS="EWX", MIA="MFL", DEN="BOU", LAX="LOX", PHL="PHI", SFO="MTR", SEA="SEW", PHX="PSR", HOU="HGX", DCA="LWX", DFW="FWD", BOS="BOX", ATL="FFC",
              LAS="VEF", MSP="MPX", MSY="LIX", OKC="OUN", SAT="EWX")
stop = threading.Event()
decision = lambda when, day: W.utc(day, W.WHEN[when][0])
iso = lambda t: time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(t))
epoch = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp())


def say(*a):
    print(time.strftime("%F %T"), *a, flush=True)


# ---------- downloads
class Web:
    """One reused connection per site, a fixed gap between requests, and longer waits after a refusal. Iowa drops clients that open many connections."""
    def __init__(self, gap, tries=6, wait=15):
        self.http = httpx.Client(timeout=httpx.Timeout(90, connect=10), headers={"User-Agent": "weather-research-client"},
                                 limits=httpx.Limits(max_connections=1, keepalive_expiry=4.5))
        self.gap, self.tries, self.wait, self.next = gap, tries, wait, 0.0
        self.until, self.failed = None, {}

    def limit(self, until):
        """For the live log: no request goes on past `until`, and a site that failed twice in a row is left alone until the next call of this."""
        self.until, self.failed = until, {}

    def left(self):
        return 1e9 if self.until is None else self.until - time.time()

    def get(self, url, ok404=False, **q):
        site, why = url.split("/")[2], "out of time"
        if self.until is not None and self.failed.get(site, 0) >= 2:
            raise RuntimeError(f"{site}: skipped after two failures")
        for k in range(self.tries):
            stop.wait(max(0.0, min(self.next - time.time(), self.left())))
            if stop.is_set():  # waits end at once when stopping, so asking again would flood the site
                raise RuntimeError("stopping")
            if self.left() < 1:
                break
            self.next = time.time() + self.gap
            try:
                r = self.http.get(url, params=q, timeout=httpx.Timeout(min(90, self.left()), connect=min(10, self.left())))
                if ok404 and r.status_code in (400, 404):
                    self.failed[site] = 0
                    return None
                if r.status_code != 429 and r.status_code < 500:
                    r.raise_for_status()
                    self.failed[site] = 0
                    return r
                why = f"HTTP {r.status_code}"
                say(site, why)
            except httpx.TransportError as e:
                why = type(e).__name__
            if k + 1 < self.tries:
                stop.wait(max(0.0, min(self.wait * (k + 1), self.left())))
        self.failed[site] = self.failed.get(site, 0) + 1
        raise RuntimeError(f"{site}: {why}")


IOWA, METEO, OLDER = "https://mesonet.agron.iastate.edu/cgi-bin/", "https://single-runs-api.open-meteo.com/v1/forecast", "https://previous-runs-api.open-meteo.com/v1/forecast"


def where():
    return dict(latitude=",".join(str(PLACE[s][0]) for s in STATIONS), longitude=",".join(str(PLACE[s][1]) for s in STATIONS))


def highest(hours, temps, station, day):
    """Highest value inside the settlement day, or None unless every daytime hour (10 to 18 local standard) is there."""
    a, b = W.day_bounds(day, SERIES[station])
    x = {t: v for t, v in zip(hours, temps) if v is not None and v == v and a <= t < b}
    return max(x.values()) if all(a + h * H in x for h in range(10, 19)) else None


def ifs_rows(run, day, reply):
    """[(source, station, day, issued, known, guess, value at 14 UTC)] from one European run."""
    out = []
    for s, x in zip(STATIONS, reply if isinstance(reply, list) else [reply]):
        t, v = [epoch(k) for k in x["hourly"]["time"]], x["hourly"]["temperature_2m"]
        if (g := highest(t, v, s, day)) is not None:
            at = dict(zip(t, v)).get(W.utc(day, 14))
            out.append(("ifs", s, str(day), run, run + RUNS["ifs"][0], g, np.nan if at is None else at))
    return out


def get_ifs(web, when, day):
    run = W.utc(day, RUNS["ifs"][1 if when == "evening" else 2])
    r = web.get(METEO, ok404=True, **where(), models="ecmwf_ifs", hourly="temperature_2m", temperature_unit="fahrenheit", timezone="GMT",
                run=iso(run)[:-1], forecast_days=3 if when == "evening" else 2)
    return ifs_rows(run, day, r.json()) if r else []


def old_rows(source, station, hours, by_lead, days):
    """Hours of the day, each from the shortest lead that was surely out at the decision. by_lead: {N: values predicted 24 N hours before}."""
    out = []
    for when in W.WHEN:
        for day in days:
            cut, a, b, v = decision(when, day), *W.day_bounds(day, SERIES[station]), []
            known = 0
            for i, t in enumerate(hours):
                if a <= t < b:
                    n = next((n for n in sorted(by_lead) if t - 24 * n * H + OLD_WAIT <= cut), None)
                    v.append((t, by_lead[n][i] if n else None))
                    known = max(known, t - 24 * n * H + OLD_WAIT) if n else known
            if v and (g := highest(*zip(*v), station, day)) is not None:
                out.append((f"{source}|{when}", station, str(day), known - OLD_WAIT, known, g, np.nan))
    return out


def get_old(web, days):
    r = web.get(OLDER, **where(), models=",".join(OLD.values()), hourly=",".join(f"temperature_2m_previous_day{n}" for n in (1, 2)), temperature_unit="fahrenheit",
                timezone="GMT", start_date=str(days[0]), end_date=str(days[-1] + dt.timedelta(1))).json()
    out = []
    for s, x in zip(STATIONS, r):
        h = x["hourly"]
        t = [epoch(k) for k in h["time"]]
        for name, m in OLD.items():
            out += old_rows(name, s, t, {n: h[f"temperature_2m_previous_day{n}_{m}"] for n in (1, 2)}, days)
    return out


def mos_rows(source, station, text):
    """Daytime maximum of each market day covered by each run. LAMP has no maximum, so its highest hour is used."""
    d = pd.read_csv(io.StringIO(text))
    out = []
    if not len(d) or "runtime" not in d:
        return out
    d["run"], d["t"] = [pd.to_datetime(d[c], utc=True).map(lambda v: int(v.timestamp())) for c in ("runtime", "ftime")]
    for run, g in d.groupby("run"):
        base = dt.datetime.fromtimestamp(run, dt.timezone.utc).date()
        for day in (base, base + dt.timedelta(1)):
            if source == "lav":
                a, b = W.day_bounds(day, SERIES[station])
                x = g[(g.t >= a) & (g.t < b)].dropna(subset=["tmp"])
                if len(x) < 6 or x.t.max() < a + 18 * H or x.t.min() > max(a, run + 2 * H) + H:
                    continue
                v = float(x.tmp.max())
            else:
                x = g[g.t == W.utc(day, 24)].n_x.dropna()
                if not len(x):
                    continue
                v = float(x.iloc[0])
            out.append((source, station, str(day), run, run + RUNS[source][0], v, np.nan))
    return out


def mos_text(web, source, station, a, b):
    return web.get(IOWA + "request/mos.py", station="K" + station, model=source.upper(), sts=iso(a), ets=iso(b), format="csv").text


POINT = re.compile(r"^(\d+\.\d+)N\s+(\d+\.\d+)W", re.M)


def apart(station, lat, lon):
    """Kilometres, roughly."""
    a, b = PLACE[station]
    return 111 * float(np.hypot(lat - a, (lon + b) * np.cos(np.radians(a))))


def first_column(lines, u, cells, issued):
    """Time of the first column. Tables may start hours before they are issued, so every printed date has to sit over its own columns."""
    local = re.match(r"[A-Z]{3,4}\s+3hrly\s+(\d\d)", lines[u - 1])
    dates = [((m.start() + m.end()) / 2, dt.date(2000 + int(m[3]), int(m[1]), int(m[2]))) for m in re.finditer(r"(\d\d)/(\d\d)/(\d\d)", next((l for l in lines[:u] if l.startswith("Date")), ""))]
    if not local or not dates:
        return None
    behind = (cells[0][2] - int(local[1])) % 24
    at = [min(range(len(cells)), key=lambda i: abs((cells[i][0] + cells[i][1]) / 2 - p)) for p, _ in dates]
    for k in (-1, 0, 1):
        t = issued // 86400 * 86400 + k * 86400 + cells[0][2] * H
        if all(K.day_of(t + 3 * H * i - behind * H) == d for i, (_, d) in zip(at, dates)):
            return t
    return None


def pfm_rows(text, issued, stations):
    """Local office forecast: the maximum printed for each market day at the point nearest each station."""
    out, blocks = [], [(float(m[1]), float(m[2]), b) for b in text.replace("\r", "").split("$$") if (m := POINT.search(b))]
    for s in stations:
        if not blocks:
            continue
        lat, lon, b = min(blocks, key=lambda x: apart(s, x[0], x[1]))
        if apart(s, lat, lon) > 50:
            continue
        lines = b.split("\n")
        try:
            u = next(i for i, l in enumerate(lines) if re.match(r"UTC\s+3hrly", l))
            m = next(l for l in lines[u:] if re.match(r"M(in/Max|ax/Min)", l))
        except StopIteration:
            continue
        cells = [(h.start() + 12, h.end() + 12, int(h[0])) for h in re.finditer(r"\d\d", lines[u][12:])]
        t0 = first_column(lines, u, cells, issued)
        if t0 is None:
            continue
        for v in re.finditer(r"-?\d+", m[12:]):
            i = next((i for i, c in enumerate(cells) if abs(c[1] - 12 - v.end()) <= 1), None)
            if i is None:
                continue
            t = t0 + 3 * H * i
            day = dt.datetime.fromtimestamp(t - 12 * H, dt.timezone.utc).date()
            if W.utc(day, 21) <= t <= W.utc(day, 30):  # maxima are printed near 00 UTC, minima near 12 UTC
                out.append(("pfm", s, str(day), issued, issued + PFM_WAIT, float(v[0]), np.nan))
    return out


def pfm_zip(web, office, a, b):
    return web.get(IOWA + "afos/retrieve.py", pil="PFM" + office, sdate=iso(a), edate=iso(b), fmt="zip", limit=9999).content


def pfm_all(office, raw):
    z, out = zipfile.ZipFile(io.BytesIO(raw)), []
    for n in z.namelist():
        if (m := re.search(r"_(\d{12})", n)) and z.getinfo(n).file_size < 5_000_000:
            out += pfm_rows(z.read(n).decode("latin-1"), epoch(pd.to_datetime(m[1], format="%Y%m%d%H%M")), [s for s in STATIONS if OFFICE[s] == office])
    return out


def obs_rows(station, text):
    """(station, time, temperature F, highest of the last six hours F). Whole-degree Celsius reports are left out: they are too coarse for a floor."""
    out = []
    for l in text.split("\n")[1:]:
        p = l.split(",", 2)
        if len(p) == 3 and (m := K.EXACT.search(p[2])):
            f = lambda m: int(m[2]) / 10 * (-1 if m[1] == "1" else 1) * 9 / 5 + 32
            six = K.SIX.search(p[2])
            out.append((station, epoch(p[1]), f(m), f(six) if six else np.nan))
    return out


def obs_text(web, station, a, b):
    return web.get(IOWA + "request/asos.py", station=station, data="tmpf,metar", sts=iso(a), ets=iso(b), tz="UTC", format="onlycomma", report_type="3,4").text


COLS, OBS = "source station day issued known guess at14".split(), "station t temp six".split()


def save(name, cols, rows):
    p = DIR / f"{name}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=cols).to_parquet(p.with_suffix(".tmp"))
    p.with_suffix(".tmp").replace(p)


def missing(name):
    """Each piece is kept on disk, so an interruption loses one at most."""
    return not (DIR / f"{name}.parquet").exists()


def months():
    a = [D(f"2026-{m:02d}-01") for m in range(2, 11)]
    return list(zip(a, a[1:]))


def fetch(what):
    if what == "ifs":
        jobs = [(w, d) for w in W.WHEN for d in W.days(START[w], LAST) if missing(f"ifs/{w}_{d}")]

        def part(todo):  # three connections: each answer takes about 15 seconds to prepare
            web = Web(.5, 12, 60)
            for w, d in todo:
                save(f"ifs/{w}_{d}", COLS, get_ifs(web, w, d))
        with ThreadPoolExecutor(3) as ex:
            list(ex.map(part, [jobs[i::3] for i in range(3)]))
    elif what == "global":
        web = Web(1)
        for a, b in months():
            if missing(f"old/{a}"):
                save(f"old/{a}", COLS, get_old(web, W.days(a, b - dt.timedelta(1))))
    else:
        web, long = Web(3, 10, 90), [(FIRST, D("2026-06-01")), (D("2026-06-01"), D("2026-10-01"))]
        jobs = [(f"mos/{m}_{s}_{a}", COLS, mos_text, mos_rows, (m, s), a, b) for a, b in long for s in STATIONS for m in ("gfs", "nam", "lav")]
        jobs += [(f"obs/{s}_{a}", OBS, obs_text, obs_rows, (s,), a, b) for a, b in long for s in STATIONS]
        jobs += [(f"pfm/{o}_{a}", COLS, pfm_zip, pfm_all, (o,), a, b) for a, b in months() for o in sorted(set(OFFICE.values()))]
        # Reading happens in another thread, so the connection is not left idle long enough to be closed.
        with ThreadPoolExecutor(1) as ex:
            done = []
            for name, cols, get, read, key, a, b in jobs:
                if missing(name):
                    raw = get(web, *key, W.utc(a, -30), W.utc(b, 9 if get is obs_text else 0))
                    done.append(ex.submit(lambda n=name, c=cols, f=read, k=key, x=raw: save(n, c, f(*k, x))))
            for x in done:
                x.result()
    say(what, "done")


# ---------- inputs at a decision
def load(kind, first, last):
    """Saved pieces of one kind whose dates overlap [first, last]."""
    f = sorted((DIR / kind).glob("*.parquet"))
    x = pd.concat([pd.read_parquet(p) for p in f]) if f else pd.DataFrame(columns=OBS if kind == "obs" else COLS)
    if kind == "obs":
        return x[(x.t >= W.utc(first)) & (x.t < W.utc(last, 40))].drop_duplicates(["station", "t"], keep="last")
    return x[(x.day >= str(first)) & (x.day <= str(last))]


def timely(x, when):
    """The rows whose run the plan names for this decision and that were known by then. One row per source, station and day: the newest."""
    day = x.day.map(D)
    cut = day.map(lambda d: decision(when, d)).astype("int64")
    base = cut - W.WHEN[when][0] * H
    want = x.source.map(lambda s: RUNS[s][1 if when == "evening" else 2] * H if s in RUNS else np.nan)
    ok = (x.known <= cut) & (want.isna() | (x.issued == base + want.fillna(0)))
    ok &= (x.source != "pfm") | (x.issued > cut - PFM_AGE)
    x = x.assign(source=x.source.str.split("|").str[0])[ok & (~x.source.str.contains("|", regex=False) | x.source.str.endswith(when))]
    return x.sort_values("issued").drop_duplicates(["source", "station", "day"], keep="last")


def reached(obs, station, day, cut):
    """(highest temperature so far in whole degrees F, latest reading, its time) from reports known by `cut`. None if there is no report."""
    a, b = W.day_bounds(day, SERIES[station])
    x = obs[(obs.station == station) & (obs.t >= a) & (obs.t < b) & (obs.t + OBS_WAIT <= cut)].sort_values("t")
    if not len(x):
        return None
    top = max([*x.temp, *x.six[x.t - 6 * H >= a - 900].dropna()])  # a six-hour high counts only if all six hours belong to the day
    return int(np.floor(top + .4)), float(x.temp.iloc[-1]), int(x.t.iloc[-1])


def table(when, nbm, highs, guesses, obs, days):
    """One row per station and day with every source's guess corrected by its recent average miss, using only what was known at the decision.
    nbm: rows when, day, station, f, sd, posted. highs: series, day, high (missing if not known yet)."""
    b = nbm[(nbm.when == when) & nbm.day.isin([str(d) for d in days])]
    b = W.available(b)[["day", "station", "f", "sd"]]
    g = timely(guesses, when)
    wide = g.pivot(index=["day", "station"], columns="source", values="guess")
    x = b.merge(wide, left_on=["day", "station"], right_index=True, how="left")
    for s in SOURCES:
        x[s] = x[s] if s in x else np.nan
    h = highs.assign(station=highs.series.str.removeprefix("KXHIGH").map(lambda c: W.CITY[c][0]))[["station", "day", "high"]]
    x = x.merge(h, on=["station", "day"], how="left").rename(columns={"f": "nbm"})
    if when == "morning":
        i = {(r.station, r.t): r.temp for r in obs.itertuples()}
        at = g[g.source == "ifs"].set_index(["station", "day"]).at14
        seen = [reached(obs, r.station, D(r.day), decision(when, D(r.day))) for r in x.itertuples()]
        x["floor"] = [np.nan if s is None else s[0] for s in seen]
        # the last hourly report before 14:00 UTC against the model's value for 14:00
        near = [s[1] if s and abs(s[2] - W.utc(D(r.day), 14)) <= 1200 else np.nan for s, r in zip(seen, x.itertuples())]
        x["gap"] = np.array(near, float) - np.array([at.get((r.station, r.day), np.nan) for r in x.itertuples()], float)
    else:
        x["floor"] = x["gap"] = np.nan
    out = []
    for _, g in x.groupby("station"):
        g = g.set_index(pd.to_datetime(g.day)).sort_index().asfreq("D")
        roll = lambda v, lag: (lambda r: r.mean() * r.count() / (r.count() + 10))(v.shift(lag).rolling(30, min_periods=1))
        raw = {s: g[s].copy() for s in ("nbm", *SOURCES)}
        for s in raw:
            g[f"n_{s}"] = (g.high - raw[s]).shift(2).rolling(30, min_periods=1).count()  # days behind the correction
            g[s] = raw[s] + roll(g.high - raw[s], 2).fillna(0)  # the maximum of the day before is not final at the evening decision
        g["gap"] = g.gap - roll(g.gap, 1).fillna(0)
        out.append(g.dropna(subset=["day", "nbm"]))
    x = pd.concat(out).reset_index(drop=True) if out else x
    x["lsd"], x["d"] = np.log(x.sd.astype(float).clip(lower=.5)), x.day.map(D)
    return x


SOURCES = ("ifs", "pfm", "gfs", "nam", "lav", "icon", "gem", "gfsraw")


# ---------- model
def used(variant):
    return [s for g in variant if g != "obs" for s in GROUPS[g]]


def inputs(x, variant):
    """Station, each source's difference from the bulletin (none if missing), and the spread inputs."""
    st = np.array([[float(s == c) for c in STATIONS] for s in x.station])
    diff = np.array([(x[s] - x.nbm).fillna(0).values for s in used(variant)]).T.reshape(len(x), -1)
    gap = x.gap.clip(-15, 15).fillna(0).values[:, None] if "obs" in variant else np.zeros((len(x), 0))
    wide = np.log(.5 + np.nan_to_num(np.nanstd(np.c_[x.nbm.values, x[used(variant)].values.astype(float)], axis=1)))
    return np.c_[st, diff, gap], np.c_[st, x.lsd.values, wide]


class Model:
    """Centre, spread and shape. A floor already reached is where all chance below it goes."""
    def __init__(self, tr, variant):
        self.variant = variant
        tr = tr[tr.high.notna()]
        if "obs" in variant:  # a day whose maximum was already reached says nothing about how much warmer it could still get
            tr = tr[~(tr.floor >= tr.high)]
        X, Z = inputs(tr, variant)
        y = (tr.high - tr.nbm).values
        self.m = Ridge(10).fit(X, y)
        r = y - self.m.predict(X)
        self.s = Ridge(10).fit(Z, np.log(np.abs(r) + .25))
        z = np.sort(r / np.exp(self.s.predict(Z)))
        self.z = z[::max(1, len(z) // 1500)]

    def dump(self):
        return dict(variant=list(self.variant), centre=[float(self.m.intercept_), *map(float, self.m.coef_)], spread=[float(self.s.intercept_), *map(float, self.s.coef_)],
                    z=[round(float(v), 5) for v in self.z])

    @classmethod
    def read(cls, d):
        o = cls.__new__(cls)
        o.variant, o.z, o.m, o.s = tuple(d["variant"]), np.array(d["z"]), Ridge(), Ridge()
        for r, c in ((o.m, d["centre"]), (o.s, d["spread"])):
            r.intercept_, r.coef_ = c[0], np.array(c[1:])
        return o

    def predict(self, x):
        X, Z = inputs(x, self.variant)
        return x.nbm.values + self.m.predict(X), np.exp(self.s.predict(Z))

    def below(self, x, mu, k, v):
        """Chance that the maximum is at most v, a whole number of degrees."""
        p = W.cdf((np.asarray(v, float) + .5 - mu) / k, self.z)
        return np.where(np.asarray(v, float) < x.floor.values, 0.0, p) if "obs" in self.variant else p


def chances(model, x):
    """Chance of each priced contract. x: a table row per contract, with kind, lo and hi."""
    mu, k = model.predict(x)
    top = np.where(x.kind == "less", x.hi - 1, np.where(x.kind == "between", x.hi, np.inf))
    low = np.where(x.kind == "greater", x.lo, np.where(x.kind == "between", x.lo - 1, -np.inf))
    a = np.where(np.isinf(top), 1.0, model.below(x, mu, k, np.where(np.isinf(top), 0, top)))
    b = np.where(np.isinf(low), 0.0, model.below(x, mu, k, np.where(np.isinf(low), 0, low)))
    return np.clip(a - b, .001, .999)


def rps(model, x):
    """Ranked probability score over whole degrees: the average size of the miss, counting uncertainty. Lower is better."""
    mu, k = model.predict(x)
    e = np.zeros(len(x))
    for j in range(-40, 41):
        v = np.round(x.nbm.values) + j
        e += (model.below(x, mu, k, v) - (x.high.values <= v)) ** 2
    return e, np.abs(np.round(np.maximum(mu, x.floor.fillna(-999).values) if "obs" in model.variant else mu, 6) - x.high.values)


def monthly(x, variant, first, last):
    """[(model, rows of one month)], each fitted on days known before the month began."""
    te = x[(x.d >= first) & (x.d <= last)]
    for m, part in te.groupby(te.d.map(lambda d: d.replace(day=1))):
        yield Model(x[x.d < m - dt.timedelta(1)], variant), part


# ---------- tuning and validation
def old_table(when):
    """Inputs for the tuning and validation days. Nothing after LAST is read into the model."""
    nbm, highs = pd.read_parquet(W.DIR / "nbm.parquet"), pd.read_parquet(W.DIR / "highs.parquet")
    a, b = str(START[when]), str(LAST)
    guesses = pd.concat([load(k, START[when], LAST) for k in ("ifs", "old", "mos", "pfm")])
    return table(when, nbm[(nbm.day >= a) & (nbm.day <= b)], highs[highs.day.between(a, b)], guesses, load("obs", START[when], LAST), W.days(START[when], LAST))


def live_table(when):
    """The same days with the sources that no longer exist left blank, so they get no weight."""
    return old_table(when).assign(**{s: np.nan for s in GONE})


name = lambda v: "nbm" + "".join(" + " + g for g in v)


def tune():
    out = {}
    for when in W.WHEN:
        x = old_table(when)
        t = x[(x.d >= TUNE) & (x.d < VALID)]
        print(when, "rows", len(x), "| tuning rows", len(t), "| share of days with each source:", {s: round(float(t[s].notna().mean()), 3) for s in SOURCES}, "floor", round(float(t.floor.notna().mean()), 3))
        full = VARIANTS[when][-1]
        rows, base = [], None
        for v in VARIANTS[when] + [tuple(g for g in full if g != z) for z in full]:
            parts = [(p, *rps(m, p)) for m, p in monthly(x, v, TUNE, VALID - dt.timedelta(1))]
            p, e, a = pd.concat([q[0] for q in parts]), np.concatenate([q[1] for q in parts]), np.concatenate([q[2] for q in parts])
            base = e if base is None else base
            lo, hi = W.boot(base - e, base, p.day)
            listed = v in VARIANTS[when]
            rows.append(dict(variant=list(v), listed=listed, rps=float(e.mean()), miss=float(a.mean()), gain=float(1 - e.sum() / base.sum()), lo=lo, hi=hi))
            print(f"  {'' if listed else '(info) '}{name(v):45s} score {e.mean():.4f} miss {a.mean():.3f} against nbm {rows[-1]['gain']:+.1%} [{lo:+.1%},{hi:+.1%}]")
        best = min((r for r in rows if r["listed"]), key=lambda r: r["rps"])
        out[when] = dict(rows=rows, chosen=best["variant"])
        print(when, "chosen:", name(best["variant"]))
    (DIR / "tuned.json").write_text(json.dumps(out, indent=1))


def validate(source=None, file="validated.json"):
    """Version 1, version 2 and Kalshi's midpoint on the same contracts, 2026-07-01 to 09-30."""
    tuned, old, out = json.loads((DIR / "tuned.json").read_text()), W.panel(LAST), {}
    old = old[old.day >= VALID].rename(columns={"strike_type": "kind", "floor_strike": "lo", "cap_strike": "hi"})
    for when in W.WHEN:
        x, parts, misses = (source or old_table)(when), [], []
        for m, p in monthly(x, tuple(tuned[when]["chosen"]), VALID, LAST):
            mu, _ = m.predict(p)
            misses.append(p.assign(m2=np.maximum(mu, p.floor.fillna(-999)) if "obs" in m.variant else mu)[["day", "station", "high", "m2"]])
            c = old[old.when == when].assign(day=lambda v: v.day.map(str)).merge(p.drop(columns=["d"]), on=["station", "day"])
            if len(c):
                parts.append(c.assign(p2=chances(m, c)))
        c, miss = pd.concat(parts), pd.concat(misses).dropna(subset=["high"])
        first = c.drop_duplicates(["station", "day"])[["station", "day", "mu"]].merge(miss, on=["station", "day"])
        n = len(old[old.when == when])
        e = {k: (c[v] - c.y) ** 2 for k, v in (("v1", "pm"), ("v2", "p2"), ("kalshi", "mid"))}
        r = dict(contracts=len(c), dropped=n - len(c), events=int(c.event_ticker.nunique()), days=int(c.day.nunique()), brier={k: float(v.mean()) for k, v in e.items()},
                 brier_range={k: W.boot(v, np.ones(len(v)), c.day) for k, v in e.items()},
                 v2_against_kalshi=[float(1 - e["v2"].sum() / e["kalshi"].sum()), *W.boot(e["kalshi"] - e["v2"], e["kalshi"], c.day)],
                 v2_against_v1=[float(1 - e["v2"].sum() / e["v1"].sum()), *W.boot(e["v1"] - e["v2"], e["v1"], c.day)])
        for k, v in (("v1", (first.mu - first.high).abs()), ("v2", (first.m2 - first.high).abs())):
            r[f"miss_{k}"] = [float(v.mean()), *W.boot(v, np.ones(len(v)), first.day)]
        v = (miss.m2 - miss.high).abs()
        r["miss_v2_all_days"] = [float(v.mean()), *W.boot(v, np.ones(len(v)), miss.day)]
        out[when] = r
        print(when, name(tuned[when]["chosen"]), json.dumps(r, indent=1))
    (DIR / file).write_text(json.dumps(out, indent=1))


def freeze():
    if REPORT.exists():
        sys.exit("Already frozen.")
    tuned = json.loads((DIR / "tuned.json").read_text())
    validate(live_table, "validated_live.json")
    z = {w: Model(live_table(w), tuple(tuned[w]["chosen"])).dump() for w in W.WHEN}
    REPORT.write_text(json.dumps(dict(ts=time.time(), status="Validation only. The fair test is the live log.", trained_to=str(LAST), tuning=tuned,
                                      validation=json.loads((DIR / "validated.json").read_text()), gone=list(GONE),
                                      validation_without_gone=json.loads((DIR / "validated_live.json").read_text()), frozen=z), indent=1))
    print("wrote", REPORT)


# ---------- live log
BACK, PREP_S, FINAL_S, TICK = 34, 3600, 840, 20  # days of history for the recent misses; seconds before a decision for slow and for last inputs


def upcoming(now):
    """(decision time, name, market day) of the decision now open, or else the next one."""
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    return min(z for d in W.days(today, today + dt.timedelta(2)) for w in W.WHEN if (z := (decision(w, d), w, d))[0] + WINDOW_S > now)


class Inputs:
    """Everything the frozen model reads, saved between runs. A failed request costs that source, never the forecast: every site has a time limit."""
    def __init__(self, sources, folder=None, clock=time.time, iowa=None, meteo=None, feed=None):
        self.dir, self.clock, self.sources = Path(folder or DIR / "live"), clock, set(sources)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.iowa, self.meteo, self.feed = iowa or Web(3, 2, 20), meteo or Web(.5, 2, 20), feed or K.Feed()
        z = self.read("state.json", {})
        self.until, self.tried, self.began = z.get("until", {}), {}, 0.0
        self.feed.bul |= z.get("bulletins", {})  # its own copy: the weather desk writes its file from another process
        self.guesses, self.obs = self.frame("guesses", COLS), self.frame("obs", OBS)

    def read(self, name, default):
        try:
            return json.loads((self.dir / name).read_text())
        except (OSError, ValueError):
            return default

    def frame(self, name, cols):
        p = self.dir / f"{name}.parquet"
        return pd.read_parquet(p) if p.exists() else pd.DataFrame(columns=cols)

    def add(self, rows, obs=False):
        if rows:
            new, old = pd.DataFrame(rows, columns=OBS if obs else COLS), self.obs if obs else self.guesses
            x = (pd.concat([old, new]) if len(old) else new).drop_duplicates(["station", "t"] if obs else ["source", "station", "day", "issued"], keep="last")
            if obs:
                self.obs = x[x.t > self.clock() - (BACK + 3) * 86400]
            else:
                self.guesses = x[x.issued > self.clock() - (BACK + 4) * 86400]

    def save(self):
        for name, x in (("guesses", self.guesses), ("obs", self.obs)):
            tmp = self.dir / f"{name}.tmp"
            x.to_parquet(tmp)
            tmp.replace(self.dir / f"{name}.parquet")
        old = self.clock() - (BACK + 4) * 86400
        tmp = self.dir / "state.tmp"
        tmp.write_text(json.dumps(dict(until=self.until, bulletins={k: v for k, v in self.feed.bul.items() if int(k.split("|")[0]) > old})))
        tmp.replace(self.dir / "state.json")

    def since(self, key, f, obs=False):
        """Ask for what is new since the last answer, twelve hours overlapping, and remember how far it got."""
        now = int(self.clock())
        if now - self.tried.get(key, 0) < 600:
            return
        self.tried[key] = now
        try:
            self.add(f(max(self.until.get(key, 0) - 12 * H, now - (BACK + 2) * 86400), now), obs)
            self.until[key] = now
        except (RuntimeError, httpx.HTTPError, ValueError, KeyError, zipfile.BadZipFile) as e:
            say("input failed:", key, type(e).__name__, str(e)[:100])

    def limit(self, until):
        for w in (self.iowa, self.meteo):
            w.limit(until)

    def slow(self, when, day, until):
        """Inputs that are out well before the decision, for the market day and the days behind it."""
        self.began = int(self.clock())
        self.limit(until)
        self.basics(day)
        self.early(when, day)
        self.changing(when, day)
        self.save()

    def late(self, when, day, until):
        """The last look: the hourly guidance that helps most, then what may still have changed, then whatever failed the first time."""
        self.limit(until)
        self.tried = {}
        for s in STATIONS if "lav" in self.sources else []:
            self.guidance("lav", s)
        self.changing(when, day)
        self.early(when, day)
        self.basics(day)
        self.save()

    def basics(self, day):
        """The contract list and the final highs of past days. Whatever fails here is asked for again in the last look."""
        for name, f in (("contracts", self.feed.days), ("past highs", lambda: self.feed.bias(day))):
            try:
                f()
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as e:
                say("input failed:", name, type(e).__name__, str(e)[:100])

    def guidance(self, m, s):
        self.since(f"{m} {s}", lambda a, b: mos_rows(m, s, mos_text(self.iowa, m, s, a, b)))

    def early(self, when, day):
        """Each of these once per decision, unless it failed."""
        due = lambda key: self.until.get(key, 0) < self.began
        if "ifs" in self.sources:
            have = {(d, i) for d, i in zip(self.guesses.day[self.guesses.source == "ifs"], self.guesses.issued[self.guesses.source == "ifs"])}
            for d in W.days(day - dt.timedelta(BACK), day):
                run = W.utc(d, RUNS["ifs"][1 if when == "evening" else 2])
                if (str(d), run) not in have and run + 5 * H < self.clock() and not stop.is_set():
                    self.since(f"ifs {when} {d}", lambda a, b, d=d: get_ifs(self.meteo, when, d))
                    self.until.pop(f"ifs {when} {d}", None)
        if self.sources & set(OLD) and due("old"):
            self.since("old", lambda a, b: get_old(self.meteo, W.days(max(K.day_of(a), day - dt.timedelta(BACK)), day)))
        for m in ("lav", "gfs"):
            for s in STATIONS if m in self.sources else []:
                if due(f"{m} {s}"):
                    self.guidance(m, s)

    def changing(self, when, day):
        """Inputs that may still change shortly before the decision."""
        if "obs" in self.sources and when == "morning":
            for s in STATIONS:
                self.since(f"obs {s}", lambda a, b, s=s: obs_rows(s, obs_text(self.iowa, s, a, b)), obs=True)
        if "pfm" in self.sources:
            for o in sorted(set(OFFICE.values())):
                self.since(f"pfm {o}", lambda a, b, o=o: pfm_all(o, pfm_zip(self.iowa, o, a, b)))

    def bulletins(self, when, days):
        old = pd.read_parquet(W.DIR / "nbm.parquet")
        old = old[(old.when == when) & old.day.between(str(days[0]), str(days[-1]))][["when", "day", "station", "f", "sd", "posted"]]
        have = set(zip(old.day, old.station))
        got = self.feed.bulletins([(d, K.TESTED[when], s) for d in days for s in STATIONS if (str(d), s) not in have])
        return pd.concat([old, pd.DataFrame([(when, str(d), s, *b) for (d, _, s), b in got.items()], columns=old.columns)])

    def table(self, when, day):
        """The market day's rows, built by the same code as the validation."""
        days = W.days(day - dt.timedelta(BACK), day)
        nbm = self.bulletins(when, days)
        if self.feed.highs:  # no download at the decision: a missing high shortens the history, which the row shows
            self.feed.high_at = (K.day_of(self.clock()), self.clock())
        self.feed.bias(day)
        h = pd.DataFrame([(SERIES[s], str(d), self.feed.highs.get(f"{SERIES[s]}|{d}", np.nan) if d <= day - dt.timedelta(2) else np.nan) for d in days for s in STATIONS],
                         columns=["series", "day", "high"])
        g = self.guesses[self.guesses.source.str.split("|").str[0].isin(self.sources)] if len(self.guesses) else self.guesses
        x = table(when, nbm, h, g, self.obs, days)
        return x[x.day == str(day)].reset_index(drop=True)


class Log:
    """What has been saved. A contract is saved once per decision, also after a restart."""
    def __init__(self, path):
        self.path, self.done = Path(path), set()
        for l in self.path.read_text().splitlines() if self.path.exists() else []:
            try:
                e = json.loads(l)
                self.done.add((e["ticker"], e["when"]))
            except (ValueError, KeyError, TypeError):
                pass  # a line cut off by a crash was never a full record

    def full(self):
        if self.path.exists() and self.path.stat().st_size > CAP:
            return "the log has reached 100 MB"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return "less than 20 GB of disk is free" if shutil.disk_usage(self.path.parent).free < FREE else ""

    def add(self, rows):
        rows = [r for r in rows if (r["ticker"], r["when"]) not in self.done]
        if rows:
            append(self.path, rows, sync=True)
            self.done |= {(r["ticker"], r["when"]) for r in rows}
        return len(rows)


def version(frozen):
    return hashlib.sha256(Path(__file__).read_bytes() + json.dumps(frozen, sort_keys=True).encode()).hexdigest()[:12]


def forecast(inputs, models, tag, when, day):
    """One row per open contract of the market day: version 1, version 2 and Kalshi's quote, read last."""
    if not inputs.feed.listed:
        inputs.feed.days()
    x, m = inputs.table(when, day), models[when]
    if not len(x):
        return []
    v1 = {s: next((r for r in rs if r["off"] == K.TESTED[when]), None) for (_, s), rs in K.forecasts(inputs.feed, [day]).items()}
    mu, k = m.predict(x)
    x = x.assign(mu2=mu, k2=k).set_index("station")
    cs = {t: c for t, c in inputs.feed.contracts().items() if c["day"] == day and W.CITY[c["series"].removeprefix("KXHIGH")][0] in x.index and c["opened"] < decision(when, day)}
    out, num = [], lambda v: None if v is None or not np.isfinite(v) else round(float(v), 4)
    for t, c in cs.items():
        s = W.CITY[c["series"].removeprefix("KXHIGH")][0]
        row, a = x.loc[[s]].reset_index(), v1.get(s)
        one = row.assign(kind=c["kind"], lo=np.nan if c["lo"] is None else float(c["lo"]), hi=np.nan if c["hi"] is None else float(c["hi"]))
        got = [z for z in ("nbm", *used(m.variant)) if np.isfinite(row[z].iloc[0])] + (["obs"] if "obs" in m.variant and np.isfinite(row.floor.iloc[0]) else [])
        out.append(dict(ticker=t, event=c["event"], when=when, day=str(day), station=s, kind=c["kind"], lo=c["lo"], hi=c["hi"], bid=c["bid"], ask=c["ask"], quote_ts=c["quote_ts"],
                        v1=num(K.chance(inputs.feed.model[when], c["kind"], c["lo"], c["hi"], a["mu"], a["k"])) if a else None, v2=num(chances(m, one)[0]), high1=num(a["mu"]) if a else None,
                        high2=num(max(row.mu2.iloc[0], row.floor.iloc[0]) if "obs" in got else row.mu2.iloc[0]), floor=num(row.floor.iloc[0]), gap=num(row.gap.iloc[0]), sources=got,
                        history={z: int(row[f"n_{z}"].fillna(0).iloc[0]) for z in got if z != "obs"}, decision=decision(when, day), model=tag))
    return out


def step(log, make, when, day, clock=time.time):
    """Save the open decision. Nothing is written before it or once its 15 minutes are over, also if the forecast took too long."""
    t = decision(when, day)
    if not t <= clock() < t + WINDOW_S:
        return 0, ""
    if why := log.full():
        return 0, why
    if any(d == when and f"-{day:%y%b%d}-".upper() in k for k, d in log.done) and clock() < t + WINDOW_S - 120:
        return 0, ""  # already saved; one more look near the end catches contracts or cities that were late
    rows, now = make(when, day), clock()
    if not rows:
        return 0, f"nothing to save yet for {when} {day}: no bulletin or no open contracts"
    if now >= t + WINDOW_S:
        return 0, "the forecast was ready too late, so nothing was saved"
    return log.add([r | dict(logged=round(now, 1)) for r in rows if t <= r["quote_ts"] < t + WINDOW_S]), ""


def frozen_models():
    z = json.loads(REPORT.read_text())["frozen"]
    return {w: Model.read(z[w]) for w in W.WHEN}, version(z)


def start_live():
    models, tag = frozen_models()
    return Inputs({s for m in models.values() for s in used(m.variant) if s not in GONE} | ({"obs", "ifs"} if any("obs" in m.variant for m in models.values()) else set())), models, tag


def run():
    inputs, models, tag = start_live()
    log, last, ready = Log(LOG), "", {}
    say("logging to", LOG, "with", len(log.done), "rows so far; model", tag)
    while not stop.is_set():
        n, why = 0, ""
        try:
            now, (t, when, day) = time.time(), upcoming(time.time())
            if (t, "slow") not in ready and t - now <= PREP_S:  # not at every start: Iowa stops answering after a few full downloads in an hour
                ready[t, "slow"] = 1
                inputs.slow(when, day, max(t - FINAL_S, now + 60))
            elif 0 < t - now <= FINAL_S and (t, "late") not in ready:
                ready[t, "late"] = 1
                inputs.late(when, day, t - 20)
            elif now >= t:
                n, why = step(log, lambda w, d: forecast(inputs, models, tag, w, d), when, day)
        except Exception as e:  # keep going, but show it
            why = f"{type(e).__name__}: {str(e)[:200]}"
        if n:
            say(n, "rows saved")
            inputs.save()
        if why and why != last and not stop.is_set():
            say(why)
        last = why
        stop.wait(TICK)


def once(which=None):
    """Save the decision if one is open. Otherwise rehearse the latest past one on today's quotes and save nothing."""
    inputs, models, tag = start_live()
    now, (t, when, day) = time.time(), upcoming(time.time())
    if now >= t:
        inputs.slow(when, day, t + WINDOW_S - 180)
        return say(*step(Log(LOG), lambda w, d: forecast(inputs, models, tag, w, d), when, day), "(rows saved, reason)")
    today = K.day_of(now)
    t, when, day = max((decision(w, d), w, d) for d in W.days(today - dt.timedelta(1), today + dt.timedelta(1)) for w in ([which] if which else W.WHEN) if decision(w, d) <= now)
    inputs.slow(when, day, now + 1800)
    rows = forecast(inputs, models, tag, when, day)
    say(f"No decision is open. Rehearsal of {when} {day}, not saved: {len(rows)} contracts in {len({r['station'] for r in rows})} cities.")
    for r in {r["station"]: r for r in rows}.values():
        print(json.dumps(r))
    return rows


def main(cmd, which=None):
    if cmd == "stop":
        return print("stopping" if pid.stop(PID, "weather_v2") else "not running")
    if not pid.claim(PID, "weather_v2"):  # one writer at a time, `once` included
        sys.exit("Already running.")
    try:
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: stop.set())
        once(which) if cmd == "once" else run()
    finally:
        pid.release(PID)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["fetch"] and a[1:] in (["ifs"], ["iowa"], ["global"]):
        fetch(a[1])
    elif a in (["run"], ["once"], ["once", "evening"], ["once", "morning"], ["stop"]):
        main(*a)
    elif len(a) == 1 and a[0] in ("tune", "validate", "freeze"):
        dict(tune=tune, validate=validate, freeze=freeze)[a[0]]()
    else:
        sys.exit(__doc__)
