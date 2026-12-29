import numpy as np, pandas as pd
from kalshiquant.crypto import HAR, bets, features


def frame(n=4000):
    r = np.random.default_rng(1).normal(0, 5e-4, n)
    px = 50000 * np.exp(np.cumsum(r))
    d = pd.DataFrame(dict(open=px, high=px, low=px, close=px, avg=px), index=1_700_000_040 // 60 * 60 + 60 * np.arange(n))
    d["r"] = np.log(d.close).diff().fillna(0)
    return d


def test_features_ignore_the_future():
    d = frame()
    w = pd.DataFrame(dict(open=d.index[100:3000:15], strike=d.avg.iloc[100:3000:15].values))
    cut = d.index[2500]
    e = d.copy()
    e.loc[e.index > cut, ["close", "avg", "r"]] = 9.0
    (wa, a), (wb, b) = features("BTC", w, d), features("BTC", w, e)
    cols = HAR + ["m5", "m15", "m60"]
    pd.testing.assert_frame_equal(a.loc[:cut, cols], b.loc[:cut, cols])
    assert np.allclose(wa.basis[wa.open <= cut], wb.basis[wb.open <= cut])


def test_average_settlement_variance():
    """A walk averaged over its last 60 s has variance tau - 40, which the formula uses."""
    tau, z = 180, np.random.default_rng(2).normal(size=(40000, 180)).cumsum(1)
    assert abs(z[:, -60:].mean(1).var() / (tau - 40) - 1) < .03


def test_one_bet_per_window_at_the_ask_with_fees():
    x = pd.DataFrame(dict(ticker="A", ts=[120, 300], k=[2, 5], bid=.48, ask=.50, bid_next=.48, ask_next=.5, y=1.0))
    o = bets(x, pd.Series([.7, .9]), .04)
    assert len(o) == 1 and o.ts.iloc[0] == 120 and o.price.iloc[0] == .5
    assert np.isclose(o.pnl.iloc[0], 100 - 50 - 1.75)
