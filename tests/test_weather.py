import datetime as dt, json
import numpy as np, pandas as pd, pytest
from kalshiquant import weather as w

DAY = dt.date(2026, 7, 15)
HOURS = [0, 3, 6, 9, 12, 15, 18, 21, 0, 3, 6, 9, 12]


def row(name, cells):
    return f" {name} " + "".join(f"{cells.get(i, ''):>3}" for i in range(len(HOURS)))


# Layout copied from the archive: three characters a column, maxima under the following 00 UTC.
BULLETIN = "\n".join([" KNYC    NBM  NBS GUIDANCE     7/14/2026  1800 UTC", " DT /JUL  15                /JUL  16",
                      row("UTC", {i: f"{h:02d}" for i, h in enumerate(HOURS)}), row("FHR", {i: f"{6 + 3 * i:02d}" for i in range(13)}),
                      row("TXN", {4: 78, 8: 100, 12: 77}), row("XND", {4: 2, 8: 3, 12: 2}), row("TMP", {i: 80 + i for i in range(13)})])


def ts(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp())


def test_settlement_day_is_local_standard_time():
    # In July New York clocks show 1 a.m. EDT when the climate day starts.
    assert w.day_bounds(DAY, "KXHIGHNY") == (ts("2026-07-15 05:00"), ts("2026-07-16 05:00"))
    assert w.day_bounds(dt.date(2026, 1, 15), "KXHIGHNY") == (ts("2026-01-15 05:00"), ts("2026-01-16 05:00"))
    assert w.day_bounds(DAY, "KXHIGHTPHX")[0] == ts("2026-07-15 07:00")


def test_parse_picks_the_maximum_for_the_market_day():
    name, run, f, sd = w.parse_nbs(BULLETIN, DAY)
    assert (name, run) == ("KNYC", ts("2026-07-14 18:00"))
    assert (f, sd) == (100, 3)


def test_late_bulletins_are_dropped():
    b = pd.DataFrame(dict(when=["evening", "evening", "morning", "morning"], day=["2026-07-15"] * 4,
                          posted=[ts("2026-07-14 21:00"), ts("2026-07-14 21:01"), ts("2026-07-15 15:00"), ts("2026-07-15 15:01")]))
    assert w.available(b).index.tolist() == [0, 2]


def test_recent_bias_ignores_unfinished_days():
    days = [str(d) for d in w.days(dt.date(2026, 1, 1), dt.date(2026, 2, 9))]
    b = pd.DataFrame(dict(when="evening", day=days, station="NYC", f=50.0, sd=2.0))
    h = pd.DataFrame(dict(series="KXHIGHNY", day=days, high=51.0))
    base = w.misses(b, h).set_index("day").bias
    h.loc[h.day >= "2026-02-08", "high"] = 90.0  # the decision for the 9th is made on the 8th
    assert w.misses(b, h).set_index("day").bias["2026-02-09"] == base["2026-02-09"]


def test_contract_chances_add_up():
    z = np.sort(np.random.default_rng(1).normal(size=2000))
    p = w.chance(np.array(["less", "between", "between", "greater"]), np.array([np.nan, 50, 52, 53]), np.array([50, 51, 53, np.nan]), 51.0, 2.0, z)
    assert abs(p.sum() - 1) < .01


def test_quotes_use_the_last_candle_and_the_one_an_hour_later(tmp_path, monkeypatch):
    monkeypatch.setattr(w, "DIR", tmp_path)
    (tmp_path / "quotes").mkdir()
    t = ts("2026-07-14 21:00")
    pd.DataFrame(dict(ticker="A", end_ts=[t - 3600, t, t + 3600, t + 7200], bid=[.1, .2, .3, .4], ask=[.15, .25, .35, .45])).to_parquet(tmp_path / "quotes" / "e.parquet")
    q = w.quotes(pd.DataFrame(dict(ticker=["A", "B"], day=[DAY, DAY]))).set_index(["when", "ticker"])
    a = q.loc[("evening", "A")]
    assert (a.end_ts, a.bid, a.ask) == (t, .2, .25)
    assert (a.end_ts_next, a.bid_next, a.ask_next) == (t + 3600, .3, .35)
    assert np.isnan(q.loc[("morning", "A")].bid) and np.isnan(q.loc[("evening", "B")].bid)  # stale or missing


def test_final_is_locked(tmp_path, monkeypatch):
    f = tmp_path / "weather.json"
    f.write_text(json.dumps(dict(final=True)))
    monkeypatch.setattr(w, "REPORT", f)
    monkeypatch.setattr(w, "panel", lambda *_: pytest.fail("scored again"))
    with pytest.raises(SystemExit):
        w.main(True)
