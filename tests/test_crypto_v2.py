"""Offline checks for version 2 of the crypto formula: no look-ahead, no forecast on missing minutes, and unchanged frozen numbers."""
import json
from types import SimpleNamespace
import numpy as np, pandas as pd, pytest
from kalshiquant import crypto_v2 as V

OPEN, N = 1_800_000_000, 3000  # a quarter-hour mark
FROZEN = json.loads(V.REPORT.read_text())


def bars(seed=1, n=N, end=OPEN + 900):
    r = np.random.default_rng(seed)
    c = 50000 * np.exp(np.cumsum(r.normal(0, 5e-4, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame(dict(t=end - 60 * n + 60 * np.arange(n), low=np.minimum(o, c) * (1 - 1e-4), high=np.maximum(o, c) * (1 + 1e-4), open=o, close=c, volume=1.0))


def feed(b, coin="BTC"):
    avg = b.set_index(b.t + 60)[["open", "high", "low", "close"]].mean(axis=1)
    strikes = {int(t): float(avg[t]) * (1 + 2e-4 * np.sin(t)) for t in range(OPEN - 40 * 900, OPEN + 1, 900)}
    return SimpleNamespace(coin=coin, bars={int(r[0]): list(r) for r in b[["t", "low", "high", "open", "close", "volume"]].values.tolist()},
                           strikes=strikes, cur=dict(ticker="X", open=OPEN, close=OPEN + 900, strike=strikes[OPEN]))


def test_minutes_and_gaps_ignore_the_future():
    b, cut = bars(), OPEN - 300 * 60
    e = b.copy()
    late = e.t + 60 > cut
    e.loc[late, ["low", "high", "open", "close"]] *= np.random.default_rng(3).uniform(1.2, 2, (late.sum(), 1))
    x, y = V.minutes(b), V.minutes(e)
    pd.testing.assert_frame_equal(x.loc[:cut], y.loc[:cut])
    assert not np.allclose(x.loc[cut + 60:, "v15"], y.loc[cut + 60:, "v15"])
    s = pd.Series({t: 50000.0 + t % 7 for t in range(cut // 900 * 900 - 90 * 900, OPEN, 900)})
    g, h = V.gaps(x, s), V.gaps(y, s.where(s.index <= cut, 9.0))
    pd.testing.assert_frame_equal(g.loc[:cut], h.loc[:cut])


@pytest.mark.parametrize("k", [2, 8, 13])
def test_live_ignores_the_future(k):
    f, g, m = feed(bars()), feed(bars()), OPEN + 60 * k
    for t in g.bars:
        if t + 60 > m:
            g.bars[t][1:5] = [9.0] * 4
    g.strikes[OPEN + 900] = 9.0
    assert V.live(f, m, .5, FROZEN) == V.live(g, m, .5, FROZEN)


def test_fits_ignore_the_future():
    """Coefficients fitted up to a date do not move when everything after it is spoiled."""
    lo, n = V.REAL, 9 * 1440
    hi = lo + 6 * 86400
    tab, w = {}, {}
    for i, c in enumerate(V.COINS):
        b = bars(i, n, lo + 7 * 86400)
        a = b.set_index(b.t + 60)[["open", "high", "low", "close"]].mean(axis=1)
        o = np.arange(lo, lo + 7 * 86400 - 900, 900)
        w[c] = pd.DataFrame(dict(open=o, strike=a.reindex(o).values, end=a.reindex(o + 900).values)).assign(y=lambda d: (d.end >= d.strike).astype(float))
        tab[c] = b
    def run(spoil):
        t, out = {}, []
        for c in V.COINS:
            b = tab[c].copy()
            if spoil:
                b.loc[b.t >= hi, ["low", "high", "open", "close"]] *= np.random.default_rng(3).uniform(1.2, 2, (int((b.t >= hi).sum()), 1))
            t[c] = V.minutes(b)
        for c in V.COINS:
            a = w[c].copy()
            if spoil:
                a.loc[a.open + 900 > hi, "y"] = 1 - a.y
            out.append(V.rows(c, pd.concat([a.assign(ts=a.open + 60 * k) for k in V.MINUTES]), t))
        return V.fit(t, pd.concat(out, ignore_index=True), V.SPECS[V.CHOICE], hi)
    assert run(False) == run(True)


@pytest.mark.parametrize("back", [1, 5, 700, 1440])
def test_missing_minute_means_no_forecast(back):
    f, m = feed(bars()), OPEN + 480
    assert V.live(f, m, None, FROZEN)
    del f.bars[m - 60 * back]
    assert V.live(f, m, None, FROZEN) is None


def test_no_forecast_outside_the_window_or_without_history():
    f = feed(bars())
    assert V.live(f, OPEN, None, FROZEN) is None and V.live(f, OPEN + 14 * 60, None, FROZEN) is None
    assert V.live(feed(bars(n=1000)), OPEN + 480, None, FROZEN) is None


def test_live_matches_the_backtest_path():
    f, b, m = feed(bars()), bars(), OPEN + 480
    d = V.minutes(b)
    w = pd.DataFrame(dict(open=list(f.strikes), strike=list(f.strikes.values())))
    x = V.rows("BTC", w.assign(ts=w.open + 480), {"BTC": d, "ETH": d})
    p = V.predict(x, FROZEN["spec"], FROZEN["coins"])[x.open == OPEN].iloc[0]
    short = feed(b)
    short.bars = {t: v for t, v in short.bars.items() if t >= m - 1500 * 60}  # as many bars as the live feed holds at first
    assert np.isclose(V.live(short, m, None, FROZEN)["formula v2"], p, atol=1e-9)


def test_frozen_file_is_the_chosen_version_and_never_saw_reserved_days():
    assert FROZEN["trained_to"] == V.CUT and FROZEN["name"] == V.CHOICE and FROZEN["spec"] == V.SPECS[V.CHOICE]
    assert all(v[0] == 0 for c in FROZEN["coins"].values() for v in c["link"].values())  # no built-in direction


GOLDEN = {('BTC', 2): (0.8538695, 0.5632126), ('BTC', 11): (0.9833629, 0.738936), ('ETH', 5): (0.9144993, 0.3937766), ('ETH', 13): (0.999256, 0.8301271)}


@pytest.mark.parametrize("coin,k", [("BTC", 2), ("BTC", 11), ("ETH", 5), ("ETH", 13)])
def test_frozen_output(coin, k):
    r = V.live(feed(bars(), coin), OPEN + 60 * k, .4, FROZEN)
    assert np.allclose([r["formula v2"], r["price + formula v2"]], GOLDEN[coin, k], atol=1e-6)
