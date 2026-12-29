import numpy as np, pandas as pd, pytest
from kalshiquant import crypto_levels as cl
from kalshiquant.crypto_levels import HAR, Coin, Move, add_iv, bets, boot, events, gaps, prepare


def raw(n=6000):
    r = np.random.default_rng(1).normal(0, 5e-4, n)
    px = 50000 * np.exp(np.cumsum(r))
    return pd.DataFrame(dict(open=px, high=px, low=px, close=px), index=1_760_000_400 // 3600 * 3600 + 60 * np.arange(n))


def coin(d):
    """A Coin built from made-up data, without files."""
    c = Coin.__new__(Coin)
    iv = pd.DataFrame(dict(ts=d.index[::60], iv=40 + np.arange(len(d.index[::60])) * .1))
    c.d = add_iv(prepare(d), iv)
    c.g = gaps(c.d, pd.DataFrame(dict(open=d.index[::15], strike=c.d.avg.ffill().values[::15] * 1.0001)))
    m = Move.__new__(Move)
    x = c.d.dropna(subset=HAR)
    m.left, m.u = 45, np.sort(np.abs(np.random.default_rng(3).normal(size=5000)))
    m.har = cl.LinearRegression().fit(x[HAR].values, x.v60)
    c.m = {45: m}
    return c


def test_forecast_ignores_the_future():
    d = raw()
    cut = d.index[4000]
    e = d.copy()
    e.loc[e.index > cut] *= 1.5
    a, b = coin(d), coin(e)
    b.m = a.m
    ts = [cut - 3600, cut]
    pd.testing.assert_frame_equal(a.at(ts, 45), b.at(ts, 45))
    assert a.at(ts, 45).notna().all().all()


def test_implied_volatility_must_be_known_and_recent():
    d = prepare(raw(1500))
    iv = pd.DataFrame(dict(ts=[d.index[100]], iv=[50.0]))
    x = add_iv(d, iv).iv
    assert x.iloc[:100].isna().all() and np.isclose(x.iloc[100], np.log(50)) and x.iloc[100 + 181:].isna().all()


def test_missing_minute_means_no_forecast():
    d = raw()
    d.iloc[3000:3010] = np.nan
    f = coin(d).at(d.index[[2990, 3005, 3100, 3010 + 1440]], 45)
    assert f.px.notna().tolist() == [True, False, False, True]


def test_stale_index_gap_means_no_forecast():
    d = raw()
    c = coin(d)
    c.g = c.g[c.g["at"] <= d.index[3000]]
    assert c.at(d.index[[3060, 3200]], 45).px.notna().tolist() == [True, False]


def test_empirical_distribution_is_symmetric_and_falls():
    m = Move.__new__(Move)
    m.u = np.sort(np.abs(np.random.default_rng(3).standard_t(3, 5000)))
    z = np.linspace(-9, 9, 101)
    p = m.above(z)
    assert np.allclose(p + m.above(-z), 1, atol=1e-9) or abs(p + m.above(-z) - 1).max() <= 1 / 5000
    assert (np.diff(p) <= 1e-12).all() and 0 < p[-1] < .01


def test_fit_uses_nothing_from_the_final_period(monkeypatch):
    d = raw(9000)
    monkeypatch.setattr(cl, "FIT", int(d.index[0]))
    monkeypatch.setattr(cl, "FINAL", int(d.index[7000]))
    e = d.copy()
    e.loc[e.index >= cl.FINAL] *= 2
    iv = pd.DataFrame(dict(ts=d.index[::60], iv=40.0))
    a, b = (Move(add_iv(prepare(k), iv), 45) for k in (d, e))
    assert np.array_equal(a.u, b.u) and np.array_equal(a.har.coef_, b.har.coef_)


def quote(**k):
    return pd.DataFrame(dict(event="E", day="2026-07-01", coin="BTC", kind="hourly", ts=[60, 120], bid=.48, ask=.50, bid_next=.50, ask_next=.52, y=1.0, p=[.52, .9]) | k)


def test_one_bet_per_event_at_the_ask_with_fee():
    o = bets(quote())
    assert len(o) == 1 and o.ts.iloc[0] == 120 and np.isclose(o.pnl.iloc[0], 100 - 50 - 1.75)
    assert np.isclose(bets(quote(), late=True).price.iloc[0], .52)
    n = bets(quote(p=[.1, .1], y=0.0))
    assert n.side.iloc[0] == "no" and np.isclose(n.price.iloc[0], .52) and n.ts.iloc[0] == 60


def test_missing_quote_never_trades():
    assert not len(bets(quote(bid=np.nan, ask=np.nan)))


def test_sample_is_fixed_and_periods_do_not_overlap():
    e = events()
    assert not e.event.duplicated().any() and e.equals(events())
    f, r = e[e.period == "final"], e[e.period == "recent"]
    assert f.close.min() >= cl.FINAL and f.day.max() < "2026-11-11" <= r.day.min()
    assert (f[f.kind == "hourly"].groupby("day").size() <= 9).all()


def test_days_are_the_resampling_unit():
    one = boot([1, -1] * 50, [1] * 100, ["a"] * 100)
    assert one == (None, None)
    wide = boot(np.repeat([1, -1] * 5, 10), np.ones(100), np.repeat(np.arange(10), 10))
    narrow = boot(np.tile([1, -1], 50), np.ones(100), np.arange(100))
    assert wide[1] - wide[0] > 2 * (narrow[1] - narrow[0])


def test_final_is_locked(tmp_path, monkeypatch):
    p = tmp_path / "r.json"
    p.write_text("{}")
    monkeypatch.setattr(cl, "REPORT", p)
    monkeypatch.setattr(cl, "load", lambda: pytest.fail("scored again"))
    with pytest.raises(SystemExit):
        cl.final()
    assert p.read_text() == "{}"
