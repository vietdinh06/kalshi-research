import json
from datetime import datetime, timezone
import pytest
from kalshiquant import sports_desk as D

END = datetime(2026, 12, 30, 0, 30, tzinfo=timezone.utc).timestamp()  # start 21:30 UTC, 4:30 pm in New York
START = END - 3 * 3600
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def mk(ticker, sub, end=END, bid=.40, ask=.42, strike=None, opened=END - 86400, status="active"):
    return dict(ticker=ticker, yes_sub_title=sub, expected_expiration_time=iso(end), open_time=iso(opened), floor_strike=strike,
                yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), status=status)


def nba(end=END, **kw):
    c = "26DEC29BOSMIA"
    return [mk(f"KXNBAGAME-{c}-BOS", "Boston", end, **kw), mk(f"KXNBAGAME-{c}-MIA", "Miami", end, **kw),
            mk(f"KXNBATOTAL-{c}-222", "Over 221.5 points", end, strike=221.5, **kw), mk(f"KXNBASPREAD-{c}-BOS5", "Boston wins by over 4.5 points", end, strike=4.5, **kw)]


class Api:
    """Serves a listing, then quotes. `later` replaces contracts in the quotes only."""
    def __init__(self, listed, later=()):
        self.listed, self.quoted = listed, {m["ticker"]: m for m in listed} | {m["ticker"]: m for m in later}

    def pages(self, path, key, series_ticker, **kw):
        return [m for m in self.listed if m["ticker"].startswith(series_ticker + "-")]

    def get(self, path, tickers, **kw):
        return dict(markets=[self.quoted[t] for t in tickers.split(",") if self.quoted.get(t)])


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(D, "_list", (0.0, []))


def look(api, before_start):
    D._list = (0.0, [])
    return D.signals(api, lambda: START - before_start)["rows"]


def test_signals_only_in_the_ten_minutes_after_the_decision_time():
    api = Api(nba())
    assert len(look(api, 3600)) == 4 and len(look(api, 3001)) == 4
    for before in (7200, 3601, 3000, 60, 0, -1, -3600, -86400):
        assert look(api, before) == []


def test_start_comes_from_the_earliest_expiry_of_any_type():
    late = nba(END + 3 * 3600)
    late[2]["expected_expiration_time"] = iso(END)  # only the total carries the true time
    g = D.games(late)["NBA-26DEC29BOSMIA"]
    assert g["start"] == START and g["end"] == END
    assert len(look(Api(late), 3500)) == 4
    assert look(Api(late), 3500 - 3 * 3600) == []  # one hour before the wrong start, the game is already on


def test_start_is_checked_again_with_the_fresh_quotes():
    m = nba()
    earlier = m[2] | dict(expected_expiration_time=iso(END - 2 * 3600))
    assert look(Api(m, [earlier]), 3500) == []


def test_a_game_that_cannot_be_timed_gives_nothing():
    m = nba()
    assert look(Api(m[1:]), 3500) == []                               # one winner contract missing
    assert look(Api(m[2:]), 3500) == []                               # no winner market
    assert look(Api(m, [m[0] | dict(status="closed")]), 3500) == []   # winner market no longer trading
    api = Api(nba(END + 86400))                                       # start is a day after the ticker's date
    D._list = (0.0, [])
    assert D.signals(api, lambda: START + 86400 - 3500)["rows"] == []


@pytest.mark.parametrize("bid,ask", [(0, .42), (.40, 0), (.40, 1), (.40, .51), (.42, .40), (.42, .42), (None, None)])
def test_missing_or_wide_quotes_give_no_row(bid, ask):
    m = nba()
    bad = m[2] | dict(yes_bid_dollars=bid, yes_ask_dollars=ask)
    assert {r["ticker"] for r in look(Api(m, [bad]), 3500)} == {x["ticker"] for x in m} - {bad["ticker"]}


def test_a_contract_missing_from_the_quotes_gives_no_row():
    m = nba()
    api = Api(m)
    api.quoted[m[2]["ticker"]] = None
    assert m[2]["ticker"] not in {r["ticker"] for r in look(api, 3500)}


def test_sample_matches_the_test_caps_and_ignores_late_contracts():
    c = "26DEC29BOSMIA"
    m = nba()[:2] + [mk(f"KXNBATOTAL-{c}-{n}", f"Over {n - .5} points", strike=n - .5) for n in range(200, 210)]
    m.append(mk(f"KXNBASPREAD-{c}-BOS5", "Boston wins by over 4.5 points", strike=4.5, opened=START - 3500))
    rows = look(Api(m), 3500)
    assert sum("TOTAL" in r["ticker"] for r in rows) == 4 and not any("SPREAD" in r["ticker"] for r in rows)


def test_row_follows_the_contract():
    d = D.signals(Api(nba()), lambda: START - 3500)
    assert d["name"] == "sports" and d["every"] == 300 and d["edge"] == .01
    assert "595" in d["note"] and "-2.6%" in d["note"] and "no market type passed" in d["note"]
    r = d["rows"][0]
    assert {"ticker", "title", "plain", "chance", "bid", "ask", "quote_ts", "forecast_ts", "event", "closes", "why"} <= set(r)
    assert r["closes"] == END and r["event"] == "NBA-26DEC29BOSMIA" and 0 < r["chance"] < 1
    assert r["chance"] == D.chance(D.frozen()["KXNBAGAME"], .41)
    json.dumps(d, allow_nan=False)


def test_wording_for_both_sides():
    say = {r["ticker"].split("-", 1)[0] + r["ticker"][-4:]: (r["plain"], r["plain_no"]) for r in look(Api(nba()), 3500)}
    assert say["KXNBAGAME-BOS"] == ("Boston beats Miami", "Miami beats Boston")
    assert say["KXNBAGAME-MIA"] == ("Miami beats Boston", "Boston beats Miami")
    assert say["KXNBATOTAL-222"] == ("Over 221.5 points in Boston at Miami", "Under 221.5 points in Boston at Miami")
    assert say["KXNBASPREADBOS5"] == ("Boston beats Miami by more than 4.5 points", "Boston does not beat Miami by more than 4.5 points")

    c = "26DEC29LFCCFC"
    m = [mk(f"KXEPLGAME-{c}-{k}", v) for k, v in (("LFC", "Liverpool"), ("CFC", "Chelsea"), ("TIE", "Tie"))]
    say = {r["ticker"][-3:]: (r["plain"], r["plain_no"]) for r in look(Api(m), 3500)}
    assert say["LFC"] == ("Liverpool beats Chelsea", "Liverpool does not beat Chelsea")
    assert say["TIE"] == ("Liverpool and Chelsea draw", "Liverpool and Chelsea do not draw")

    c = "26DEC29NYITOR"
    m = [mk(f"KXNHLGAME-{c}-NYI", "New York I"), mk(f"KXNHLGAME-{c}-TOR", "Toronto"), mk(f"KXNHLAST-{c}-TORJTAVARES91-1", "John Tavares: 1+", strike=.5),
         mk(f"KXNHLGOAL-{c}-TORJTAVARES91-2", "John Tavares: 2+", strike=1.5)]
    rows = look(Api(m), 3500)
    assert not any("GAME" in r["ticker"] for r in rows)  # NHL winners are read for the time only
    say = {r["ticker"].split("-")[0]: (r["plain"], r["plain_no"]) for r in rows}
    at = " in New York Islanders at Toronto"
    assert say["KXNHLAST"] == ("John Tavares gets 1 or more assists" + at, "John Tavares does not get an assist" + at)
    assert say["KXNHLGOAL"] == ("John Tavares scores 2 or more goals" + at, "John Tavares scores fewer than 2 goals" + at)


def test_client_stays_inside_its_budget():
    api = D.client()
    for _ in range(100):
        api.lim.ok()
    assert api.lim.rate <= .3
    api.lim.limited()
    assert api.lim.rate < .3


def test_frozen_curves_reproduce_the_fitted_samples_and_are_the_covered_types():
    f = json.loads(D.FROZEN.read_text())
    assert set(D.frozen()) == set(D.COVERED) and f["fitted"] == "2026-12-29"
    for c in f["types"].values():
        assert D.can_bet(c) and c["fit"] >= 100
        for mid, p in c["samples"]:
            assert D.chance(c, mid) == pytest.approx(p, abs=1e-12)


def test_freeze_never_overwrites():
    before = D.FROZEN.read_bytes()
    with pytest.raises(SystemExit):
        D.freeze()
    assert D.FROZEN.read_bytes() == before


# ---------- against the real test data, when it is on this computer ----------
@pytest.fixture(scope="module")
def past():
    from kalshiquant import sports
    if not sports.QUOTES.exists() or not sports.MARKETS.exists():
        pytest.skip("no downloaded sports data")
    return sports


def test_same_forecasts_as_the_final_test(past):
    from kalshiquant.evaluate import forecast
    q, coef = past.load(), D.frozen()
    late = q.exp >= past.SPLIT
    q.loc[late, "y"] = float("nan")  # held-out outcomes are not needed and not used
    for s in D.COVERED:
        d = q[q.series == s]
        te = d[d.exp >= past.SPLIT]
        p = forecast(d[d.exp < past.SPLIT], te, "recalibrated price")
        assert len(te) and [D.chance(coef[s], m) for m in te.mid] == pytest.approx(list(p), abs=1e-9)


def test_same_start_times_and_same_contracts_as_the_final_test(past):
    import pandas as pd
    m = pd.read_parquet(past.MARKETS)
    m = m[m.series.isin([f"KX{lg}{k}" for lg, ks in D.LEAGUES.items() for k in ks])]
    old = past.sample()
    old = old[old.series.isin(D.COVERED)]
    g = D.games(m.astype(object).where(m.notna(), None).to_dict("records"))
    end = {x["m"]["ticker"]: v["end"] for v in g.values() for x in D.sample(v)}
    want = dict(zip(old.ticker, old.exp))
    assert len(want) > 5000 and all(end[t] == e for t, e in want.items())
    # The only extra ones are whole games the test dropped later, once their early finish was known.
    assert not {D.split(t)["game"] for t in set(end) - set(want)} & {D.split(t)["game"] for t in want}
