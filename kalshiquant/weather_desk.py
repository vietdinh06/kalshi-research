"""Live daily high-temperature forecasts for the Weather page and play-money signals, from the frozen model in weather.py. Public data, no orders.
python -m kalshiquant.weather_desk          one live look; writes data/state/weather.json
python -m kalshiquant.weather_desk freeze   write the model, once
python -m kalshiquant.weather_desk check    recent tested days: live inputs against the test's

The test did not pass. Rules and result: docs/EXPERIMENT_LOG.md, "Daily high temperature"."""
import datetime as dt, json, re, sys, time, warnings
from concurrent.futures import ThreadPoolExecutor
import httpx, numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from . import weather as W
from .config import ROOT, STATE
from .kalshi import Kalshi, Limiter
warnings.filterwarnings("ignore")

FROZEN, SAVED, PAGE = ROOT / "reports" / "weather_frozen.json", W.DIR / "live.json", STATE / "weather.json"
EVERY, WINDOW_S, SPREAD = 300, 900, .10
LATE_H, MIN_DAYS = 17, 10   # local standard hour after which the high has usually happened; days of recent misses the correction needs
# Bulletins for a market day: (hours from 00:00 UTC of that day to the run, correction used)
RUNS = ((-12, "evening"), (-6, "evening"), (0, "evening"), (6, "evening"), (12, "morning"))
TESTED = {"evening": -6, "morning": 12}
PLACE = dict(NY="New York", CHI="Chicago", AUS="Austin", MIA="Miami", DEN="Denver", LAX="Los Angeles", PHIL="Philadelphia", TSFO="San Francisco", TSEA="Seattle",
             TPHX="Phoenix", THOU="Houston", TDC="Washington DC", TDAL="Dallas", TBOS="Boston", TATL="Atlanta", TLV="Las Vegas", TMIN="Minneapolis",
             TNOLA="New Orleans", TOKC="Oklahoma City", TSATX="San Antonio")
RULE = ("At 21:00 UTC the day before and 15:00 UTC on the day, combines the Kalshi price with a weather-model forecast of each city's high, "
        "and bets when that leaves more than 2 cents after fees. In testing this almost never happened.")
NOTE = ("Play money. This rule did not pass its test: 10 bets in 89 days returned -4.8% (99% range -46.6% to +33.1%). Betting the weather model alone lost "
        "10.8% in the evening and 23.3% in the morning. Kalshi's prices were clearly more accurate than the model.")
RESULT = ("Did not pass. Over 89 days and 20 cities, Kalshi's prices were more accurate than this weather model: its error was 30% larger the evening before and 42% larger "
          "in the morning. Betting on the model alone lost money.")
PAGE_NOTE = ("Our model turns NOAA's National Blend forecast into chances. It does not use temperatures measured today, except to rule out ranges already passed. "
             "Where it disagrees with Kalshi, trust Kalshi. "
             "The highest so far comes from public station reports and can miss a short peak. Once a day's high has probably happened, chances are no longer shown. "
             "Forecasts from the 12:00 UTC run of the day before are early and were not tested.")
EXACT = re.compile(r"\sT([01])(\d{3})[01]\d{3}\b")   # tenths of a degree Celsius in the hourly report
SIX = re.compile(r"RMK.*\s1([01])(\d{3})\b")          # highest of the last six hours, in reports near 00, 06, 12 and 18 UTC
stamp = lambda s: pd.Timestamp(s).timestamp()
hour = lambda now: time.gmtime(now).tm_hour


# ---------- the frozen model
def freeze():
    if FROZEN.exists():
        sys.exit("Already frozen.")
    b = W.misses(W.available(pd.read_parquet(W.DIR / "nbm.parquet")), pd.read_parquet(W.DIR / "highs.parquet"))
    x = W.panel(W.FINAL - dt.timedelta(1))  # the price step of the final test: fitted before the final period
    out = {}
    for w in W.WHEN:
        out[w] = pack(b[(b.when == w) & b.miss.notna()])
        t = x[x.when == w]
        m = LogisticRegression(C=1.0).fit(np.c_[W.lg(t.mid.values), W.lg(t.pm.values) - W.lg(t.mid.values)], t.y)
        out[w]["blend"] = [float(m.intercept_[0]), *map(float, m.coef_[0])]
    FROZEN.write_text(json.dumps(dict(fitted=time.strftime("%Y-%m-%d"), forecast_fitted_on="2025-06-01 to 2026-12-28", blend_fitted_on="2026-02-11 to 2026-09-30", when=out)))
    print("wrote", FROZEN, {w: out[w]["blend"] for w in out})


def pack(tr):
    """weather.spread_model is linear in its inputs, so its answers at a few points give every number needed."""
    st = [s for s, _ in W.CITY.values()]
    probe = lambda bias, lsd: pd.DataFrame(dict(station=st, f=0.0, bias=bias, lsd=lsd))
    mu0, k0, z = W.spread_model(tr, probe(0.0, 0.0))
    mu1, k1, _ = W.spread_model(tr, probe(1.0, 1.0))
    return dict(shift=dict(zip(st, map(float, mu0))), bias=float(mu1[0] - mu0[0]), scale=dict(zip(st, map(float, np.log(k0)))), lsd=float(np.log(k1[0] / k0[0])),
                z=[round(float(v), 5) for v in z[::max(1, len(z) // 1500)]])


def centre(m, station, f, sd, bias):
    return f + m["shift"][station] + m["bias"] * bias, float(np.exp(m["scale"][station] + m["lsd"] * np.log(max(sd, .5))))


def chance(m, kind, lo, hi, mu, k):
    num = lambda v: np.array([np.nan if v is None else float(v)])
    return float(W.chance(np.array([kind]), num(lo), num(hi), np.array([mu]), np.array([k]), np.array(m["z"]))[0])


def blended(c, mid, ours):
    return float(1 / (1 + np.exp(-(c[0] + c[1] * W.lg(mid) + c[2] * (W.lg(ours) - W.lg(mid))))))


def quantile(m, mu, k, q):
    g = np.linspace(-8, 8, 1601)
    return float(mu + k * np.interp(q, W.cdf(g, np.array(m["z"])), g))


# ---------- live inputs
class Feed:
    def __init__(self, api=None, http=None, clock=time.time):
        if api is None:
            api = Kalshi()
            api.lim = Limiter(.3, .1, .3)
        self.api, self.clock = api, clock
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": "weather-research-client"}, limits=httpx.Limits(max_connections=8))
        self.model = json.loads(FROZEN.read_text())["when"]
        old = json.loads(SAVED.read_text()) if SAVED.exists() else {}
        self.bul, self.highs = old.get("bulletins", {}), old.get("highs", {})
        self.high_at, self.kept, self.listed, self.listed_at, self.seen, self.guess = (None, 0.0), {}, {}, 0.0, {}, {}

    def save(self):
        keep = W.utc(day_of(self.clock()) - dt.timedelta(45))
        self.bul = {k: v for k, v in self.bul.items() if int(k.split("|")[0]) >= keep}
        put(SAVED, dict(bulletins=self.bul, highs=self.highs))

    def bulletin(self, day, off, station):
        """[maximum, spread, posted] of one run for one market day, or None if it is not out yet. Kept once read."""
        run, now = W.utc(day, off), self.clock()
        key = f"{run}|{station}|{day}"
        if key in self.bul:
            b = self.bul[key]
        elif now < run + 1800:
            return None
        else:
            r = time.gmtime(run)
            got = W.block(self.http, f"blend.{r.tm_year}{r.tm_mon:02d}{r.tm_mday:02d}/{r.tm_hour:02d}/text/blend_nbstx.t{r.tm_hour:02d}z", "K" + station, self.guess.get(station, 0))
            if got is None:
                return None
            self.guess[station] = got[1]
            name, t, f, sd = W.parse_nbs(got[0], day)
            if name != "K" + station or t != run:
                raise ValueError(f"wrong bulletin for {key}")
            b = self.bul[key] = [f, sd, got[2]]
        return b if b[2] <= now else None

    def bulletins(self, wants):
        """{(day, off, station): bulletin} for the ones that are out. The first station shows whether a run is out before the rest are asked for."""
        out, runs = {}, {}
        for d, o, s in wants:
            runs.setdefault((d, o), []).append(s)
        with ThreadPoolExecutor(6) as ex:
            for (d, o), ss in runs.items():
                first = self.quiet(d, o, ss[0])
                if first is None and len(ss) > 1 and self.quiet(d, o, ss[1]) is None:
                    continue
                for s, b in zip(ss, ex.map(lambda s: self.quiet(d, o, s), ss)):
                    if b:
                        out[d, o, s] = b
        return out

    def quiet(self, *a):
        try:
            return self.bulletin(*a)
        except (httpx.HTTPError, RuntimeError, ValueError, StopIteration, AssertionError) as e:
            print(time.strftime("%F %T"), "bulletin", a[0], a[1], a[2], type(e).__name__, flush=True)

    def bias(self, day):
        """{(when, station): average miss of the last 30 days}, by the test's own code. Highs are used up to two days before `day`."""
        last = day - dt.timedelta(2)
        today = day_of(self.clock())
        got = lambda d: all(f"KXHIGH{c}|{d}" in self.highs for c in W.CITY)
        # Once a day, and hourly until every city has a final value for yesterday, which tomorrow's evening forecast uses.
        if self.high_at[0] != today or not got(today - dt.timedelta(1)) and self.clock() - self.high_at[1] > 3600:
            h = W.highs(today - dt.timedelta(45), today - dt.timedelta(1))
            self.highs = {f"{r.series}|{r.day}": float(r.high) for r in h.itertuples() if r.high is not None and np.isfinite(r.high)}
            self.high_at, self.kept = (today, self.clock()), {}
        if day in self.kept:
            return self.kept[day]
        past = W.days(day - dt.timedelta(32), last)
        stations = [s for s, _ in W.CITY.values()]
        old = pd.read_parquet(W.DIR / "nbm.parquet")
        have = {(r.when, r.day, r.station): (r.f, r.sd, r.posted) for r in old[old.day >= str(past[0])].itertuples()}
        need = [(d, TESTED[w], s) for w in W.WHEN for d in past for s in stations if (w, str(d), s) not in have]
        for (d, o, s), b in self.bulletins(need).items():
            have["evening" if o < 0 else "morning", str(d), s] = tuple(b)
        rows = [(w, d, s, *v) for (w, d, s), v in have.items() if str(past[0]) <= d <= str(last)]
        b = W.available(pd.DataFrame(rows, columns="when day station f sd posted".split()))
        b = pd.concat([b, pd.DataFrame([(w, str(day), s, 0.0, 1.0, 0.0) for w in W.WHEN for s in stations], columns=b.columns)])
        names = {s: "KXHIGH" + c for c, (s, _) in W.CITY.items()}
        h = pd.DataFrame([(names[s], str(d), self.highs.get(f"{names[s]}|{d}", np.nan) if d <= last else np.nan) for d in (*past, day) for s in stations], columns=["series", "day", "high"])
        known = b[b.day != str(day)].merge(h.assign(station=h.series.str.removeprefix("KXHIGH").map(lambda c: W.CITY[c][0])), on=["station", "day"]).dropna(subset=["high"]).groupby(["when", "station"]).size()
        x = W.misses(b, h)
        x = x[x.day == str(day)]
        # weather.misses fills an unknown average with zero, so a thin history is refused here instead
        self.kept[day] = {(r.when, r.station): float(r.bias) for r in x.itertuples() if known.get((r.when, r.station), 0) >= MIN_DAYS}
        return self.kept[day]

    def observed(self, series, day):
        """Highest temperature since local standard midnight, in whole degrees F, or None. Readings are kept for ten minutes."""
        now, (a, b) = self.clock(), W.day_bounds(day, series)
        if now < a:
            return None
        k = (series, day)
        if k not in self.seen or now - self.seen[k][0] > 540:
            iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))
            try:
                r = self.http.get(f"https://api.weather.gov/stations/K{W.CITY[series.removeprefix('KXHIGH')][0]}/observations", params=dict(start=iso(a), end=iso(min(now, b)), limit=500)).raise_for_status()
                self.seen[k] = (now, hottest(r.json()["features"], a, b))
            except (httpx.HTTPError, KeyError, ValueError):
                self.seen.setdefault(k, (0.0, None))
        return self.seen[k][1]

    def days(self):
        """Market days with open contracts. The list is refreshed hourly and when the next day's markets open."""
        now = self.clock()
        if now - self.listed_at > 3600 or hour(now) == 15 and hour(self.listed_at) != 15:
            got = {}
            for c in W.CITY:
                for m in self.api.pages("/markets", "markets", limit=1000, series_ticker="KXHIGH" + c, status="open"):
                    if d := day_in(m["event_ticker"]):
                        got[m["ticker"]] = dict(series="KXHIGH" + c, day=d, kind=m["strike_type"], lo=m.get("floor_strike"), hi=m.get("cap_strike"), label=m["yes_sub_title"],
                                                closes=stamp(m["close_time"]), opened=stamp(m["open_time"]), event=m["event_ticker"])
            self.listed, self.listed_at = got, now
        return sorted({c["day"] for c in self.listed.values()})

    def contracts(self):
        """{ticker: contract} with fresh prices."""
        out, t = {}, list(self.listed)
        for i in range(0, len(t), 100):
            sent = self.clock()  # before the request, so a quote is never called newer than it is
            for m in (self.api.get("/markets", tickers=",".join(t[i:i + 100]), limit=1000) or {"markets": []})["markets"]:
                if m["status"] == "active" and m["ticker"] in self.listed:
                    out[m["ticker"]] = self.listed[m["ticker"]] | dict(bid=float(m.get("yes_bid_dollars") or 0), ask=float(m.get("yes_ask_dollars") or 0), quote_ts=sent)
        return out


def hottest(features, a, b):
    best = None
    for f in features:
        p = f["properties"]
        v, t = (p.get("temperature") or {}).get("value"), stamp(p["timestamp"])
        if v is None or not a <= t < b or (p["temperature"].get("qualityControl") or "V") in ("X", "Q"):
            continue
        raw, tenth = p.get("rawMessage") or "", lambda m: int(m[2]) / 10 * (-1 if m[1] == "1" else 1)
        if m := EXACT.search(raw):
            v = tenth(m)
            if (six := SIX.search(raw)) and t - 6 * 3600 >= a - 900:  # not if part of those six hours was the day before
                v = max(v, tenth(six))
        elif float(v).is_integer():
            v -= .5  # readings between the hours are whole degrees Celsius, so take the lowest temperature they can mean
        best = v if best is None else max(best, v)
    return None if best is None else int(np.floor(best * 9 / 5 + 32 + .4))  # just under half a degree, so rounding never claims a degree not reached


def day_of(now):
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).date()


def day_in(event):
    try:
        return dt.datetime.strptime(event.split("-")[-1], "%y%b%d").date()
    except ValueError:
        return None


# ---------- one pass
def forecasts(feed, days):
    """{(day, station): [run forecasts, oldest first]}: each {off, when, posted, mu, k}."""
    stations = [s for s, _ in W.CITY.values()]
    got = feed.bulletins([(d, o, s) for d in days for o, _ in RUNS for s in stations])
    bias, out = {d: feed.bias(d) for d in days}, {}
    for d in days:
        for s in stations:
            for o, w in RUNS:
                b, a = got.get((d, o, s)), bias[d].get((w, s))
                if b and a is not None:
                    mu, k = centre(feed.model[w], s, b[0], b[1], a)
                    out.setdefault((d, s), []).append(dict(off=o, when=w, posted=b[2], mu=mu, k=k, f=b[0], sd=b[1], bias=a))
    return out


def beyond(c, seen):
    """A range the day has already passed."""
    return seen is not None and c["kind"] != "greater" and seen > (c["hi"] - 1 if c["kind"] == "less" else c["hi"])


def city(feed, series, day, runs, cs, seen, now):
    """One city and day for the page. Chances come from the newest bulletin, limited to highs not yet ruled out."""
    r, m = runs[-1], feed.model[runs[-1]["when"]]
    late = now >= W.day_bounds(day, series)[0] + LATE_H * 3600
    p = {t: 0.0 if beyond(c, seen) else chance(m, *possible(c, seen), r["mu"], r["k"]) for t, c in cs.items()}
    total = sum(p.values())
    show = not late and total > .02
    bins = [dict(ticker=t, label=c["label"], chance=p[t] / total if show and seen is not None else p[t] if show else None,
                 market_chance=(c["bid"] + c["ask"]) / 2 if 0 <= c["bid"] < c["ask"] <= 1 and c["ask"] > 0 else None, bid=c["bid"], ask=c["ask"])
            for t, c in sorted(cs.items(), key=lambda x: (x[1]["lo"] if x[1]["lo"] is not None else -999))]
    top = lambda v: v if seen is None else max(v, seen)
    state = "the high has probably happened" if late else "early" if r["off"] == RUNS[0][0] else "live"
    return dict(city=PLACE[series.removeprefix("KXHIGH")], station="K" + W.CITY[series.removeprefix("KXHIGH")][0], day=str(day), forecast_high=round(top(r["mu"]), 1),
                low80=round(top(quantile(m, r["mu"], r["k"], .1)), 1), high80=round(top(quantile(m, r["mu"], r["k"], .9)), 1), observed_so_far=seen, updated=now, forecast_ts=r["posted"],
                state=state, bins=bins, history=[dict(ts=x["posted"], forecast_high=round(x["mu"], 1)) for x in runs])


def possible(c, seen):
    """The part of a range still possible as (kind, low, high): a high already reached rules out everything below it."""
    k, lo, hi = c["kind"], c["lo"], c["hi"]
    if seen is None or k == "greater" and seen <= lo:
        return k, lo, hi
    return ("greater", seen - 1, None) if k == "greater" else ("between", max(lo, seen), hi) if k == "between" else ("between", seen, hi - 1)


def rows(feed, cs, fc, seen, now):
    """Signals, only in the 15 minutes after a tested decision time and only from the bulletin that decision used."""
    out = []
    for t, c in cs.items():
        base = W.utc(c["day"])
        w = next((w for w, (h, _, _) in W.WHEN.items() if 0 <= now - base - h * 3600 < WINDOW_S), None)
        s = W.CITY[c["series"].removeprefix("KXHIGH")][0]
        r = next((x for x in fc.get((c["day"], s), []) if w and x["off"] == TESTED[w]), None)
        if not r or r["posted"] > base + W.WHEN[w][0] * 3600 or beyond(c, seen.get((c["series"], c["day"]))) or now >= c["closes"]:
            continue
        if not (0 < c["bid"] < c["ask"] < 1 and c["ask"] - c["bid"] <= SPREAD + 1e-9):
            continue
        m, mid = feed.model[w], (c["bid"] + c["ask"]) / 2
        ours, name = chance(m, c["kind"], c["lo"], c["hi"], r["mu"], r["k"]), PLACE[c["series"].removeprefix("KXHIGH")]
        date = f"{c['day']:%b} {c['day'].day}"
        out.append(dict(ticker=t, title=f"{name} high on {date}: {c['label']}", plain=f"{name}'s high on {date} is {c['label']}", plain_no=f"{name}'s high on {date} is not {c['label']}",
                        chance=blended(m["blend"], mid, ours), bid=c["bid"], ask=c["ask"], quote_ts=c["quote_ts"], forecast_ts=base + W.WHEN[w][0] * 3600, event=c["event"], closes=c["closes"],
                        why=f"The weather model expects {r['mu']:.0f}°F and alone gives {100 * ours:.0f}%. The rule leans mostly on Kalshi's {100 * mid:.1f}%."))
    return out


_feed = None


def signals(feed=None, page=None):
    global _feed
    if feed is None:
        feed = _feed = _feed or Feed()
        page = page or PAGE
    days = feed.days()
    fc = forecasts(feed, days) if days else {}
    cs = feed.contracts()  # after the slow downloads, so that prices are fresh
    keys = sorted({(c["series"], c["day"]) for c in cs.values()}, key=lambda k: (k[1], list(W.CITY).index(k[0].removeprefix("KXHIGH"))))
    with ThreadPoolExecutor(5) as ex:
        seen = dict(zip(keys, ex.map(lambda k: feed.observed(*k), keys)))
    now, cities = feed.clock(), []
    for s, d in keys:
        mine = {t: c for t, c in cs.items() if (c["series"], c["day"]) == (s, d)}
        if (r := fc.get((d, W.CITY[s.removeprefix("KXHIGH")][0]))) and now < W.day_bounds(d, s)[1]:
            cities.append(city(feed, s, d, r, mine, seen[s, d], now))
    if page:
        put(page, dict(ts=now, note=PAGE_NOTE, cities=cities, accuracy=dict(passed=False, text=RESULT)))
        feed.save()
    return dict(ts=now, name="weather", rule=RULE, note=NOTE, every=EVERY, rows=rows(feed, cs, fc, seen, now))


def put(path, o):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, allow_nan=False))
    tmp.replace(path)


# ---------- check against the test
def check(n=3):
    """Downloads the last tested days again through the live path, as at each decision time, and compares every input and forecast with the test's."""
    test = W.misses(W.available(pd.read_parquet(W.DIR / "nbm.parquet")), pd.read_parquet(W.DIR / "highs.parquet"))
    feed, worst, count = Feed(), dict(f=0.0, sd=0.0, bias=0.0, posted=0.0, mu=0.0, k=0.0), 0
    feed.bul, gap, missing = {}, 0.0, 0
    x = W.panel(W.END)
    price = pd.concat([x[(x.when == w) & (x.day >= W.FINAL)].assign(p=W.blend(x[(x.when == w) & (x.day < W.FINAL)], x[(x.when == w) & (x.day >= W.FINAL)], "price + model")) for w in W.WHEN])
    for day in W.days(W.END - dt.timedelta(n - 1), W.END):
        for w, (h, _, _) in W.WHEN.items():
            feed.clock = lambda t=W.utc(day, h): t
            got = forecasts(feed, [day])
            for r in test[(test.day == str(day)) & (test.when == w)].itertuples():
                x = next((x for x in got.get((day, r.station), []) if x["off"] == TESTED[w]), None)
                if x is None or x is not got[day, r.station][-1]:
                    print("MISSING or not the newest", day, w, r.station)
                    continue
                mu, k = centre(feed.model[w], r.station, r.f, r.sd, r.bias)
                for name, a, b in (("f", x["f"], r.f), ("sd", x["sd"], r.sd), ("bias", x["bias"], r.bias), ("posted", x["posted"], r.posted), ("mu", x["mu"], mu), ("k", x["k"], k)):
                    worst[name] = max(worst[name], abs(a - b))
                count += 1
            q = price[(price.day == day) & (price.when == w)]
            cs = {x.ticker: dict(series=x.series, day=day, kind=x.strike_type, lo=x.floor_strike, hi=x.cap_strike, label="", closes=W.utc(day, 40), event=x.event_ticker, bid=x.bid, ask=x.ask,
                                 quote_ts=W.utc(day, h)) for x in q.itertuples()}
            mine = {x["ticker"]: x["chance"] for x in rows(feed, cs, got, {}, W.utc(day, h))}
            both = q[q.ticker.isin(mine)]
            missing += len(q) - len(both)
            gap = max(gap, (both.p - both.ticker.map(mine)).abs().max())
            print(day, w, "cities compared so far", count, "contracts", len(both), flush=True)
    print("largest differences:", {k: round(v, 6) for k, v in worst.items()})
    print(f"largest difference in the final chance, given the test's prices: {gap:.5f} (the test's model was refitted monthly); contracts missing: {missing}")


if __name__ == "__main__":
    W.DIR.mkdir(exist_ok=True)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "look"
    if cmd == "look":
        d = signals()
        page = json.loads(PAGE.read_text())
        print(len(d["rows"]), "signal rows;", len(page["cities"]), "city days")
        for c in page["cities"]:
            print(c["day"], c["city"], c["forecast_high"], (c["low80"], c["high80"]), "so far", c["observed_so_far"], c["state"],
                  " ".join(f"{b['label']}:{'-' if b['chance'] is None else round(b['chance'], 2)}/{'-' if b['market_chance'] is None else round(b['market_chance'], 2)}" for b in c["bins"]))
    else:
        {"freeze": freeze, "check": check}[cmd]()
