"""Version 2 of the NFL forecasts: nothing looks ahead, the calibration code is right, and the frozen output stays put. Offline."""
import json
import numpy as np, pandas as pd, pytest
from kalshiquant import nfl_v2 as V
from kalshiquant.config import DATA, RAW

if not (RAW / "games.csv").exists() or not (DATA / "features.parquet").exists():
    pytest.skip("no local NFL data", allow_module_level=True)


@pytest.fixture(scope="module")
def raw():
    g = V.load_games()
    d = pd.read_parquet(DATA / "features.parquet")
    return g, d[V.before_cut(d)]


@pytest.fixture(scope="module")
def built(raw):
    g = V.teams(raw[0])
    return g, V.players(raw[1], g)


def spoil(d, m, cols):
    d, r = d.copy(), np.random.default_rng(3)
    for c in cols:
        d[c] = d[c].astype(float)
        d.loc[m, c] = d.loc[m, c] * r.uniform(1.2, 2, m.sum()) + 7
    return d


def test_reserved_weeks_never_load(raw):
    g, _ = raw
    assert not ((g.season == 2026) & (g.week >= 10)).any() and (g.season <= 2026).all()
    h = V.old_ratings()
    assert not ((h.season == 2026) & (h.week >= 10)).any()


def test_no_sportsbook_line_or_game_weather():
    used = {c for s in V.COLS.values() for c in s}
    assert not used & {"line", "total_line", "spread_line", "temp", "wind"}


def test_team_forecasts_ignore_the_future(raw, built, monkeypatch):
    g, cut = raw[0], raw[0].kick_ts[raw[0].wk == 202412].min()
    m = g.kick_ts >= cut
    bad = spoil(g, m, ["home_score", "away_score"])
    bad["margin"], bad["points"] = bad.home_score - bad.away_score, bad.home_score + bad.away_score
    read, ids = pd.read_parquet, set(g.game_id[m])

    def fake(p, *a, **k):
        d = read(p, *a, **k)
        return spoil(d, d.game_id.isin(ids), ["passing_yards", "rushing_yards", "passing_epa", "rushing_epa"]) if "player_week" in str(p) else d
    monkeypatch.setattr(V.pd, "read_parquet", fake)
    b, a = V.teams(bad), built[0]
    early = (a.wk <= 202412).values
    np.testing.assert_allclose(a.loc[early, ["rm", "rt"]], b.loc[early, ["rm", "rt"]], rtol=1e-9, equal_nan=True)
    assert not np.allclose(a.rm[~early], b.rm[~early])  # the spoiled scores really were used later


def test_player_inputs_ignore_the_future(raw, built):
    g, d = built[0], raw[1]
    cut = d.kick_ts[(d.season == 2024) & (d.week == 12)].min()
    b, a = V.players(spoil(d, d.kick_ts >= cut, V.USE + ["tgt_sh", "car_sh", "offense_pct"]), g), built[1]
    cols = V.QB + V.SHARE + V.MATES
    early = (a.kick_ts <= cut).values
    pd.testing.assert_frame_equal(a.loc[early, cols], b.loc[early, cols])
    assert not a.loc[~early, cols].equals(b.loc[~early, cols])


def test_team_mates_who_did_not_play_do_not_show(raw, built):
    """Removing half of one week's players must not change the inputs of the others: who really played is not known in advance."""
    g, d = built[0], raw[1]
    d = d[(d.season == 2024) & (d.week <= 8)]
    gone = (d.week == 8) & (d.gsis_id.map(lambda x: int(x[-1]) % 2 == 0)) & (d.posn != 0)
    a, b = (V.players(x, g).set_index(["game_id", "gsis_id"]).sort_index() for x in (d, d[~gone]))
    cols = V.SHARE + V.MATES + ["qb_same", "qstarts", "q_ypa"]
    assert gone.sum() > 50
    pd.testing.assert_frame_equal(a.loc[b.index, cols], b[cols])


def test_past_misses_come_from_earlier_games(built):
    g = built[0]
    t0 = g.kick_ts[g.wk == 202401].min()
    a, b = V.Misses(g, t0), V.Misses(spoil(g, g.kick_ts >= t0, ["margin", "points"]), t0)
    assert a.margin(7, 3.5) == b.margin(7, 3.5) and a.total(44, 40.5) == b.total(44, 40.5)
    assert abs(a.margin(6, 0) + a.margin(-6, 0) - 1) < .02  # the two sides of a winner market add up
    assert a.margin(6, -3.5) > a.margin(6, 3.5) > a.margin(6, 13.5)


def test_expected_starter_when_the_schedule_has_none(raw):
    g = raw[0].tail(300).copy()
    i = g.index[-1]
    g.loc[i, "home_qb_id"] = None
    got, t = V.fill_starters(g).home_qb_id[i], g.home_team[i]
    assert got in set(g.home_qb_id[g.home_team == t]) | set(g.away_qb_id[g.away_team == t])


def test_quality_finds_planted_miscalibration():
    r = np.random.default_rng(0)
    x = r.normal(0, 1, 60000)
    f = lambda z: 1 / (1 + np.exp(-z))
    y = r.random(60000) < f(x)
    good, shy, low = (V.quality(f(z), y) for z in (x, x / 1.5, x - .4))
    assert abs(good["slope"] - 1) < .04 and abs(good["intercept"]) < .04
    assert abs(shy["slope"] - 1.5) < .06 and abs(low["intercept"] - .4) < .04
    assert good["log_loss"] < min(shy["log_loss"], low["log_loss"])


def test_gain_sign_and_zero():
    r = np.random.default_rng(1)
    p = r.uniform(.1, .9, 5000)
    d = pd.DataFrame(dict(y=(r.random(5000) < p).astype(float), new=p, old=.5, wk=np.arange(5000) % 40))
    assert V.gain(d)["lo"] > 0
    assert V.gain(d.assign(new=d.old))["gain"] == 0


def test_tail_matches_the_old_method_and_is_monotone():
    from kalshiquant.props import Tail
    r = np.random.default_rng(2)
    mu = r.uniform(5, 80, 3000)
    y = r.poisson(mu).astype(float)
    x, T = np.array([12., 40., 70.]), np.array([10., 40., 90.])
    old = Tail(mu, y)
    np.testing.assert_allclose(V.nearest(mu, y, x, T, 500), [old.prob(a, b) for a, b in zip(x, T)], atol=1e-9)
    past = pd.DataFrame(dict(mu=mu, y=y, pos=np.where(np.arange(3000) % 2, "WR", "RB"), starter=1))
    for s in V.STATS:
        p = V.tail(past, s, np.full(8, 40.), np.array(["WR"] * 8), np.arange(5, 85, 10))
        assert (np.diff(p) <= 0).all() and 0 < p[-1] < p[0] < 1


@pytest.mark.skipif(not V.REPORT.exists() or "frozen" not in json.loads(V.REPORT.read_text()), reason="not frozen yet")
def test_frozen_output(built):
    z = json.loads(V.REPORT.read_text())["frozen"]
    assert z["cut"] == list(V.CUT) and z["settings"] == V.SET and z["params"] == V.PARAMS and z["recent"] == V.RECENT
    g, d = built
    gm = g[g.wk == 202609].set_index("game_id")
    for i, v in z["teams"].items():
        assert [gm.rm[i], gm.rt[i]] == pytest.approx(v, abs=.02)
    w = d[(d.season == 2026) & (d.week == 9)]
    for s in V.STATS:
        e = V.eligible(w, s).set_index("gsis_id").loc[list(z["players"][s])].reset_index()
        assert list(V.frozen_means(d, s, e)) == pytest.approx(list(z["players"][s].values()), rel=.03, abs=.05)
    if (V.HOME / "past.parquet").exists():
        assert V.digest(pd.read_parquet(V.HOME / "past.parquet")) == z["past"]
