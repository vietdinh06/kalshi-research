import numpy as np, pandas as pd, pytest
from kalshiquant.config import DATA
from kalshiquant.features import build, norm, STATS
from kalshiquant.fees import ev, fee
from kalshiquant.props import Tail
from kalshiquant.teams import over, ratings


def test_fee_matches_published_formula():
    assert fee(.5, 100) == 1.75
    assert fee(.5, 1) == .02            # rounds up to the cent
    assert fee(.5, 100, maker=True) == 0
    assert fee(.5, 100, maker=True, maker_fees=True) == .44
    assert ev(.6, .5) == pytest.approx(.0825)


def test_names():
    assert norm("Marvin Harrison Jr.") == norm("marvin harrison")
    assert norm("Ja'Marr Chase") == "jamarrchase"
    assert norm("Amon-Ra St. Brown") == norm("Amon Ra St Brown")


def test_tail_is_monotone_and_bounded():
    r = np.random.default_rng(0)
    mu = r.uniform(5, 80, 4000)
    t = Tail(mu, r.poisson(mu).astype(float))
    p = [t.prob(40, k) for k in range(0, 100, 5)]
    assert all(a >= b for a, b in zip(p, p[1:])) and 0 < p[-1] < p[0] < 1
    assert abs(t.prob(40, 40) - .52) < .08


def test_over_is_monotone():
    e = np.random.default_rng(1).normal(0, 13, 800)
    assert over(e, 3, 0) > over(e, 3, 7) > over(e, 3, 20)


def test_features_ignore_the_future(monkeypatch):
    """Corrupting stats from a cutoff onward must not change any earlier or same-game feature."""
    import kalshiquant.features as F
    a = build()
    cut = a[(a.season == 2026) & (a.week == 10)].kick_ts.min()
    real = pd.read_parquet
    ids = set(a[a.kick_ts >= cut].game_id)

    def fake(p, *k, **kw):
        d = real(p, *k, **kw)
        if "player_week_2026" in str(p):
            bad = d.game_id.isin(ids)
            d[F.USE] = d[F.USE].astype(float)
            d.loc[bad, F.USE] = 999.0
        return d
    monkeypatch.setattr(F.pd, "read_parquet", fake)
    b = build()
    cols = F.FEATS + [f"al_{s}" for s in STATS]
    first = a.kick_ts <= cut
    pd.testing.assert_frame_equal(a.loc[first, cols], b.loc[first, cols])
    assert not a.loc[~first, cols].equals(b.loc[~first, cols])  # the corruption really was injected


def test_ratings_ignore_the_future(monkeypatch):
    import kalshiquant.teams as T
    a, g = ratings(), T.games()
    cut = g[(g.season == 2026) & (g.week == 10)].kick_ts.min()
    g2 = g.copy(); g2.loc[g2.kick_ts >= cut, "home_score"] = 99
    monkeypatch.setattr(T, "games", lambda: g2)
    b = ratings()
    wk10 = (a.season * 100 + a.week) <= 202610
    pd.testing.assert_series_equal(a.rm[wk10], b.rm[wk10])


def test_no_order_code_anywhere():
    for f in (DATA.parent / "kalshiquant").glob("*.py"):
        s = f.read_text().lower()
        assert "portfolio/orders" not in s and "private_key" not in s and ".post(" not in s, f
