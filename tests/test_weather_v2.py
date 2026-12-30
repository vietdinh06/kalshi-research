import datetime as dt, json, time
from types import SimpleNamespace
import httpx, numpy as np, pandas as pd, pytest
from kalshiquant import weather as W, weather_v2 as V

DAY = dt.date(2026, 7, 15)
CUT = {w: V.decision(w, DAY) for w in W.WHEN}
ROW = lambda source, issued, known, guess=90.0: (source, "NYC", str(DAY), issued, known, guess, 80.0)
frame = lambda *rows: pd.DataFrame(rows, columns=V.COLS)
ts = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp())


# ---------- nothing published after the decision is used, source by source
@pytest.mark.parametrize("when", list(W.WHEN))
@pytest.mark.parametrize("source", list(V.RUNS))
def test_a_run_counts_only_from_its_publishing_time(source, when):
    wait, *at = V.RUNS[source]
    run = W.utc(DAY, at[when == "morning"])
    assert run + wait <= CUT[when]
    assert len(V.timely(frame(ROW(source, run, CUT[when])), when)) == 1
    assert len(V.timely(frame(ROW(source, run, CUT[when] + 1)), when)) == 0
    assert len(V.timely(frame(ROW(source, run + 6 * V.H, CUT[when] - 1)), when)) == 0  # another run than the planned one


@pytest.mark.parametrize("when", list(W.WHEN))
def test_local_office_forecasts(when):
    c = CUT[when]
    x = frame(ROW("pfm", c - 5000, c - 4100, 88), ROW("pfm", c - 901, c - 1, 91), ROW("pfm", c - 800, c + 100, 99))
    assert V.timely(x, when).guess.tolist() == [91]
    assert len(V.timely(frame(ROW("pfm", c - V.PFM_AGE, c - 80000)), when)) == 0


@pytest.mark.parametrize("source", list(V.OLD))
@pytest.mark.parametrize("when", list(W.WHEN))
def test_previous_runs_use_the_shortest_lead_that_was_out(source, when):
    a, b = W.day_bounds(DAY, "KXHIGHNY")
    hours = list(range(a - 7200, b + 7200, 3600))
    out_in_time = [t - 86400 + V.OLD_WAIT <= CUT[when] for t in hours]
    leads = {1: [10.0 if ok else 999.0 for ok in out_in_time], 2: [50.0] * len(hours)}
    r, = [r for r in V.old_rows(source, "NYC", hours, leads, [DAY]) if r[0].endswith(when)]
    # the evening cannot have the day-before value for the afternoon yet, the morning can
    assert r[5] == (50.0 if when == "evening" else 10.0) and r[4] <= CUT[when]
    x = frame((f"{source}|{when}", "NYC", str(DAY), 0, CUT[when] + 1, 90.0, np.nan))
    assert len(V.timely(x, when)) == 0
    other = "morning" if when == "evening" else "evening"
    assert len(V.timely(frame((f"{source}|{other}", "NYC", str(DAY), 0, 1, 90.0, np.nan)), when)) == 0


def test_readings_count_only_after_a_delay():
    c = CUT["morning"]
    obs = pd.DataFrame([("NYC", c - V.OBS_WAIT, 85.0, np.nan), ("NYC", c - V.OBS_WAIT + 1, 99.0, np.nan), ("NYC", W.utc(DAY, 5) - 60, 97.0, np.nan)], columns=V.OBS)
    assert V.reached(obs, "NYC", DAY, c)[0] == 85
    assert V.reached(obs[1:], "NYC", DAY, c) is None


def test_six_hour_highs_must_lie_inside_the_day():
    a = W.utc(DAY, 5)
    obs = pd.DataFrame([("NYC", a + 3600, 80.0, 95.0), ("NYC", a + 7 * 3600, 81.0, 84.0)], columns=V.OBS)
    assert V.reached(obs, "NYC", DAY, CUT["morning"])[0] == 84


def test_late_bulletins_are_dropped_and_recent_misses_stop_two_days_before():
    days = W.days(DAY - dt.timedelta(20), DAY)
    nbm = pd.DataFrame([("evening", str(d), "NYC", 80.0, 2.0, V.decision("evening", d)) for d in days], columns="when day station f sd posted".split())
    highs = pd.DataFrame([("KXHIGHNY", str(d), 83.0) for d in days], columns=["series", "day", "high"])
    f = lambda h, n=nbm: V.table("evening", n, h, frame(), pd.DataFrame(columns=V.OBS), days).set_index("day")
    base = f(highs)
    assert base.nbm[str(DAY)] == pytest.approx(80 + 3 * 19 / 29)
    late = highs.assign(high=np.where(highs.day >= str(DAY - dt.timedelta(1)), 120.0, highs.high))
    assert f(late).nbm[str(DAY)] == base.nbm[str(DAY)]
    assert str(DAY) not in f(highs, nbm.assign(posted=nbm.posted + 1)).index


# ---------- reading each source
def test_local_office_text_is_read_at_the_nearest_point():
    text = """
NYZ072-150800-
Central Park-New York NY
40.78N  73.97W Elev. 16 ft
301 PM EDT Mon Sep 14 2026

Date           09/14/26      Tue 09/15/26            Wed 09/16/26            Thu
EDT 3hrly     17 20 23 02 05 08 11 14 17 20 23 02 05 08 11 14 17 20 23 02 05 08
UTC 3hrly     21 00 03 06 09 12 15 18 21 00 03 06 09 12 15 18 21 00 03 06 09 12

Min/Max                      57          72          60          79          66
Temp          73 69 64 62 58 58 65 71 71 66 64 63 61 63 72 78 78 71 69 67 66 67

$$
NYZ178-150800-
JFK Airport-Queens NY
40.66N  73.78W Elev. 13 ft

Date           09/14/26      Tue 09/15/26            Wed 09/16/26            Thu
EDT 3hrly     17 20 23 02 05 08 11 14 17 20 23 02 05 08 11 14 17 20 23 02 05 08
UTC 3hrly     21 00 03 06 09 12 15 18 21 00 03 06 09 12 15 18 21 00 03 06 09 12

Min/Max                      57          99          60          99          66
$$
"""
    got = V.pfm_rows(text, ts("2026-09-14 19:01"), ["NYC", "MDW"])
    assert [(r[1], r[2], r[5]) for r in got] == [("NYC", "2026-09-15", 72.0), ("NYC", "2026-09-16", 79.0)]
    assert got[0][4] == ts("2026-09-14 19:16")


def test_a_table_that_starts_before_it_was_issued():
    text = """
Minneapolis-Hennepin MN
44.88N  93.22W Elev. 840 ft
156 PM CST Wed Feb 25 2026

Date             Wed 02/25/26            Thu 02/26/26            Fri 02/27/26
CST 3hrly     03 06 09 12 15 18 21 00 03 06 09 12 15 18 21 00 03 06 09 12 15 18
UTC 3hrly     09 12 15 18 21 00 03 06 09 12 15 18 21 00 03 06 09 12 15 18 21 00

Max/Min                      21          15          42          29          46
"""
    got = V.pfm_rows(text, ts("2026-02-25 19:56"), ["MSP"])
    assert [(r[2], r[5]) for r in got] == [("2026-02-25", 21.0), ("2026-02-26", 42.0), ("2026-02-27", 46.0)]
    assert V.pfm_rows(text.replace("02/26/26", "02/28/26"), ts("2026-02-25 19:56"), ["MSP"]) == []


def test_guidance_maximum_and_hourly_guidance():
    text = "runtime,ftime,model,n_x,tmp\n2026-07-14 12:00:00,2026-07-15 00:00:00,GFS,91,88\n2026-07-14 12:00:00,2026-07-15 12:00:00,GFS,70,72\n2026-07-14 12:00:00,2026-07-16 00:00:00,GFS,95,90\n"
    assert [(r[2], r[5], r[4] - r[3]) for r in V.mos_rows("gfs", "NYC", text)] == [("2026-07-14", 91.0, 6 * V.H), ("2026-07-15", 95.0, 6 * V.H)]
    run = ts("2026-07-14 18:00")
    at = lambda t: pd.Timestamp(t, unit="s").strftime("%Y-%m-%d %H:%M:%S")
    lav = "runtime,ftime,model,tmp\n" + "".join(f"{at(run)},{at(run + h * 3600)},LAV,{60 + h}\n" for h in range(1, 39))
    got = {r[2]: r[5] for r in V.mos_rows("lav", "NYC", lav)}
    assert got["2026-07-15"] == 60 + 34  # 04 UTC on the 16th is the last hour of the standard-time day in New York
    short = "\n".join(lav.split("\n")[:26])
    assert "2026-07-15" not in {r[2] for r in V.mos_rows("lav", "NYC", short)}


def test_a_model_day_needs_every_daytime_hour():
    a, b = W.day_bounds(DAY, "KXHIGHNY")
    t = list(range(a, b, 3600))
    v = [70.0 + i for i in range(24)]
    assert V.highest(t + [b], v + [120.0], "NYC", DAY) == 93.0
    v[14] = None
    assert V.highest(t, v, "NYC", DAY) is None


def test_only_exact_readings_are_kept():
    text = "station,valid,tmpf,metar\nNYC,2026-07-15 12:51,90.00,KNYC 151251Z AUTO 32/20 A2991 RMK AO2 10356 T03170200\nNYC,2026-07-15 12:55,91.40,KNYC 151255Z AUTO 33/20 A2991\n"
    (s, t, f, six), = V.obs_rows("NYC", text)
    assert (s, t, round(f, 2), round(six, 2)) == ("NYC", ts("2026-07-15 12:51"), 89.06, 96.08)


# ---------- model
def sample(n=900, seed=5):
    rng = np.random.default_rng(seed)
    x = pd.DataFrame(dict(station=rng.choice(V.STATIONS, n), nbm=rng.normal(75, 10, n).round(1), lsd=np.log(rng.integers(1, 4, n)), gap=rng.normal(0, 2, n)))
    for s in V.SOURCES:
        x[s] = x.nbm + rng.normal(0, 2, n)
    x.loc[:50, "ifs"] = np.nan
    x["high"] = (x.nbm + .6 * (x.ifs - x.nbm).fillna(0) + rng.normal(0, 2, n)).round()
    x["floor"] = np.minimum(x.high, (x.nbm - 8).round())
    return x


@pytest.mark.parametrize("variant", V.VARIANTS["morning"])
def test_chances_add_up_and_survive_saving(variant):
    x = sample()
    m = V.Model(x, variant)
    m2 = V.Model.read(json.loads(json.dumps(m.dump())))
    r = x.iloc[60]
    c = pd.DataFrame([r] * 4).assign(kind=["less", "between", "between", "greater"], lo=[np.nan, 75, 77, 78], hi=[75, 76, 78, np.nan])
    assert V.chances(m, c).sum() == pytest.approx(1, abs=.004)
    assert np.allclose(V.chances(m, c), V.chances(m2, c), atol=1e-4)


def test_a_high_already_reached_is_a_floor():
    x = sample()
    m = V.Model(x, ("obs",))
    r = x.iloc[60].copy()
    r["nbm"], r["floor"] = 75.0, 77.0
    c = pd.DataFrame([r] * 3).assign(kind=["less", "between", "greater"], lo=[np.nan, 76, 77], hi=[76, 77, np.nan])
    p = V.chances(m, c)
    assert p[0] == .001 and p[1] > .5 and p.sum() == pytest.approx(1, abs=.004)


def test_a_useful_source_gets_weight():
    x = sample(4000)
    m = V.Model(x, ("ifs",))
    assert .4 < m.m.coef_[20] < .8


# ---------- look-ahead: change everything learned after the decision, nothing may move
def world(when, leak=False):
    rng, days, cut = np.random.default_rng(9), W.days(DAY - dt.timedelta(33), DAY + dt.timedelta(1)), CUT[when]
    g, nbm, highs, obs = [], [], [], []
    for d in days:
        c = V.decision(when, d)
        nbm.append((when, str(d), "NYC", 85.0 + rng.normal(), 2.0, c - 600))
        highs.append(("KXHIGHNY", str(d), 86.0))
        for s, (wait, *at) in V.RUNS.items():
            for run in {W.utc(d, h) for h in (*at, at[0] - 12, at[1] + 6)}:
                g.append((s, "NYC", str(d), run, run + wait, 85 + rng.normal(), 75.0))
        for back in (30000, 5000, -100, -9000):
            g.append(("pfm", "NYC", str(d), c - back - V.PFM_WAIT, c - back, 85 + rng.normal(), np.nan))
        for s in V.OLD:
            g += [(f"{s}|{w}", "NYC", str(d), 0, V.decision(w, d), 85 + rng.normal(), np.nan) for w in W.WHEN]
        obs += [("NYC", W.utc(d, h) - 540, 70.0 + h + rng.normal(), np.nan) for h in range(6, 29)]
    g, nbm, highs, obs = pd.DataFrame(g, columns=V.COLS), pd.DataFrame(nbm, columns="when day station f sd posted".split()), pd.DataFrame(highs, columns=["series", "day", "high"]), pd.DataFrame(obs, columns=V.OBS)

    def scramble(col, late):
        return np.where(late, 140.0, col)
    g2, n2, h2, o2 = g.copy(), nbm.copy(), highs.copy(), obs.copy()
    g2["guess"], g2["at14"] = scramble(g.guess, g.known > cut), scramble(g.at14, g.known > cut)
    n2["f"] = scramble(nbm.f, nbm.posted > cut)
    h2["high"] = scramble(highs.high, highs.day >= str(DAY - dt.timedelta(1)))  # final values for the day before are not in yet
    o2["temp"] = scramble(obs.temp, obs.t + V.OBS_WAIT > cut)
    if leak:
        g, g2 = g.assign(known=0), g2.assign(known=0)
        obs, o2 = obs.assign(t=obs.t - 6 * 3600), o2.assign(t=o2.t - 6 * 3600)
    f = lambda *z: V.table(when, z[1], z[2], z[0], z[3], days).set_index("day").loc[str(DAY), ["nbm", *V.SOURCES, "floor", "gap"]].astype(float)
    return f(g, nbm, highs, obs), f(g2, n2, h2, o2)


@pytest.mark.parametrize("when", list(W.WHEN))
def test_nothing_after_the_decision_changes_the_inputs(when):
    a, b = world(when)
    assert a[["nbm", *V.SOURCES]].notna().all() and (when == "evening" or a.floor > 70)
    pd.testing.assert_series_equal(a, b)
    a, b = world(when, leak=True)  # the check itself has to notice a leak
    assert not np.allclose(a.fillna(0), b.fillna(0))


def test_nothing_after_the_validation_period_is_loaded():
    x = pd.DataFrame([("NYC", W.utc(V.LAST, 20), 1.0, 1.0), ("NYC", W.utc(V.LAST, 50), 1.0, 1.0)], columns=V.OBS)
    assert V.LAST == dt.date(2026, 9, 30) and V.months()[-1][1] == dt.date(2026, 10, 1)
    folder = V.DIR
    try:
        import tempfile, pathlib
        V.DIR = pathlib.Path(tempfile.mkdtemp())
        V.save("obs/a", V.OBS, x)
        V.save("ifs/a", V.COLS, [("ifs", "NYC", "2026-09-30", 0, 0, 1.0, 1.0), ("ifs", "NYC", "2026-10-01", 0, 0, 1.0, 1.0)])
        assert len(V.load("obs", V.FIRST, V.LAST)) == 1 and V.load("ifs", V.FIRST, V.LAST).day.tolist() == ["2026-09-30"]
    finally:
        V.DIR = folder


# ---------- live log
T = CUT["evening"]


def rows(quote_ts, tickers=("KXHIGHNY-26JUL15-B90.5", "KXHIGHNY-26JUL15-T93")):
    return [dict(ticker=t, when="evening", quote_ts=quote_ts, v1=.3, v2=.4) for t in tickers]


def test_the_open_decision_is_found_until_its_window_ends():
    assert V.upcoming(T - 1) == (T, "evening", DAY) == V.upcoming(T) == V.upcoming(T + 899)
    assert V.upcoming(T + 900) == (CUT["morning"], "morning", DAY)


def test_rows_are_written_once_and_only_inside_the_window(tmp_path):
    log, now = V.Log(tmp_path / "a.jsonl"), [T - 1]
    go = lambda make=lambda w, d: rows(now[0]): V.step(log, make, "evening", DAY, lambda: now[0])
    boom = lambda *_: pytest.fail("asked outside the window")
    assert go(boom) == (0, "")
    now[0] = T + 900
    assert go(boom) == (0, "")
    now[0] = T + 5
    assert go()[0] == 2
    now[0] = T + 60
    assert go(boom) == (0, "")
    now[0] = T + 800  # one more look finds a contract that was late, and does not repeat the others
    assert go(lambda w, d: rows(now[0]) + rows(now[0], ["KXHIGHCHI-26JUL15-T80"]))[0] == 1
    again = V.Log(log.path)
    assert len(again.done) == 3 and V.step(again, lambda w, d: rows(T + 810), "evening", DAY, lambda: T + 810)[0] == 0
    assert len(log.path.read_text().splitlines()) == 3 and all(json.loads(l)["logged"] < T + 900 for l in log.path.read_text().splitlines())


def test_a_forecast_that_took_too_long_is_not_saved(tmp_path):
    log, now = V.Log(tmp_path / "a.jsonl"), [T + 890]

    def slow(w, d):
        now[0] = T + 901
        return rows(T + 899)
    assert V.step(log, slow, "evening", DAY, lambda: now[0])[0] == 0 and not log.path.exists()
    now[0] = T + 10
    assert V.step(log, lambda w, d: rows(T - 5), "evening", DAY, lambda: now[0])[0] == 0  # a quote from before the decision


def test_the_log_stops_when_space_runs_out(tmp_path, monkeypatch):
    log = V.Log(tmp_path / "a.jsonl")
    assert not log.full() or "disk" in log.full()
    monkeypatch.setattr(V, "FREE", 1e18)
    assert "disk" in V.step(log, lambda *_: rows(T), "evening", DAY, lambda: T)[1]
    monkeypatch.setattr(V, "FREE", 0)
    log.path.write_text('{"half a line')
    monkeypatch.setattr(V, "CAP", 3)
    assert "100 MB" in log.full() and V.Log(log.path).done == set()


def test_stopping_never_floods_a_site():
    web = V.Web(0)
    web.http = type("H", (), dict(get=lambda *a, **k: pytest.fail("asked after stop")))()
    V.stop.set()
    try:
        with pytest.raises(RuntimeError):
            web.get("https://example.org/x")
    finally:
        V.stop.clear()


def test_a_failed_source_does_not_lose_the_others(tmp_path):
    feed = type("F", (), dict(bul={}, days=lambda s: [], bias=lambda s, d: {}))()
    x = V.Inputs({"gfs", "pfm"}, tmp_path, lambda: float(T - 3000), feed=feed)

    class Site:
        def limit(self, until):
            pass

        def get(self, url, **q):
            if "mos.py" in url:
                raise RuntimeError("down")
            return type("R", (), dict(content=b"not a zip"))()
    x.iowa = Site()
    x.slow("evening", DAY, T - 840)
    assert x.until == {} and len(x.guesses) == 0 and (tmp_path / "state.json").exists()
    x.add([("pfm", "NYC", str(DAY), T - 5000, T - 4100, 90.0, np.nan)] * 2)
    x.save()
    assert len(V.Inputs({"pfm"}, tmp_path, lambda: float(T), feed=feed).guesses) == 1


def test_a_retired_source_is_neither_asked_for_nor_used(monkeypatch, tmp_path):
    z = json.loads(V.REPORT.read_text())
    monkeypatch.setattr(V, "Inputs", lambda sources: sources)
    sources, models, _ = V.start_live()
    assert z["gone"] == list(V.GONE) and not sources & set(V.GONE) and {"ifs", "pfm", "gfs", "lav", "obs"} <= sources
    for m in models.values():
        i = len(V.STATIONS) + V.used(m.variant).index("nam")
        assert abs(m.m.coef_[i]) < 1e-9


ALL = {"ifs", "pfm", "gfs", "lav", "icon", "gem", "gfsraw", "obs"}


def simulated(monkeypatch, tmp_path, now, down, cost):
    """Real Inputs and Web with a pretend clock. `down` says whether an address fails now; a failure takes `cost` seconds, an answer one."""
    clock, asked = [float(now)], []
    monkeypatch.setattr(V, "time", SimpleNamespace(time=lambda: clock[0], strftime=time.strftime, gmtime=time.gmtime))
    monkeypatch.setattr(V.stop, "wait", lambda s=0: clock.__setitem__(0, clock[0] + s))

    class Http:
        def get(self, url, params, timeout):
            asked.append((clock[0], url, params))
            if down(url, params, clock[0]):
                clock[0] += min(cost, timeout.read)
                raise httpx.ConnectTimeout("down")
            clock[0] += 1
            return httpx.Response(200, json=[], request=httpx.Request("GET", url))
    for f in ("get_ifs", "get_old"):
        monkeypatch.setattr(V, f, lambda web, *a, f=f: web.get(V.METEO if f == "get_ifs" else V.OLDER) and [])
    for f in ("mos_rows", "obs_rows", "pfm_all"):
        monkeypatch.setattr(V, f, lambda *a: [])
    x = V.Inputs(ALL, tmp_path, lambda: clock[0], feed=SimpleNamespace(bul={}, days=lambda: [], bias=lambda d: {}))
    x.iowa.http = x.meteo.http = Http()
    return x, clock, asked


@pytest.mark.parametrize("cost", [.1, 90])
@pytest.mark.parametrize("when", ["evening", "morning"])
@pytest.mark.parametrize("site", ["mesonet", "open-meteo", ""])
def test_an_outage_never_delays_a_decision(monkeypatch, tmp_path, site, when, cost):
    t = CUT[when]
    x, clock, asked = simulated(monkeypatch, tmp_path, t - V.PREP_S, lambda u, p, now: site in u, cost)
    x.slow(when, DAY, t - V.FINAL_S)
    assert clock[0] <= t - V.FINAL_S + 1
    n = len(asked)
    clock[0] = t - V.FINAL_S
    x.late(when, DAY, t - 20)
    assert clock[0] <= t - 19
    if site:  # a site that is down is asked a few times, not once per station
        assert sum(site in u for _, u, _ in asked) <= 12 and len(asked) > n


def test_the_last_look_repeats_only_what_failed(monkeypatch, tmp_path):
    t = CUT["evening"]
    x, clock, asked = simulated(monkeypatch, tmp_path, t - V.PREP_S, lambda u, p, now: p.get("model") == "GFS" and now < t - V.FINAL_S, .1)
    x.slow("evening", DAY, t - V.FINAL_S)
    n, clock[0] = len(asked), t - V.FINAL_S
    x.late("evening", DAY, t - 20)
    again = [(u, p.get("model")) for _, u, p in asked[n:]]
    assert again[0][1] == "LAV" and sum(m == "GFS" for _, m in again) == len(V.STATIONS) and not any(u == V.OLDER for u, _ in again)


def test_the_history_behind_each_correction_is_counted():
    days = W.days(DAY - dt.timedelta(20), DAY)
    nbm = pd.DataFrame([("evening", str(d), "NYC", 80.0, 2.0, V.decision("evening", d)) for d in days], columns="when day station f sd posted".split())
    highs = pd.DataFrame([("KXHIGHNY", str(d), 83.0) for d in days], columns=["series", "day", "high"])
    x = V.table("evening", nbm, highs, frame(), pd.DataFrame(columns=V.OBS), days).set_index("day").loc[str(DAY)]
    assert x.n_nbm == 19 and x.n_ifs == 0  # up to two days before


def test_past_highs_are_never_downloaded_at_the_decision(monkeypatch, tmp_path):
    """The site for past highs is down: preparing goes on, and the forecast uses the highs already saved."""
    asked = []
    def down(*a):
        asked.append(1)
        raise httpx.ReadTimeout("down")
    monkeypatch.setattr(W, "highs", down)
    now = [float(T - V.PREP_S)]
    feed = V.K.Feed(api=object(), http=object(), clock=lambda: now[0])
    feed.days, feed.bulletins = lambda: [], lambda wants: {}
    feed.highs = {f"{V.SERIES[s]}|{d}": 83.0 for s in V.STATIONS for d in W.days(DAY - dt.timedelta(40), DAY - dt.timedelta(2))}
    x = V.Inputs(set(), tmp_path, lambda: now[0], feed=feed)
    x.slow("evening", DAY, T - V.FINAL_S)
    x.late("evening", DAY, T - 20)
    n, now[0] = len(asked), T + 5.0
    nbm = pd.DataFrame([(w, str(d), s, 80.0, 2.0, V.decision(w, d) - 60) for w in W.WHEN for d in W.days(DAY - dt.timedelta(40), DAY) for s in V.STATIONS],
                       columns="when day station f sd posted".split())
    nbm.to_parquet(tmp_path / "nbm.parquet")
    monkeypatch.setattr(W, "DIR", tmp_path)
    t = x.table("evening", DAY)
    assert n == 2 and len(asked) == n and len(t) == 20 and (t.n_nbm == 30).all()


def test_starting_early_downloads_nothing(monkeypatch):
    """The first download is an hour before a decision, however often the log is restarted."""
    now, seen = [float(T - 3 * 3600)], []
    monkeypatch.setattr(V, "time", SimpleNamespace(time=lambda: now[0], strftime=time.strftime, gmtime=time.gmtime))
    inputs = SimpleNamespace(slow=lambda *a: seen.append(("slow", now[0])), late=lambda *a: seen.append(("late", now[0])), save=lambda: None)
    monkeypatch.setattr(V, "start_live", lambda: (inputs, {}, "x"))
    monkeypatch.setattr(V, "Log", lambda p: SimpleNamespace(done=set()))
    monkeypatch.setattr(V, "step", lambda *a: (seen.append(("step", now[0])), V.stop.set(), (0, ""))[2])
    monkeypatch.setattr(V.stop, "wait", lambda s=0: now.__setitem__(0, now[0] + s))
    try:
        V.run()
    finally:
        V.stop.clear()
    assert [k for k, _ in seen] == ["slow", "late", "step"]
    assert abs(seen[0][1] - (T - V.PREP_S)) <= V.TICK and abs(seen[1][1] - (T - V.FINAL_S)) <= V.TICK and T <= seen[2][1] <= T + V.TICK
