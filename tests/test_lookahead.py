"""Rebuilds each market's inputs with everything after a cut-off changed. Nothing decided before the cut-off may move.
Every check also runs with a leak planted in the real code path, which must be caught. Real local data; a market without it is skipped.
Outcomes are only scrambled, never compared with a forecast, so no test is scored here."""
import datetime as dt, re
from pathlib import Path
import numpy as np, pandas as pd, pytest
from kalshiquant import crypto as C, crypto_levels as L, dataset as D, economics as E, evaluate, features as F, props as P, sports as S, teams as T, weather as W

READ, CSV = pd.read_parquet, pd.read_csv


def need(*files):
    for f in files:
        if not Path(f).exists():
            pytest.skip(f"no local data: {Path(f).name}")


def later(when, cut, *cols, strict=False):
    """An edit that spoils `cols` in rows whose time is after the cut (or at it, unless strict).
    The factors are random: one common factor would cancel out in returns and price ratios and hide a leak."""
    def edit(d):
        r = np.random.default_rng(3)
        t = np.asarray(when(d) if callable(when) else d[when])
        m = t > cut if strict else t >= cut
        assert m.any() and not m.all(), "the cut must fall inside the data"
        for c in cols:
            v = pd.to_numeric(d[c], errors="coerce").astype(float)
            d[c] = np.where(m, v * r.uniform(1.2, 2, len(d)) + 7, v)
        return d
    return edit


def spoiled(monkeypatch, edits, f):
    """Runs f while every file whose name matches a pattern in `edits` is spoiled as it is read."""
    hit = set()

    def wrap(read):
        def go(path, *a, **k):
            d = read(path, *a, **k)
            for pat, edit in edits.items():
                if re.fullmatch(pat, Path(path).name):
                    d, _ = edit(d.copy()), hit.add(pat)
            return d
        return go
    with monkeypatch.context() as m:
        m.setattr(pd, "read_parquet", wrap(READ))
        m.setattr(pd, "read_csv", wrap(CSV))
        out = f()
    assert hit == set(edits), f"never read: {set(edits) - hit}"
    return out


def moved(a, b, keys, cols, least=50):
    """Names of the columns that differ. A row that appears or disappears counts too."""
    a, b = (x.set_index(keys)[cols].sort_index() for x in (a, b))
    assert len(a) >= least and a.index.is_unique, "too little to compare"
    if not a.index.equals(b.index):
        return ["rows"]
    return [c for c in cols if not np.allclose(a[c].astype(float), b[c].astype(float), rtol=1e-9, atol=1e-9, equal_nan=True)]


@pytest.fixture(params=[False, True], ids=["as written", "planted leak"])
def leak(request):
    return request.param


def verdict(found, leak):
    assert bool(found) == leak, f"looks ahead: {found}" if found else "the planted leak was not caught"


# ---------- NFL
@pytest.fixture
def nfl(monkeypatch):
    need(F.RAW / "games.csv", F.RAW / "players.parquet", *[F.RAW / f"{k}_{y}.parquet" for k in ("snaps", "player_week", "injuries") for y in (2024, 2025)])
    monkeypatch.setattr(F, "SEASONS", range(2024, 2026))
    g = F.games()
    return g, int(g.kick_ts[(g.season == 2025) & (g.week == 8)].min())


def test_nfl_player_features(monkeypatch, nfl, leak):
    g, cut = nfl
    kick = g.set_index("game_id").kick_ts
    at = lambda d: d.game_id.map(kick).fillna(0)
    csv = lambda d: d.assign(**{c: d[c].where(~d.game_id.isin(kick.index[kick >= cut]), 99) for c in ("home_score", "away_score")},
                             **{c: d[c].where(~d.game_id.isin(kick.index[kick > cut]), 99) for c in ("spread_line", "total_line")})
    # The game's own injury report and line are inputs, so only later ones are spoiled.
    hurt = lambda d: d.assign(report_status=np.where((d.season == 2025) & (d.week > 8), "Out", d.report_status))
    if leak:
        monkeypatch.setattr(F, "_ewm", lambda d, k, c, hl: d.groupby(k, sort=False)[c].transform(lambda x: x.ewm(halflife=hl, ignore_na=True).mean()))
    edits = {"games.csv": csv, r"snaps_2025\.parquet": later(at, cut, "offense_pct"), r"player_week_2025\.parquet": later(at, cut, *F.USE), r"injuries_2025\.parquet": hurt}
    a, b = (x[x.kick_ts <= cut] for x in (F.build(), spoiled(monkeypatch, edits, F.build)))
    verdict(moved(a, b, ["game_id", "gsis_id"], F.FEATS + [f"al_{k}" for k in F.STATS]), leak)


def test_nfl_team_ratings(monkeypatch, nfl, leak):
    g, cut = nfl
    late = set(g.game_id[g.kick_ts >= cut])
    if leak:
        real = T.ratings
        monkeypatch.setattr(T, "ratings", lambda: real().assign(rm=lambda x: x.rm + .01 * x.margin.fillna(0)))
    a = T.ratings()
    b = spoiled(monkeypatch, {"games.csv": lambda d: d.assign(home_score=d.home_score.where(~d.game_id.isin(late), 99))}, lambda: T.ratings())
    keep = lambda x: x[(x.season == 2024) | (x.week <= 8)]
    verdict(moved(keep(a), keep(b), ["game_id"], ["rm", "rt"]), leak)


def test_nfl_player_model(monkeypatch, nfl, leak):
    d = F.build()
    cut = int(d.kick_ts[(d.season == 2025) & (d.week == 5)].min())  # weeks 5 to 8 share one fit
    monkeypatch.setattr(P, "P", P.P | dict(n_estimators=8, n_jobs=1))
    if leak:
        monkeypatch.setattr(P, "FEATS", P.FEATS + ["receptions"])
    a, b = (P.walk_forward(x, "rec", start=2025) for x in (d, later("kick_ts", cut, "receptions")(d.copy())))
    keep = lambda x: x[x.week <= 8]
    verdict(moved(keep(a), keep(b), ["game_id", "gsis_id"], ["mu"]), leak)


def test_nfl_prices_joined_to_forecasts(monkeypatch, tmp_path, leak):
    """The whole dataset step for validation weeks 7 and 8: quotes, past errors and outcome shapes."""
    need(D.KALSHI / "markets.parquet", D.KALSHI / "candles", F.RAW / "games.csv", *[D.DATA / f"wf_{s}.parquet" for s in D.PROP.values()])
    m = READ(D.KALSHI / "markets.parquet")
    m = m[m.game_id.notna() & m.game_id.astype(str).str.match("2026_0[78]_")]
    m = m[m.game_id.isin(sorted(m.game_id.unique())[::4])]
    kick, cut = m.set_index("ticker").kick_ts, int(m.kick_ts.max())
    c = pd.concat([READ(f, filters=[("ticker", "in", m.ticker.tolist())]) for f in (D.KALSHI / "candles").glob("*.parquet")])
    (tmp_path / "candles").mkdir()
    c.to_parquet(tmp_path / "candles" / "few.parquet")
    m.to_parquet(tmp_path / "markets.parquet")
    monkeypatch.setattr(D, "KALSHI", tmp_path)
    if leak:
        real = D.quotes
        monkeypatch.setattr(D, "quotes", lambda m, h: real(m, 0))
    got = []

    def run():
        with monkeypatch.context() as k:
            k.setattr(pd.DataFrame, "to_parquet", lambda self, *a, **q: got.append(self))
            D.main()
        return got.pop()
    g = F.games()
    edits = {"games.csv": lambda d: d.assign(home_score=d.home_score.where(~d.game_id.isin(g.game_id[g.kick_ts >= cut]), 99)),
             r"few\.parquet": later(lambda d: d.end_ts - d.ticker.map(kick) + 3600, 0, "bid", "ask", "volume", "oi", strict=True),
             r"markets\.parquet": lambda d: d.assign(settlement_value_dollars=1 - d.settlement_value_dollars.astype(float)),
             r"wf_.*\.parquet": lambda d: d.assign(**{s: np.where(d.kick_ts >= cut, 300., d[s]) for s in F.STATS.values()})}
    a, b = run(), spoiled(monkeypatch, edits, run)
    verdict(moved(a, b, ["ticker"], ["bid", "ask", "oi", "vol_seen", "model", "book", "rm", "rt"]), leak)


# ---------- crypto
@pytest.mark.parametrize("coin", ["BTC", "ETH"])
def test_crypto_15_minute(monkeypatch, coin, leak):
    need(*[C.DIR / f for f in ("windows.parquet", "quotes.parquet", f"spot_{coin}.parquet")])
    cut = C.VAL + 4 * 86400 + 5 * 60  # inside validation, five minutes into a window
    if leak:
        real = C.features

        def peek(*a):
            w, d = real(*a)
            return w, d.assign(m5=d.m5.shift(-1))
        monkeypatch.setattr(C, "features", peek)
    edits = {rf"spot_{coin}\.parquet": later(lambda d: d.t + 60, cut, "open", "high", "low", "close", strict=True),
             r"quotes\.parquet": later("ts", cut, "bid", "ask", strict=True),
             r"windows\.parquet": lambda d: d.assign(strike=np.where(d.open > cut, d.strike * 1.1, d.strike), y=np.where(d.close > cut, 1 - d.y, d.y))}
    f = lambda: C.panel(coin, C.FINAL)
    a, b = (x[x.ts <= cut] for x in (f(), spoiled(monkeypatch, edits, f)))
    verdict(moved(a, b, ["ticker", "k"], C.HAR + ["px", "basis", "sig", "z", "raw", "m5", "m15", "m60", "bid", "ask", "miss"]), leak)


@pytest.mark.parametrize("coin", ["BTC", "ETH"])
def test_crypto_levels(monkeypatch, coin, leak):
    need(*[L.DIR / f for f in (f"spot_{coin}.parquet", "dvol.parquet", "strikes15.parquet")], L.OLD / "windows.parquet", L.OLD / f"spot_{coin}.parquet")
    cut = L.FINAL + 40 * 86400 + 15 * 60  # after the fit period, at a decision time
    # Only the months around the cut are read, to keep this quick.
    near = lambda c: lambda d: d[(d[c] > L.FINAL - 45 * 86400) & (d[c] < cut + 5 * 86400)]
    small = {rf"spot_{coin}\.parquet": near("t"), r"dvol\.parquet": near("ts"), r"strikes15\.parquet": near("open"), r"windows\.parquet": lambda d: d.iloc[:0]}
    then = lambda pat, edit: lambda d: edit(small[pat](d))
    pats = list(small)
    seen = []

    def once(edit):  # the second file with this name covers later months only
        return lambda d: edit(d) if len(d) and not seen.append(1) else d
    edits = small | {pats[0]: then(pats[0], once(later(lambda d: d.t + 60, cut, "open", "high", "low", "close", strict=True))),
                     pats[1]: then(pats[1], later("ts", cut, "iv", strict=True)), pats[2]: then(pats[2], later("open", cut, "strike", strict=True))}
    if leak:
        real = L.gaps

        def peek(*a):
            g = real(*a)
            return g.assign(basis=g.basis.shift(-1))
        monkeypatch.setattr(L, "gaps", peek)
    a, b = spoiled(monkeypatch, small, lambda: L.Coin(coin)), spoiled(monkeypatch, edits, lambda: L.Coin(coin))
    found = []
    for left in {k for ks in L.LEFT.values() for k in ks}:
        ts = np.arange(cut - 60 * 7200, cut + 1, 7200)
        x, y = (k.at(ts, left).assign(ts=ts) for k in (a, b))
        assert x.px.notna().mean() > .8
        found += moved(x, y, ["ts"], ["px", "width"])
    verdict(found, leak)


# ---------- weather
@pytest.fixture
def weather(monkeypatch):
    """A decision evening in the validation period, its time, and spoiled files. The maximum of the day before is not final by then."""
    need(*[W.DIR / f for f in ("markets.parquet", "nbm.parquet", "highs.parquet")])
    day = next(d for d in W.days(dt.date(2026, 8, 10), dt.date(2026, 8, 20)) if (d - W.FIT).days % 3 == 0)
    cut, unknown = W.utc(day, W.WHEN["evening"][0]), str(day - dt.timedelta(1))
    monkeypatch.setattr(W, "FIT", W.FIT + dt.timedelta(120))  # a multiple of three days keeps the same sample
    shut = lambda d: (pd.to_datetime(d.close_time, format="ISO8601", utc=True) > pd.Timestamp(cut, unit="s", tz="UTC")).values
    y = lambda d: pd.to_numeric(d.settlement_value_dollars)
    return day, cut, {r"highs\.parquet": lambda d: d.assign(high=np.where(d.day >= unknown, 10., d.high)), r"nbm\.parquet": later("posted", cut, "f", "sd", strict=True),
                      r"markets\.parquet": lambda d: d.assign(settlement_value_dollars=np.where(shut(d), 1 - y(d), y(d)))}


def test_weather_forecast(monkeypatch, weather, leak):
    day, cut, edits = weather
    if leak:
        real = W.misses
        monkeypatch.setattr(W, "misses", lambda b, h: real(b, h).assign(bias=lambda x: x.bias + .1 * x.miss.fillna(0)))
    when = lambda m: pd.concat([m[["ticker"]].assign(when=w, T=m.day.map(lambda d: W.utc(d, h)), bid=.4, ask=.42) for w, (h, _, _) in W.WHEN.items()])
    monkeypatch.setattr(W, "quotes", when)  # prices have their own test
    f = lambda: W.panel(day + dt.timedelta(6))
    a, b = (x[x["T"] <= cut] for x in (f(), spoiled(monkeypatch, edits, f)))
    assert (a.day == day).any()
    verdict(moved(a, b, ["ticker", "when"], ["f", "mu", "k", "pm"]), leak)


@pytest.mark.xfail(raises=AttributeError, reason="weather.quotes crashes on its second pass (both tables have end_ts); remove this mark once fixed")
def test_weather_quotes(monkeypatch, weather, leak):
    day, cut, _ = weather
    if len(list((W.DIR / "quotes").glob("*.parquet"))) < 700:
        pytest.skip("weather quotes are not downloaded")
    m = W.events()
    m = m[(m.day >= day - dt.timedelta(6)) & (m.day <= day + dt.timedelta(3))]
    if leak:
        monkeypatch.setattr(W, "WHEN", {k: (h + 3, *v) for k, (h, *v) in W.WHEN.items()})
    edits = {r"KXHIGH.*\.parquet": lambda d: d.assign(**{c: np.where(d.end_ts > cut, d[c] * .9, d[c]) for c in ("bid", "ask")})}
    f = lambda: W.quotes(m).assign(T=lambda x: x["T"] - 3 * 3600 * leak)
    a, b = (x[x["T"] <= cut] for x in (f(), spoiled(monkeypatch, edits, f)))
    verdict(moved(a, b, ["ticker", "when"], ["bid", "ask"]), leak)


# ---------- economics
def test_gas_prices(monkeypatch, leak):
    f = E.DIR / "gas_markets.parquet"
    f = f if f.exists() else E.DIR / "markets.parquet"
    need(f, E.DIR / "uga.parquet", E.DIR / "quotes.parquet")
    day = pd.Timestamp("2026-08-28")
    cut, named = E.decision(day), lambda d: pd.to_datetime(d.event_ticker.str.split("-").str[1], format="%y%b%d", errors="coerce") >= day
    flip = lambda d: d.assign(expiration_value=np.where(named(d), "9.0", d.expiration_value), settlement_value_dollars=np.where(named(d), 1 - pd.to_numeric(d.settlement_value_dollars), pd.to_numeric(d.settlement_value_dollars)))
    if leak:
        real = E.features
        monkeypatch.setattr(E, "features", lambda rel, fuel: real(rel, fuel).assign(d1=lambda x: rel.value.diff().reindex(x.index).fillna(0)))
    edits = {re.escape(f.name): flip, r"uga\.parquet": later("day", np.datetime64(day), "close"), r"quotes\.parquet": later("end_ts", cut, "bid", "ask", strict=True)}
    run = lambda: E.load(E.FINAL - pd.Timedelta(days=1))
    a, b = (x[x.day <= day] for x in (run(), spoiled(monkeypatch, edits, run)))
    if not (a.day == day).any():
        pytest.skip("gas quotes are still being downloaded")
    verdict(moved(a, b, ["ticker"], ["mean", "scale", "model", "bid", "ask", "centre"]), leak)


# ---------- other sports
def test_other_sports(monkeypatch, leak):
    """Only results are spoiled: the file holds one quote per contract, taken four hours before the start. The sample drops games that settled
    too early for their listed start, which uses a later time. The experiment log says so, and it is not checked here."""
    need(S.MARKETS, S.QUOTES)
    cut = S.SPLIT - 5 * 86400  # inside the fit period
    flip = lambda d: d.assign(settlement_value_dollars=1 - pd.to_numeric(d.settlement_value_dollars, errors="coerce"))
    late = lambda d: pd.concat([d[~(m := pd.to_datetime(d.close_time, format="ISO8601", utc=True) >= pd.Timestamp(cut, unit="s", tz="UTC"))], flip(d[m])]).sort_index()

    def run():
        q, out = S.load(), []
        for s, d in q[q.exp < S.SPLIT].groupby("series"):
            tr, te = d[d.exp < cut], d[d.exp >= cut + 6 * 3600]
            if len(tr) >= 100 and len(te):
                out.append(te.assign(p=evaluate.forecast(d if leak else tr, te, "recalibrated price")))
        return pd.concat(out)
    a, b = run(), spoiled(monkeypatch, {re.escape(S.MARKETS.name): late}, run)
    verdict(moved(a, b, ["ticker"], ["p", "mid"]), leak)
