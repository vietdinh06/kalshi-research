import datetime as dt, json
import numpy as np, pandas as pd, pytest
from kalshiquant import weather as W, weather_desk as K

DAY = dt.date(2026, 7, 15)
EVENING, MORNING = W.utc(DAY, -3), W.utc(DAY, 15)
STATIONS = [s for s, _ in W.CITY.values()]


def model():
    m = dict(shift={s: .5 for s in STATIONS}, bias=.5, scale={s: 0.0 for s in STATIONS}, lsd=1.0, z=list(np.linspace(-2, 2, 101)), blend=[0.0, 1.0, .1])
    return dict(evening=m, morning=m)


def contracts(quote_ts, series="KXHIGHNY"):
    base = dict(series=series, day=DAY, closes=W.utc(DAY, 29), event="KXHIGHNY-26JUL15", quote_ts=quote_ts, bid=.20, ask=.24)
    return {"A": base | dict(kind="less", lo=None, hi=90, label="89° or below"), "B": base | dict(kind="between", lo=90, hi=91, label="90° to 91°"),
            "C": base | dict(kind="between", lo=92, hi=93, label="92° to 93°"), "D": base | dict(kind="greater", lo=93, hi=None, label="94° or above")}


class Fake:
    """A Feed with made-up inputs and the real clock rules."""
    bulletins, bulletin, quiet = K.Feed.bulletins, K.Feed.bulletin, K.Feed.quiet

    def __init__(self, now, seen=None):
        self.clock, self.model, self.seen_, self.saved = (lambda: now), model(), seen, False
        self.http, self.guess = None, {}
        self.bul = {f"{W.utc(DAY, o)}|{s}|{DAY}": [91.0 + o / 12, 2.0, W.utc(DAY, o) + 3000] for o, _ in K.RUNS for s in STATIONS}

    def days(self):
        return [DAY]

    def contracts(self):
        return contracts(self.clock())

    def bias(self, day):
        return {(w, s): 1.0 for w in W.WHEN for s in STATIONS}

    def observed(self, series, day):
        return self.seen_

    def save(self):
        self.saved = True


def look(tmp_path, now, seen=None):
    d = K.signals(Fake(now, seen), tmp_path / "weather.json")
    return d, json.loads((tmp_path / "weather.json").read_text())


def test_signals_only_right_after_a_tested_decision(tmp_path):
    for now, n in ((EVENING - 1, 0), (EVENING, 4), (EVENING + 899, 4), (EVENING + 900, 0), (W.utc(DAY, 5), 0), (MORNING - 1, 0), (MORNING + 60, 4)):
        assert len(look(tmp_path, now)[0]["rows"]) == n, now


def test_rows_follow_the_contract_and_the_blend(tmp_path):
    from kalshiquant import desks
    d, _ = look(tmp_path, EVENING + 60)
    assert all(desks.usable(x, EVENING + 60) for x in d["rows"])
    x = next(x for x in d["rows"] if x["ticker"] == "B")
    m = model()["evening"]
    mu, k = K.centre(m, "NYC", 90.5, 2.0, 1.0)
    assert (mu, round(k, 9)) == (91.5, 2.0)
    assert x["chance"] == pytest.approx(K.blended(m["blend"], .22, K.chance(m, "between", 90, 91, mu, k)))
    assert {x["event"] for x in d["rows"]} == {"KXHIGHNY-26JUL15"} and "did not pass" in d["note"]


def test_the_newest_posted_run_is_used_and_later_ones_are_not(tmp_path):
    c = look(tmp_path, EVENING)[1]["cities"][0]
    assert len(c["history"]) == 2 and c["forecast_high"] == pytest.approx(91.5) and c["state"] == "live"
    c = look(tmp_path, W.utc(DAY, -9))[1]["cities"][0]
    assert len(c["history"]) == 1 and c["state"] == "early"
    f = Fake(W.utc(DAY, -6) + 2999)  # one second before the 18 UTC bulletin was posted
    assert len(K.forecasts(f, [DAY])[DAY, "NYC"]) == 1


def test_a_late_bulletin_gives_no_signal(tmp_path, monkeypatch):
    f = Fake(EVENING + 600)
    for s in STATIONS:
        f.bul[f"{W.utc(DAY, -6)}|{s}|{DAY}"][2] = EVENING + 300
    d = K.signals(f, tmp_path / "w.json")
    assert d["rows"] == []


def test_ranges_already_passed_are_ruled_out(tmp_path):
    d, page = look(tmp_path, MORNING + 60, seen=92)
    b = {x["ticker"]: x["chance"] for x in page["cities"][0]["bins"]}
    assert b["A"] == b["B"] == 0 and b["C"] + b["D"] == pytest.approx(1)
    assert {x["ticker"] for x in d["rows"]} == {"C", "D"} and page["cities"][0]["low80"] >= 92
    b = {x["ticker"]: x["chance"] for x in look(tmp_path, MORNING, seen=70)[1]["cities"][0]["bins"]}
    assert sum(b.values()) == pytest.approx(1) and all(0 < v < 1 for v in b.values())
    b = {x["ticker"]: x["chance"] for x in look(tmp_path, MORNING, seen=95)[1]["cities"][0]["bins"]}
    assert b["D"] == 1 and b["C"] == 0


def test_no_chances_once_the_high_has_probably_happened(tmp_path):
    start = W.day_bounds(DAY, "KXHIGHNY")[0]
    d, page = look(tmp_path, start + 17 * 3600, seen=91)
    c = page["cities"][0]
    assert c["state"] == "the high has probably happened" and all(b["chance"] is None for b in c["bins"]) and d["rows"] == []
    assert look(tmp_path, start + 24 * 3600)[1]["cities"] == []


def test_hottest_reading_respects_the_day_and_rounding():
    a, b = W.day_bounds(DAY, "KXHIGHNY")
    r = lambda t, v, raw="", q="V": dict(properties=dict(timestamp=pd.Timestamp(t, unit="s", tz="UTC").isoformat(), temperature=dict(value=v, qualityControl=q), rawMessage=raw))
    metar = "KNYC 151851Z AUTO 32/20 A2991 RMK AO2 SLP120 T03170200"
    assert K.hottest([r(a + 60, 31.7, metar), r(a - 60, 40.0), r(b, 40.0), r(a + 90, 39.4, q="X")], a, b) == 89  # 31.7 C is 89.06 F
    assert K.hottest([r(a + 60, 32.0)], a, b) == 89     # a whole degree can mean 31.5 C, 88.7 F
    assert K.hottest([r(a + 60, 32.0, metar.replace("T0317", "T0320"))], a, b) == 90
    assert K.hottest([], a, b) is None
    six = metar.replace(" T0317", " 10356 T0317")   # 35.6 C, 96.1 F, some time in the last six hours
    assert K.hottest([r(a + 7 * 3600, 31.7, six)], a, b) == 96
    assert K.hottest([r(a + 3600, 31.7, six)], a, b) == 89  # part of those hours was the day before


def test_the_frozen_file_matches_the_model_code():
    rng = np.random.default_rng(3)
    n = 1200
    tr = pd.DataFrame(dict(station=rng.choice(STATIONS, n), f=70.0, bias=rng.normal(size=n), lsd=np.log(rng.integers(1, 5, n))))
    tr["miss"] = rng.normal(0, 2, n) + .3 * tr.bias
    te = tr.head(40)
    mu, k, z = W.spread_model(tr, te)
    m = K.pack(tr)
    got = np.array([K.centre(m, r.station, r.f, np.exp(r.lsd), r.bias) for r in te.itertuples()])
    assert np.allclose(got[:, 0], mu) and np.allclose(got[:, 1], k)
    want = W.chance(np.full(40, "between"), np.full(40, 70.), np.full(40, 71.), mu, k, z)
    assert np.allclose([K.chance(m, "between", 70, 71, a, b) for a, b in got], want, atol=1e-4)
