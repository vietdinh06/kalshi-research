import json
import numpy as np, pandas as pd, pytest
from kalshiquant import news_history as N

T0 = N.START
DAYS = 12
FILES = np.arange(T0, T0 + DAYS * N.DAY, 900) + 187.0
MULT = lambda s, t: 1.0


@pytest.fixture(autouse=True)
def every_day(monkeypatch, tmp_path_factory):
    monkeypatch.setattr(N, "REPORTS", tmp_path_factory.mktemp("reports"), raising=False)
    monkeypatch.setattr(N, "SAMPLE", 1)


def world(seed, drift=0.0, events=60, jumps=10):
    """Contracts whose midpoint is a fair random walk with jumps, half of them with a headline. `drift`: how much of a news jump repeats over the next 20 hours."""
    r, n = np.random.default_rng(seed), DAYS * 1440
    paths, meta, news = {}, {}, []
    ts = T0 + 60.0 * np.arange(1, n + 1)
    for k in range(events):
        step = np.where(r.random(n) < .02, r.choice([-.01, .01], n), 0.0)
        for j in range(jumps):
            at, size = r.integers(200, n - 1600), r.choice([-1, 1]) * r.choice([.03, .04, .06])
            step[at] += size
            if j % 2:
                news.append((T0 + at * 60 + 187.0, f"E{k}", f"Headline {k} {j}"))
                slots = at + 100 + np.arange(20) * 55
                step[slots] += drift * size / 20
        x, lo, hi = .5, .02, .98
        mid = np.empty(n)
        for i, s in enumerate(step):  # absorbed at the ends, so it stays a fair price
            x = x if x in (lo, hi) else min(hi, max(lo, x + s))
            mid[i] = x
        paths[f"M{k}"] = N.Path(ts, mid - .01, mid + .01, np.full(n, 5000.0))
        meta[f"M{k}"] = (f"E{k}", f"S{k}", T0 + 99 * N.DAY, np.nan)
    return paths, meta, pd.DataFrame(news, columns=["ts", "event", "title"])


def run(w, start=T0 + 2 * N.DAY, stop=T0 + (DAYS - 1) * N.DAY, **k):
    paths, meta, news = w
    return N.trades(paths, meta, FILES, N.coverage(FILES, news), MULT, start, stop, **k)


def test_fair_prices_give_no_false_profit():
    """With fair prices the later move is zero on average, the return is minus the costs, and the news test passes no more often than it should."""
    later, roi, wins = [], [], 0
    for seed in range(20):
        d = run(world(seed))
        news = d[d.arm == "news"]
        assert len(news) > 100 and (d.arm == "no news").sum() > 100
        later.append((news.exit_mid - news.mid).mean())
        roi.append(news.pnl.sum() / news.cost.sum())
        wins += N.versus(d, n=400)["r95"][0] > 0
    assert abs(np.mean(later)) < 3 * np.std(later) / 20 ** .5 + 1e-4
    assert np.mean(roi) < -.03 and max(roi) < .05
    assert wins <= 3


def test_a_real_effect_is_found():
    d = run(world(3, drift=1.5))
    v = N.versus(d, n=400)
    assert v["r95"][0] > 0 and N.interval(d[d.arm == "news"], n=400)["before_costs"] > 2


def spoil(w, cut):
    """Everything after the cut changed: prices, open interest and headlines."""
    paths, meta, news = w
    r = np.random.default_rng(1)
    out = {}
    for t, p in paths.items():
        late = p.ts > cut
        bid = np.where(late, r.uniform(.1, .8, len(p.ts)), p.bid)
        out[t] = N.Path(p.ts, bid, np.where(late, bid + .02, p.ask), np.where(late, 9e9, p.oi))
    extra = pd.DataFrame([(cut + 1.0 + i, f"E{i % 60}", f"Fake story number {'x' * i}") for i in range(300)], columns=news.columns)
    return out, meta, pd.concat([news[news.ts <= cut], extra])


def entries(d, cut):
    cols = ["ts", "ticker", "arm", "yes", "move", "price", "spread"]
    return d[d.ts <= cut][cols].reset_index(drop=True)


def test_nothing_before_a_cut_depends_on_what_comes_after(monkeypatch):
    w, cut = world(5), T0 + 6 * N.DAY + 1234
    a, b = (entries(run(x), cut) for x in (w, spoil(w, cut)))
    assert len(a) > 100
    pd.testing.assert_frame_equal(a, b)
    at = N.Path.at
    monkeypatch.setattr(N.Path, "at", lambda self, t: at(self, t + 1800))  # a planted leak has to show
    a, b = (entries(run(x), cut) for x in (w, spoil(w, cut)))
    assert not a.equals(b)


def test_news_counts_from_the_publication_time():
    news = pd.DataFrame([(FILES[300], "E", "Story one"), (FILES[300], "E", "Story one"), (FILES[310], "E", "Story one")], columns=["ts", "event", "title"])
    burst, quiet = N.coverage(FILES, news)["E"]
    assert np.flatnonzero(burst).tolist() == [300, 301, 302, 303]  # the repeat at 310 is the same title
    assert not quiet[300:334].any() and quiet[299] and quiet[334]


def test_usual_coverage_is_not_news():
    news = pd.DataFrame([(t, "E", f"Story {'a' * i}") for i, t in enumerate(FILES[:600])], columns=["ts", "event", "title"])
    burst, quiet = N.coverage(FILES, news)["E"]
    assert not burst[300:600].any() and not quiet[1:600].any()


def test_quotes_carry_forward_and_empty_sides_count_as_worthless():
    p = N.Path([100, 200], [.4, np.nan], [.5, 0], [10, 20])
    b, a, oi = p.at(np.array([99, 100, 199, 200, 999]))
    assert np.isnan(b[0]) and b[1:].tolist() == [.4, .4, 0, 0] and a[1:].tolist() == [.5, .5, 1, 1] and oi[4] == 20


def test_settlement_replaces_the_exit_and_has_no_fee():
    ts = T0 + 60.0 * np.arange(1, DAYS * 1440)
    mid = np.where(ts < T0 + 5 * N.DAY, .40, .50)
    p = {"M": N.Path(ts, mid - .01, mid + .01, np.full(len(ts), 5000.0))}
    d = N.trades(p, {"M": ("E", "S", T0 + 5.5 * N.DAY, 1.0)}, FILES, {}, MULT, T0, T0 + 11 * N.DAY)
    assert len(d) == 1 and d.settled[0] and d.exit[0] == 1 and d.price[0] == pytest.approx(.51)
    assert d.fee[0] == pytest.approx(1.75) and d.pnl[0] == pytest.approx(1 - .51 - .0175)
    d = N.trades(p, {"M": ("E", "S", T0 + 99 * N.DAY, np.nan)}, FILES, {}, MULT, T0, T0 + 11 * N.DAY)
    assert d.exit[0] == pytest.approx(.49) and d.fee[0] == pytest.approx(3.5) and d.pnl[0] == pytest.approx(-.055)


def test_fees_follow_the_dated_changes():
    m = N.multiplier({"A": 0, "B": 1, "C": 0}, [dict(series_ticker="A", scheduled_ts="2026-07-28T00:00:00Z", fee_multiplier=0)])
    assert m("A", N.TS("2026-07-27")) == 1 and m("A", N.TS("2026-07-29")) == 0 and m("B", 0) == 1 and m("C", 0) == 0


def test_no_busy_hour_is_missed():
    r = np.random.default_rng(2)
    ts = T0 + 60 * np.arange(1, 14401)
    mid = np.clip(.5 + np.cumsum(np.where(r.random(14400) < .02, r.choice([-.01, .01], 14400), 0)), .06, .94)
    d = pd.DataFrame(dict(ts=ts, bid=mid - .01, ask=mid + .01))
    g = d.groupby((d.ts - 1 - T0) // 3600)
    h = pd.DataFrame({"ts": g.ts.max(), **{f"{s}_{k}": g[s].agg(f) for s in ("bid", "ask") for k, f in (("open", "first"), ("high", "max"), ("low", "min"))}, "bid": g.bid.last(), "ask": g.ask.last()})
    h = h.reset_index(drop=True).assign(ticker="M", oi=5000.0)
    got = set(N.busy(h).ts)
    move = np.abs(mid[60:] - mid[:-60]) >= .03 - 1e-9
    need = {int(T0 + 3600 * np.ceil((t - T0) / 3600)) for t in ts[60:][move]}
    assert need and need <= got


def test_matching():
    df = {"trump": 4000, "senate": 300, "texa": 700, "republican": 350, "poll": 500, "fed": 300, "chair": 250, "ken": 100, "paxton": 20, "john": 900, "cornyn": 20, "primary": 400}
    ev = {"TX": [("Will Ken Paxton win the Texas Republican Senate primary?", "Ken Paxton"), ("Will John Cornyn win the Texas Republican Senate primary?", "John Cornyn")],
          "FED": [("Will Trump next nominate Judy Shelton as Fed Chair?", "Judy Shelton"), ("Will Trump next nominate Kevin Hassett as Fed Chair?", "Kevin Hassett")]}
    m = N.Matcher(ev, df, 220000)
    assert m.match("Paxton leads in new Texas Senate poll") == ["TX"]
    assert m.match("Trump picks Kevin Hassett as Fed chair") == ["FED"]
    assert m.match("Trump visits Texas") == [] and m.match("Ken Burns has a new film") == [] and m.match("Paxton family wins bakery prize") == []


def test_a_party_name_does_not_pick_a_race():
    ev = {s: [(f"Will {p}s win the Senate race in {n}?", f"{p} party") for p in ("Republican", "Democratic")] for s, n in (("OH", "Ohio"), ("ME", "Maine"))}
    m = N.Matcher(ev, {"senate": 300, "race": 600, "ohio": 300, "maine": 150, "democrat": 500}, 220000)
    assert m.match("Democrats drop out of Maine's Senate race") == ["ME"]


def test_later_periods_stay_shut():
    with pytest.raises(SystemExit):
        N.period("final")
    with pytest.raises(ValueError):
        N.candles(None, "X", "hist", N.STOP, N.STOP + 60, 1)


def test_sports_crypto_and_weather_are_left_out():
    s = lambda t, c="Politics": dict(ticker="KXA", title=t, category=c, volume_fp="5000", tags=None)
    assert N.wanted(s("Next Fed chair")) and not N.wanted(s("Bitcoin reserve")) and not N.wanted(s("Super Bowl halftime show", "Entertainment")) and not N.wanted(s("Game winner", "Sports"))


def test_minutes_are_read_wherever_a_trade_is_possible(monkeypatch):
    """A rule run on the downloaded parts only gives the same trades as one run on everything."""
    monkeypatch.setattr(N, "SAMPLE", 4)
    paths, meta, news = world(8, events=30)
    cover = N.coverage(FILES, news)
    m = pd.DataFrame([dict(ticker=t, event_ticker=v[0], src="hist") for t, v in meta.items()])
    hours = []
    for t, p in paths.items():
        d = pd.DataFrame(dict(ts=p.ts, bid=p.bid, ask=p.ask))
        g = d.groupby((d.ts - 1 - T0) // 3600)
        h = pd.DataFrame({"ts": g.ts.max(), **{f"{s}_{k}": g[s].agg(f) for s in ("bid", "ask") for k, f in (("open", "first"), ("high", "max"), ("low", "min"))}, "bid": g.bid.last(), "ask": g.ask.last()})
        h = h.reset_index(drop=True).assign(ticker=t, oi=5000.0)
        same = (h[["bid_high", "bid_low", "bid"]].values == h.bid.shift().values[:, None]).all(1)
        hours.append(h[~same])  # Kalshi leaves out hours in which nothing changed
    hours = pd.concat(hours)
    a, b = T0 + 3 * N.DAY, T0 + DAYS * N.DAY
    monkeypatch.setattr(N, "period", lambda name: (a, b))
    monkeypatch.setattr(N, "contracts", lambda name="choose": m)
    monkeypatch.setattr(N, "load_news", lambda name="choose": (FILES, news))
    monkeypatch.setattr(N, "load_hours", lambda name="choose": hours)
    monkeypatch.setattr(N, "unmatchable", lambda m: set())
    jobs, part = N.minute_jobs(), {}
    assert 0 < sum(z - s for _, _, s, z in jobs) < .8 * len(paths) * (b - a)
    for t, p in paths.items():
        keep = np.isin(p.ts, hours[hours.ticker == t].ts)
        for _, _, s, z in (j for j in jobs if j[0] == t):
            keep |= (p.ts >= s) & (p.ts <= z)
        part[t] = N.Path(p.ts[keep], p.bid[keep], p.ask[keep], p.oi[keep])
    files = FILES[(FILES >= a) & (FILES < b)]
    cover = N.coverage(files, news)
    full, some = (N.trades(x, meta, files, cover, MULT, a, b - N.DAY) for x in (paths, part))
    assert (full.arm == "news").sum() > 30 and (full.arm == "no news").sum() > 10
    pd.testing.assert_frame_equal(full, some)


# ---------- corrections after the audit of 2026-12-31, by its numbers ----------
def quotes(rows, close=T0 + 99 * N.DAY, news=None, **k):
    """Trades on hand-made quotes: {ticker: [(time, bid, ask)]}, one event."""
    paths = {t: N.Path(*zip(*[(ts, b, a, 5000) for ts, b, a in r])) for t, r in rows.items()}
    cover = N.coverage(FILES, news) if news is not None else {}
    return N.trades(paths, {t: ("E", "S", close, np.nan) for t in rows}, FILES, cover, MULT, T0, T0 + 11 * N.DAY, **k)


@pytest.mark.parametrize("before,after", [((.10, np.nan), (.10, .14)), ((np.nan, .14), (.10, .14)), ((.10, .14), (np.nan, .05)), ((.90, .94), (.95, np.nan)), ((.10, 1.0), (.10, .14)), ((0.0, .14), (.10, .14))])
def test_1_a_missing_quote_is_not_a_move(before, after):
    t = T0 + N.DAY
    assert not len(quotes({"M": [(T0, *before), (t, *after)]}))
    d = quotes({"M": [(T0, *before), (t, *after)], "Real": [(T0, .40, .42), (t, .46, .48)]})
    assert d.ticker.tolist() == ["Real"]


def test_1_a_missing_side_at_the_exit_uses_the_bid():
    t = T0 + N.DAY
    up, down = [(T0, .40, .42), (t, .46, .48)], [(T0, .46, .48), (t, .40, .42)]
    d = quotes({"M": up + [(t + 7200, .44, np.nan)]}).iloc[0]
    assert d.yes and d.exit == pytest.approx(.44) and d.exit_mid == pytest.approx(.44)
    d = quotes({"M": up + [(t + 7200, np.nan, .48)]}).iloc[0]
    assert d.exit == 0 and d.exit_mid == 0
    d = quotes({"M": down + [(t + 7200, np.nan, .44)]}).iloc[0]  # NO is sold at one minus the offer
    assert not d.yes and d.exit == pytest.approx(.56) and d.exit_mid == pytest.approx(.56)
    d = quotes({"M": down + [(t + 7200, .40, np.nan)]}).iloc[0]
    assert d.exit == 0 and d.exit_mid == 0


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A small finished download: two contracts, one busy hour each, and every day's headlines."""
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "client", lambda *a: None)
    m = pd.DataFrame([dict(ticker=t, event_ticker="E", series="S", src="hist", title="Will Zork win the Quux prize?", yes_sub_title=t, open=T0 - 9 * N.DAY, close=T0 + 400 * N.DAY, settlement_value_dollars=None) for t in "AB"])
    monkeypatch.setattr(N, "contracts", lambda name="choose": m)
    monkeypatch.setattr(N, "rarity", lambda: ({}, 220000))
    hour = T0 + 5 * N.DAY

    def candles(api, ticker, src, a, b, minutes, limit=None):
        step = minutes * 60
        return [(t, ts, *([.4] * 4 if ts < hour else [.5] * 4), *([.42] * 4 if ts < hour else [.52] * 4), 5000.0, 1.0) for t in ticker.split(",") for ts in range(int(a) // step * step + step, int(b) + 1, step)][:3000]
    monkeypatch.setattr(N, "candles", candles)
    (tmp_path / "stories").mkdir()
    for d in range(N.WARM, N.STOP - N.DAY, N.DAY):
        f = tmp_path / "stories" / pd.Timestamp(d, unit="s").strftime("%Y%m%d.parquet")
        pd.DataFrame({"ts": [d + 187]}).to_parquet(f.with_suffix(".files"))
        pd.DataFrame([(d + 187, "E", "Zork wins the Quux prize")] if d == T0 + 5 * N.DAY else [], columns=["ts", "event", "title"]).to_parquet(f)
    N.fetch_hours()
    N.fetch_minutes()
    return tmp_path


def test_2_choose_stops_if_anything_is_missing(folder, monkeypatch):
    assert N.problems("choose") == []
    monkeypatch.setattr(N, "load_paths", lambda *a: pytest.fail("prices were read"))
    for f in ("stories/20260715.parquet", "stories/20260715.files", "hours_hist/0000.parquet", "minutes/0000.parquet", "minutes/jobs.json"):
        keep = (folder / f).read_bytes()
        (folder / f).unlink()
        assert N.problems("choose"), f
        with pytest.raises(SystemExit):
            N.choose()
        (folder / f).write_bytes(keep)
    assert N.problems("choose") == []


def test_2_a_job_the_download_never_had_is_found(folder, monkeypatch):
    need = N.minute_jobs()
    monkeypatch.setattr(N, "minute_jobs", lambda name="choose": need + [("C", "hist", T0, T0 + 3600)])
    assert any("minute" in p for p in N.problems("choose"))


def test_3_parts_of_another_job_list_are_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "candles", lambda api, t, src, a, b, m, limit=None: [(t, a + 60, *[.5] * 10)])
    a, b, c = (("A", "hist", 0, 600), ("B", "hist", 0, 600), ("A2", "hist", 0, 600))
    N.pull(None, [a, b], "minutes", 1, size=1)
    N.pull(None, [a, b], "minutes", 1, size=1)
    with pytest.raises(SystemExit):
        N.pull(None, [a, c, b], "minutes", 1, size=1)
    (tmp_path / "minutes" / "jobs.json").unlink()
    with pytest.raises(SystemExit):  # parts without a record are not trusted
        N.pull(None, [a, b], "minutes", 1, size=1)
    with pytest.raises(SystemExit):  # and a list that does not fit them cannot be recorded
        N.adopt("minutes", [a, c, b], 1, size=1)
    assert not (tmp_path / "minutes" / "jobs.json").exists()
    N.adopt("minutes", [a, b], 1, size=1)
    N.pull(None, [a, b], "minutes", 1, size=1)
    assert sorted(N.load_parts("minutes").ticker) == ["A", "B"]


def test_3_only_new_jobs_are_fetched_into_a_new_folder(folder, monkeypatch):
    old = {f: f.read_bytes() for f in (folder / "minutes").iterdir()}
    need = N.minute_jobs()
    a, b = need[0][2:]
    monkeypatch.setattr(N, "minute_jobs", lambda name="choose": sorted(need + [("A", "hist", b - 3600, b + 7200), ("C", "hist", a, b)]))
    N.fetch_minutes()
    jobs = json.loads((folder / "minutes_2" / "jobs.json").read_text())["jobs"]
    assert jobs == [["A", "hist", b, b + 7200], ["C", "hist", a, b]]
    assert old == {f: f.read_bytes() for f in (folder / "minutes").iterdir()} and N.problems("choose") == []
    N.fetch_minutes()
    assert not (folder / "minutes_3").exists()


def test_3_missing_parts_of_a_range():
    assert N.missing([("A", "hist", 0, 100), ("B", "live", 0, 10)], [("A,X", "live", 20, 40), ("A", "hist", 35, 60)]) == [("A", "hist", 0, 20), ("A", "hist", 60, 100), ("B", "live", 0, 10)]


def test_4_a_match_cannot_use_a_contract_that_did_not_exist_yet(monkeypatch):
    m = pd.DataFrame([("OLD", "E", 0), ("NEW", "E", 1000), ("SOLO", "F", 1000)], columns=["ticker", "event_ticker", "open"])
    m["title"], m["yes_sub_title"] = ["Who will win the Quux prize?"] * 2 + ["Will Fnord happen in Blargistan?"], ["Zork", "Wibble", ""]
    monkeypatch.setattr(N, "rarity", lambda: ({"prize": 300, "quux": 5000}, 220000))
    news = pd.DataFrame([(500, "E", "Wibble gets prize"), (1000, "E", "Wibble gets prize"), (500, "E", "Zork gets prize"), (500, "F", "Fnord in Blargistan"), (1500, "F", "Fnord in Blargistan")], columns=["ts", "event", "title"])
    assert N.known(news, m)[["ts", "event"]].values.tolist() == [[1000, "E"], [500, "E"], [1500, "F"]]


def test_5_a_repeated_headline_is_not_quiet():
    news = pd.DataFrame([(FILES[300], "E", "Story one"), (FILES[332], "E", "Story one")], columns=["ts", "event", "title"])
    burst, quiet = N.coverage(FILES, news)["E"]
    assert not burst[332] and not quiet[332:356].any() and quiet[356] and quiet[331]


def sets_with(primary, others):
    make = lambda later: pd.DataFrame(dict(series=[f"S{i}" for i in range(40)], exit_mid=.5 + np.asarray(later), mid=.5, pnl=np.asarray(later) - .02, cost=.52))
    return [make(primary)] + [make(x) for x in others]


def test_7_luck_compares_the_primary_with_the_best_of_four_flips():
    r = np.random.default_rng(0)
    noise = [r.normal(0, .05, 40) for _ in range(3)]
    assert N.flips(sets_with(np.full(40, .05), noise)) < .05
    # a strong secondary variant must not lend its result to a weak primary
    assert N.flips(sets_with(r.normal(0, .05, 40), [np.full(40, .05)] + noise[:2])) > .3


def test_8_the_range_uses_the_lowest_low_end():
    """One series with a run of large wins makes the series range the widest, but bad days make the day range reach lower."""
    r = np.random.default_rng(1)
    day = np.arange(300) % 12
    d = pd.DataFrame(dict(series=[f"S{i}" if i % 10 else "BIG" for i in range(300)], event=[f"E{i}" for i in range(300)], ts=T0 + N.DAY * day, move=.04, price=.5, spread=.01, mid=.495, cost=.52, arm="news"))
    d["pnl"] = r.normal(0, .01, 300) + np.where(day < 2, -.4, .08) + np.where(d.series == "BIG", .9, 0)
    d["exit_mid"] = d.pnl + .5
    quiet = d.assign(arm="no news", series="Q" + d.series, event="Q" + d.event, pnl=0.0)
    for x, k in ((N.interval(d, n=2000), 3), (N.versus(pd.concat([d, quiet], ignore_index=True), n=2000), 1)):
        ends = x["ranges"]
        widest, lowest = max(ends, key=lambda b: ends[b][-1] - ends[b][0]), min(ends, key=lambda b: ends[b][0])
        assert widest != lowest, ends
        assert x["r99" if k == 3 else "r95"][0] == ends[lowest][0]


def test_9_unmatched_news_trades_are_left_out_and_reported():
    d = pd.DataFrame(dict(series=list("abcd"), event=list("abcd"), ts=T0, move=[.04, .04, .2, .04], price=.5, spread=.01, mid=.495, exit_mid=.5, cost=.52, pnl=[.1, .0, 9, .0], arm=["news", "no news", "news", "news"]))
    v = N.versus(d, n=50)
    assert v["share_unmatched"] == pytest.approx(1 / 3) and v["cents"] == pytest.approx(5)


def test_9_the_daily_limit_is_separate_for_news_and_no_news():
    t = T0 + 5 * N.DAY
    rows = [(T0, .40, .42), (t, .46, .48), (t + 9 * 3600, .52, .54)]
    news = pd.DataFrame([(t + 9 * 3600, "E", "Story")], columns=["ts", "event", "title"])
    d = quotes({"M": rows}, news=news)
    assert d.arm.tolist() == ["no news", "news"] and d.ts.diff().iloc[1] < N.DAY


CANNOT = {"NOWORDS": [("Who will win?", "Zork")], "NONAME": [("ADP employment change in Aug 2026?", "Above 50,000")], "LIGHT": [("Will Republicans win the U.S. Senate in 2026?", "Republican party"), ("Will Democrats win the U.S. Senate in 2026?", "Democratic party")],
          "COMMON": [("Trump said Senate House war deal vote?", "Yes")]}
CAN = {"TITLE": [("Will Zork visit Blargistan before 2027?", "Before 2027")], "NAMED": [("Who will win the Quux prize?", "Fnord"), ("Who will win the Quux prize?", "Wibble")]}
FREQ = {"adp": 100, "employment": 700, "change": 3000, "senate": 300, "us": 9000, "trump": 4000, "house": 3000, "war": 3000, "deal": 3000, "vote": 2000, "prize": 700}


def test_9_events_no_headline_can_match_are_left_out(monkeypatch):
    """Decided from titles and contract names alone. A headline holding every word of the titles and names is the best case there is."""
    monkeypatch.setattr(N, "rarity", lambda: (FREQ | {"senate": 1500}, 220000))
    ev = CANNOT | CAN
    m = pd.DataFrame([(f"{e}{i}", e, t, x) for e, cs in ev.items() for i, (t, x) in enumerate(cs)], columns=["ticker", "event_ticker", "title", "yes_sub_title"])
    assert N.unmatchable(m) == set(CANNOT)
    best = N.Matcher(ev, *N.rarity())
    assert {e for e, cs in ev.items() if e not in best.match(" ".join(" ".join(c) for c in cs))} == set(CANNOT)


@pytest.mark.parametrize("name", ["choose", "final"])
def test_9_they_are_left_out_of_both_sides_in_both_periods(name, monkeypatch, tmp_path):
    a, b = N.TS("2026-09-01") if name == "final" else T0, None
    b = a + 12 * N.DAY
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "period", lambda n: (a, b))
    m = pd.DataFrame([dict(ticker=t, event_ticker=e, series=e, close=9 * 10 ** 9, settlement_value_dollars=None, src="hist", title="x", yes_sub_title="y") for t, e in (("M1", "GOOD"), ("M2", "NEVER"))])
    files = np.arange(a, b, 900) + 187.0
    news = pd.DataFrame([(files[480], "GOOD", "Story")], columns=["ts", "event", "title"])
    (tmp_path / "series.json").write_text(json.dumps({"GOOD": dict(fee_multiplier=1), "NEVER": dict(fee_multiplier=1)}))
    (tmp_path / "fees.json").write_text("[]")
    ts = a + 60.0 * np.arange(1, 12 * 1440)
    mid = np.where((ts // (2 * N.DAY)) % 2 == 0, .40, .50)
    q = pd.concat([pd.DataFrame(dict(ticker=t, ts=ts, bid=mid - .01, ask=mid + .01, oi=5000.0)) for t in ("M1", "M2")])
    h = q[q.ts % 3600 == 0].assign(bid_high=.49, bid_low=.39, ask_high=.51, ask_low=.41)
    asked = []
    for k, v in dict(contracts=lambda n: asked.append(n) or m, load_news=lambda n: (files, news), unmatchable=lambda x: {"NEVER"}, load_hours=lambda n: h,
                     load_paths=lambda n: {t: N.Path(g.ts, g.bid, g.ask, g.oi) for t, g in q.groupby("ticker")}, interval=lambda d: set(d.event), versus=lambda d: 0, flips=lambda s: 0).items():
        monkeypatch.setattr(N, k, v)
    monkeypatch.setattr("kalshiquant.luck.luck", lambda *a, **k: 0)
    assert {j[0] for j in N.minute_jobs(name)} == {"M1"}
    out = N.score(name)
    assert out["primary"]["news"] | out["primary"]["no_news"] == {"GOOD"} and set(asked) == {name}


# ---------- empty answers ----------
def hollow(folder, monkeypatch, empty, other=(), volume=5000, opened=T0 - 9 * N.DAY, traded=1.0):
    """Starts the small download again, with contracts whose own address answers with nothing. `other`: those the other address does have."""
    import shutil
    for f in ("hours_live", "hours_hist", "minutes"):
        shutil.rmtree(folder / f, ignore_errors=True)
    names, full, asked = [f"C{i:03}" for i in range(200)], N.candles, []
    m = pd.DataFrame([dict(ticker=t, event_ticker="E", series="S", src="hist", title="Will Zork win the Quux prize?", yes_sub_title=t, open=opened if t in empty else T0 - 9 * N.DAY, close=T0 + 20 * N.DAY,
                           settlement_value_dollars=None, volume_fp=str(volume)) for t in names])

    def candles(api, ticker, src, a, b, minutes, limit=None):
        asked.append((ticker, src, minutes))
        if ticker in empty.get(minutes, ()) and not (src == "live" and ticker in other):
            return []
        return [(*r[:-1], traded) for r in full(api, ticker, src, a, b, minutes)]
    monkeypatch.setattr(N, "candles", candles)
    monkeypatch.setattr(N, "contracts", lambda name="choose": m)
    N.fetch_hours()
    N.fetch_minutes()
    return asked


class Empty(dict):
    """Which contracts are empty, by candle length."""
    def __contains__(self, t):
        return any(t in v for v in self.values())


def test_10_an_empty_answer_is_tried_at_the_other_address(folder, monkeypatch):
    asked = hollow(folder, monkeypatch, Empty({60: ["C001"], 1: ["C002"]}), other=["C001", "C002"])
    assert ("C001", "live", 60) in asked and ("C002", "live", 1) in asked and not any(s == "live" for t, s, _ in asked if t not in ("C001", "C002"))
    assert N.problems("choose") == [] and N.empties("choose") == []
    assert {"C001", "C002"} <= set(N.load_paths())  # what the other address had is used
    n = len(asked)
    N.fetch_hours()
    N.fetch_minutes()
    assert len(asked) == n  # and not asked for again


def test_10_an_empty_job_with_trading_inside_stops_the_scoring(folder, monkeypatch):
    hollow(folder, monkeypatch, Empty({1: ["C002"]}))
    assert any("trading" in p for p in N.problems("choose"))


def test_10_an_empty_job_without_trading_is_allowed_and_listed(folder, monkeypatch):
    hollow(folder, monkeypatch, Empty({1: ["C002"]}), traded=0.0)
    assert N.problems("choose") == [] and {(w, j[0]) for w, j, _ in N.empties("choose")} == {("minutes", "C002")}


def test_10_a_contract_that_lived_and_traded_inside_the_period_cannot_be_empty(folder, monkeypatch):
    hollow(folder, monkeypatch, Empty({60: ["C001"]}), opened=T0 + N.DAY)
    assert any("trading" in p for p in N.problems("choose"))


@pytest.mark.parametrize("n,fine", [(2, True), (3, False)])
def test_10_at_most_one_contract_in_a_hundred_may_be_empty(folder, monkeypatch, n, fine):
    hollow(folder, monkeypatch, Empty({60: [f"C{i:03}" for i in range(n)]}))
    assert (N.problems("choose") == []) == fine


def test_10_an_empty_job_that_was_not_retried_is_a_problem(folder, monkeypatch):
    import shutil
    hollow(folder, monkeypatch, Empty({1: ["C002"]}), traded=0.0)
    shutil.rmtree(folder / "retry_minutes")
    assert any("other address" in p for p in N.problems("choose"))


# ---------- the final run: written, not run ----------
def test_6_the_final_period_opens_only_inside_the_final_run(monkeypatch, tmp_path):
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "client", lambda *a: pytest.fail("a download was started"))
    monkeypatch.setattr(N, "Gdelt", lambda *a: pytest.fail("a download was started"))
    for approval in (None, "", "0" * 64):
        with pytest.raises(SystemExit):
            N.final(approval)
    with pytest.raises(SystemExit):
        N.period("final")
    with N.unlocked():
        a, b = N.period("final")
        assert (a, b) == (N.TS("2026-09-01"), N.TS("2026-12-17"))
        class Api:
            def get(self, *a, **k):
                return {"candlesticks": []}
        assert N.candles(Api(), "X", "hist", a, b, 1) == []
        with pytest.raises(ValueError):
            N.candles(Api(), "X", "hist", a, b + 60, 1)
        assert N.story_days("final")[0] == N.TS("2026-08-28") and N.story_days("final")[-1] == N.TS("2026-12-15")
    with pytest.raises(SystemExit):
        N.period("final")
    assert N.folder("choose", "stories") != N.folder("final", "stories") and not list(tmp_path.iterdir())


def test_6_entries_on_15_december_count():
    ts = np.arange(N.TS("2026-12-14"), N.TS("2026-12-17") + 1, 60.0)
    mid = np.where(ts < N.TS("2026-12-15T23:30"), .40, .50)
    files = np.arange(N.TS("2026-12-14"), N.TS("2026-12-16"), 900) + 187.0
    d = N.trades({"M": N.Path(ts, mid - .01, mid + .01, np.full(len(ts), 5000.0))}, {"M": ("E", "S", 9e9, np.nan)}, files, {}, MULT, N.TS("2026-09-01"), N.TS("2026-12-17") - N.DAY)
    assert len(d) == 1 and d.ts[0] < N.TS("2026-12-16") and d.ts[0] + N.DAY <= N.TS("2026-12-17")


GOOD = dict(primary=dict(news=dict(trades=150, series=50, r99=[.001, .2]), versus=dict(r95=[.1, 3.0])), flips=.049, luck_primary=dict(p=.049))


@pytest.mark.parametrize("path,value", [(("primary", "news", "trades"), 149), (("primary", "news", "series"), 49), (("primary", "news", "r99"), [0.0, .2]), (("primary", "versus", "r95"), [0.0, 3]),
                                        (("flips",), .05), (("luck_primary", "p"), .05), (None, 0.0)])
def test_6_every_pass_rule_is_needed(path, value):
    import copy
    out, chose = copy.deepcopy(GOOD), dict(primary=dict(news=dict(roi=.01)))
    assert N.verdict(out, chose)["passed"] and len(N.verdict(out, chose)["rules"]) == 7
    if path is None:
        chose["primary"]["news"]["roi"] = value
    else:
        x = out
        for k in path[:-1]:
            x = x[k]
        x[path[-1]] = value
    v = N.verdict(out, chose)
    assert not v["passed"] and sum(not ok for ok in v["rules"].values()) == 1


def test_6_the_final_is_scored_once(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "fetch_final", lambda: None)
    monkeypatch.setattr(N, "problems", lambda name: ["a part is missing"])
    (N.REPORTS / "news_history_choose.json").write_text(json.dumps(dict(primary=dict(news=dict(roi=.01)), hashes=dict(code=N.approval()))))
    with pytest.raises(SystemExit):
        N.final(N.approval())
    assert not (N.REPORTS / "news_history_final.json").exists()  # nothing was scored, so the one run is still there
    monkeypatch.setattr(N, "problems", lambda name: [])
    monkeypatch.setattr(N, "hashes", lambda name: dict(code=N.approval()))
    runs = []
    monkeypatch.setattr(N, "score", lambda name: runs.append(name) or dict(GOOD))
    N.final(N.approval())
    first = (N.REPORTS / "news_history_final.json").read_text()
    assert json.loads(first)["verdict"]["passed"] and json.loads(first)["hashes"]["code"] == N.approval()
    capsys.readouterr()
    N.final(N.approval())
    log = [json.loads(x) for x in (N.REPORTS / "news_history_runs.jsonl").read_text().splitlines()]
    assert [(x["period"], x["what"]) for x in log] == [("final", "start"), ("final", "result")] and log[0]["hashes"] == log[1]["hashes"] and log[1]["passed"] is True
    assert runs == ["final"] and (N.REPORTS / "news_history_final.json").read_text() == first and "verdict" in capsys.readouterr().out


def test_6_a_final_run_that_broke_off_stays_locked(monkeypatch, tmp_path):
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "fetch_final", lambda: None)
    monkeypatch.setattr(N, "problems", lambda name: [])
    monkeypatch.setattr(N, "hashes", lambda name: dict(code=N.approval()))
    (N.REPORTS / "news_history_choose.json").write_text(json.dumps(dict(primary=dict(news=dict(roi=.01)), hashes=dict(code=N.approval()))))
    monkeypatch.setattr(N, "score", lambda name: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        N.final(N.approval())
    with pytest.raises(SystemExit):
        N.final(N.approval())


def test_6_the_run_record_alone_blocks_a_second_final_run(monkeypatch, tmp_path):
    """Even if the result file is gone."""
    monkeypatch.setattr(N, "DIR", tmp_path)
    monkeypatch.setattr(N, "fetch_final", lambda: pytest.fail("the run went on"))
    (N.REPORTS / "news_history_choose.json").write_text(json.dumps(dict(primary=dict(news=dict(roi=.01)), hashes=dict(code=N.approval()))))
    (N.REPORTS / "news_history_runs.jsonl").write_text(json.dumps(dict(period="choose", what="start")) + "\n" + json.dumps(dict(period="final", what="start")) + "\n")
    with pytest.raises(SystemExit, match="already"):
        N.final(N.approval())


def test_6_results_do_not_go_into_the_plan(monkeypatch):
    before = N.approval()
    monkeypatch.setattr(N, "check", lambda name: None)
    monkeypatch.setattr(N, "score", lambda name: dict(GOOD))
    monkeypatch.setattr(N, "hashes", lambda name: dict(code=before))
    N.choose()
    assert N.approval() == before and (N.REPORTS / "news_history_choose.json").exists()


def test_3_joined_live_jobs_are_not_fetched_again(folder, monkeypatch):
    names = [f"L{i}" for i in range(15)]
    more = pd.DataFrame([dict(ticker=t, event_ticker="E", series="S", src="live", title="Will Zork win the Quux prize?", yes_sub_title=t, open=T0 - 9 * N.DAY, close=T0 + 400 * N.DAY, settlement_value_dollars=None, volume_fp="5000") for t in names])
    m = pd.concat([N.contracts(), more], ignore_index=True)
    monkeypatch.setattr(N, "contracts", lambda name="choose": m)
    N.fetch_hours()
    assert [len(j[0].split(",")) for j in N.record("hours_live")["jobs"]] == [6, 6, 3]
    N.fetch_hours()
    assert not (folder / "hours_live_2").exists()
    m = pd.concat([m, more[:2].assign(ticker=["L90", "L91"])], ignore_index=True)
    N.fetch_hours()
    assert [j[0] for j in N.record("hours_live_2")["jobs"]] == ["L90,L91"]
