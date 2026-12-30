import datetime as dt
from types import SimpleNamespace as NS
import numpy as np, pandas as pd, pytest
from kalshiquant import maker as M


def test_start_time_is_read_as_eastern():
    assert M.start("KXMLBHR-26OCT031830NYYTB-NYYBRICE22-2") == dt.datetime(2026, 10, 3, 22, 30, tzinfo=dt.timezone.utc).timestamp()


def test_phase_uses_only_scheduled_times():
    assert list(M.phase("KXSOL15M", "x", 1000.0, np.array([100.0, 800.0, 990.0]))) == ["early", "middle", "last"]
    s = M.start("KXMLBHR-26OCT031830NYYTB-A-2")
    assert list(M.phase("KXMLBHR", "KXMLBHR-26OCT031830NYYTB-A-2", 0, np.array([s - 1, s]))) == ["before", "during"]


def test_swept_matches_a_slow_check():
    r = np.random.default_rng(1)
    for _ in range(20):
        ts = np.sort(r.integers(0, 4000, 80)).astype(float) + 1.79e9
        p = r.integers(30, 40, 80) / 100
        slow = [any(q < a - 1e-9 for q, u in zip(p, ts) if t <= u <= t + M.SWEEP) for a, t in zip(p, ts)]
        assert list(M.swept(ts, p)) == slow


def test_profit_of_each_side_by_hand():
    m = NS(family="KXWTI", ticker="T", event_ticker="E", close=1e6, value=1.0, settled=1e6)
    t = pd.DataFrame([("T", 10.0, .40, 5.0, True), ("T", 20.0, .45, 5.0, True)], columns=["ticker", "ts", "yes", "count", "taker_yes"])
    b = M.finish(pd.DataFrame(M.bets_of(m, t), columns=M.COLS)).set_index("variant")
    assert b.loc["maker_average", ["side", "win"]].tolist() == ["no", 0.0] and b.loc["maker_average", "price"] == pytest.approx(.60)
    assert b.loc["maker_worst", "price"] == pytest.approx(.60)  # the 60-cent bid was run over; nothing traded through 55
    assert b.loc["taker", "side"] == "yes" and b.loc["taker", "pnl"] == pytest.approx(1 - .40 - .0168)  # fee on 100 contracts, rounded up
    assert b.loc["maker_average", "fee"] == 0


def fake(n=4000, edge=.10, seed=0):
    """Two cells: one truly pays `edge` more than its price, the other loses a little."""
    r = np.random.default_rng(seed)
    close = np.sort(r.uniform(pd.Timestamp("2026-05-01", tz="UTC").timestamp(), pd.Timestamp("2026-09-01", tz="UTC").timestamp(), n))
    side = r.choice(["yes", "no"], n)
    win = (r.random(n) < np.where(side == "yes", .5 + edge, .47)).astype(float)
    return M.finish(pd.DataFrame(dict(variant="maker_worst", ticker=[f"t{i}" for i in range(n)], event=[f"e{i}" for i in range(n)], family="F", side=side,
                                      bucket=3, phase="early", price=.5, win=win, close=close, filled=close - 3600, settled=close + 3600)))


def test_the_rule_finds_a_real_edge_and_skips_the_other_side():
    w = M.walk(fake(), "2026-08-01", "2026-09-01")
    assert len(w) > 300 and set(w.side) == {"yes"} and M.summary(w)["low"] > 0


def test_no_edge_is_rarely_traded_at_a_profit():
    got = [M.summary(M.walk(fake(edge=0, seed=s), "2026-08-01", "2026-09-01")) for s in range(20)]
    assert sum(g["bets"] > 0 and g["low"] > 0 for g in got) <= 3


def test_a_week_is_never_chosen_from_its_own_or_later_results(monkeypatch):
    b, cut = fake(), pd.Timestamp("2026-08-10", tz="UTC").timestamp()  # a Monday
    def spoil(d):
        late = d.settled >= cut
        return d.assign(pnl=np.where(late, -d.pnl * 3, d.pnl))
    early = lambda d: M.walk(d, "2026-08-01", "2026-08-17").pipe(lambda w: w[["ticker", "est"]])
    pd.testing.assert_frame_equal(early(b), early(spoil(b)))
    leak = b.assign(settled=b.settled - 14 * 86400)  # results known two weeks too early
    bad = spoil(b).assign(settled=leak.settled)
    assert not early(leak).equals(early(bad))


def test_the_final_period_is_scored_once(monkeypatch, tmp_path):
    p = tmp_path / "r.json"
    p.write_text('{"final": {}}')
    monkeypatch.setattr(M, "REPORT", p)
    with pytest.raises(SystemExit):
        M.main("final")


def test_fair_prices_show_no_profit():
    """Averaging over a price range once gave about +4 cents in the cheap ranges and -5 in the dear ones."""
    from scipy.stats import norm
    r, out, n = np.random.default_rng(5), [], 80
    for i in range(4000):
        w, u = np.r_[0, np.cumsum(r.normal(size=n))] / np.sqrt(n), np.arange(n) / n
        p = np.clip(np.round(norm.cdf(w[:n] / np.sqrt(1 - u)), 2), .01, .99)
        t = pd.DataFrame(dict(ticker="T", ts=1e9 + u * 18000, yes=p, count=1.0, taker_yes=r.random(n) < .5))
        out += M.bets_of(NS(family="KXWTI", ticker=f"T{i}", event_ticker=f"E{i}", close=1e9 + 18000, value=float(w[-1] > 0), settled=1e9 + 18000), t)
    b = M.finish(pd.DataFrame(out, columns=M.COLS))
    for v, top in (("maker_average", .02), ("taker", .02), ("maker_worst", 0)):
        g = b[b.variant == v]
        gross = (g.pnl + g.fee / M.QTY).groupby(g.bucket).mean()
        assert gross.max() < top, (v, gross)


def test_one_order_through_several_bids_fills_the_highest_first():
    m = NS(family="KXWTI", ticker="T", event_ticker="E", close=1e6, value=1.0, settled=1e6)
    for order in ([.42, .45, .40], [.40, .42, .45]):
        t = pd.DataFrame([("T", 10.0, y, 5.0, False) for y in order], columns=["ticker", "ts", "yes", "count", "taker_yes"])
        b = pd.DataFrame(M.bets_of(m, t), columns=M.COLS).set_index("variant")
        assert b.price["maker_worst"] == b.price["maker_average"] == .45 and b.side["maker_worst"] == "yes"


def test_a_bet_is_chosen_from_results_before_its_fill():
    """A market can close weeks after its fill. Results from the weeks between must not choose the bet."""
    b = fake().assign(filled=lambda d: d.close - 21 * 86400)
    cut = pd.Timestamp("2026-07-13", tz="UTC").timestamp()  # Monday of the week in which the first of these were filled
    spoilt = b.assign(pnl=np.where(b.settled >= cut, -b.pnl * 3, b.pnl))
    first = lambda d: M.walk(d, "2026-08-01", "2026-09-01").pipe(lambda w: w[w.filled < cut + 7 * 86400]).ticker.tolist()
    assert first(b) and first(b) == first(spoilt)


def test_mlb_taker_fee_was_halved_in_august():
    b = pd.DataFrame(dict(variant="taker", family=["KXMLBHR", "KXMLBHR", "KXWTI"], price=.5, win=1.0, close=1.79e9, event="A-B",
                          filled=[M.HALF_FEE - 1, M.HALF_FEE, M.HALF_FEE]))
    assert M.finish(b).fee.tolist() == [1.75, .88, 1.75]
