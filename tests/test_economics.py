import numpy as np, pandas as pd, pytest
from kalshiquant import economics as e

DAYS = pd.date_range("2026-03-26", periods=100)


def world(seed=1):
    r = np.random.default_rng(seed)
    rel = pd.DataFrame(dict(value=4 + r.normal(0, .01, 100).cumsum(), known=[e.decision(d) + 86400 - 9 * 3600 for d in DAYS]), index=DAYS)
    b = pd.bdate_range("2026-02-16", DAYS[-1])
    return rel, pd.DataFrame(dict(day=b, close=100 * np.exp(r.normal(0, .02, len(b)).cumsum())))


def test_decision_is_before_close_and_release_in_both_clock_seasons():
    for d, utc in (("2026-07-10", "2026-07-09 21:00"), ("2026-12-10", "2026-12-09 22:00")):
        assert e.decision(d) == pd.Timestamp(utc, tz="UTC").timestamp()
        assert e.decision(d) < pd.Timestamp(d).tz_localize(e.NY).timestamp()


def test_forecast_ignores_values_from_the_release_day_on():
    rel, fuel = world()
    k = DAYS[70]
    a = e.predict(rel, fuel).loc[k]
    r2, f2 = rel.copy(), fuel.copy()
    r2.loc[r2.index >= k, "value"] = 99.0
    f2.loc[f2.day >= k, "close"] = 1.0
    pd.testing.assert_series_equal(a, e.predict(r2, f2).loc[k])
    f3 = fuel.copy()
    f3.loc[f3.day == f3.day[f3.day < k].max(), "close"] *= 1.1
    assert e.features(rel, f3).loc[k].ne(e.features(rel, fuel).loc[k]).any()


def test_value_settled_after_the_decision_is_not_used():
    rel, fuel = world()
    k = DAYS[70]
    rel.loc[DAYS[69], "known"] = e.decision(k) + 1
    x = e.features(rel, fuel)
    assert k not in x.index and DAYS[69] in x.index


def test_quote_must_end_by_the_decision_and_be_recent():
    d, t = DAYS[70], e.decision(DAYS[70])
    q = pd.DataFrame(dict(ticker=["A", "A", "B"], end_ts=[t, t + 3600, t - 4 * 3600], bid=[.4, .6, .4], ask=[.42, .62, .42]))
    day = pd.Series({"A": d, "B": d})
    assert e.at(q, day, e.HOUR).bid.to_dict() == {"A": .4}
    assert e.at(q, day, e.HOUR + 1).bid.to_dict() == {"A": .6}


def test_bets_pay_ask_plus_fee_and_late_price():
    d = pd.DataFrame(dict(ticker="A", day=DAYS[70], week="w", bid=.48, ask=.50, bid_late=.52, ask_late=.54, y=1.0), index=[0])
    o = e.bets(d, np.array([.6]))
    assert list(o.side) == ["yes"] and np.isclose(o.pnl.iloc[0], 100 - 50 - 1.75)
    assert np.isclose(o.cost_late.iloc[0], 92 * .54 + e.fee(.54, 92))
    assert e.bets(d, np.array([.53])).empty


def test_probability_falls_with_strike():
    p = e.above(4.0, .01, np.array([3.9, 3.99, 4.0, 4.01, 4.1]))
    assert (np.diff(p) < 0).all() and np.isclose(p[2], .5) and p[0] == .99


def test_interval_resamples_releases_not_strikes():
    pnl, cost = np.tile([1.0, -1.0], 10), np.ones(20)
    wide, narrow = e.ratio(np.repeat(pnl, 9), np.repeat(cost, 9), np.repeat(np.arange(20), 9)), e.ratio(np.repeat(pnl, 9), np.repeat(cost, 9), np.arange(180))
    assert wide[2] - wide[1] > 2 * (narrow[2] - narrow[1])


def test_final_refuses_to_run_twice(tmp_path, monkeypatch):
    f = tmp_path / "economics.json"
    f.write_text("{}")
    monkeypatch.setattr(e, "REPORT", f)
    monkeypatch.setattr(e, "load", lambda *a: pytest.fail("data was read"))
    with pytest.raises(SystemExit):
        e.final()
    assert f.read_text() == "{}"
