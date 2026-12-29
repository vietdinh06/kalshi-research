import numpy as np, pandas as pd, pytest
from kalshiquant import economics as E, economics_desk as D

DAY = pd.Timestamp("2027-01-13")  # a Wednesday
CUT = E.decision(DAY)
iso = lambda t: pd.Timestamp(t, unit="s", tz="UTC").isoformat()


def past(end=DAY, start="2026-10-01"):
    days = pd.date_range(start, end - pd.Timedelta(days=1))
    v = np.round(3.3 + np.random.default_rng(1).normal(0, .008, len(days)).cumsum(), 4)
    return pd.DataFrame(dict(value=v, known=[E.decision(d) + 14 * 3600 for d in days]), index=days)


def yahoo(day=DAY, drop=(), finished=True):
    d = pd.bdate_range("2026-01-02", day - pd.Timedelta(days=1)).difference(sorted(D.HOLIDAYS)).difference(pd.to_datetime(list(drop)))
    t = [int((x + pd.Timedelta(hours=9.5)).tz_localize(E.NY).timestamp()) for x in d]
    c = 100 * np.exp(np.random.default_rng(2).normal(0, .02, len(d)).cumsum())
    end = E.decision(day, 16)
    return dict(timestamp=t, indicators=dict(quote=[dict(close=list(c))]), meta=dict(regularMarketTime=end if finished else end - 1800, currentTradingPeriod=dict(regular=dict(end=end))))


def listed(centre, bid=.48, ask=.50, status="active"):
    base = round(centre * 200) / 200
    return [dict(ticker=f"{E.GAS}-27JAN13-{base + k * .005:.4f}", floor_strike=round(base + k * .005, 4), strike_type="greater", status=status, yes_bid_dollars=str(bid), yes_ask_dollars=str(ask),
                 open_time=iso(CUT - 9 * 3600), close_time=iso(CUT + 7 * 3600 - 60)) for k in range(-8, 9)]


class Api:
    def __init__(self, markets):
        self.markets, self.calls = markets, []

    def get(self, path, **kw):
        self.calls.append(kw)
        return dict(markets=self.markets)


@pytest.fixture
def world(monkeypatch):
    rel = past()
    monkeypatch.setattr(D, "_kept", (None, None, None))
    monkeypatch.setattr(D, "frozen", lambda: [-.12, 1.14, .12])
    monkeypatch.setattr(D, "history", lambda api, day: rel.reindex(pd.date_range(rel.index[0], day)))
    return rel


def look(rel, at=CUT + 60, y=None, api=None):
    api = api or Api(listed(rel.value.iloc[-1]))
    y = y or yahoo()
    return D.signals(api, lambda: at, lambda day, now: D.fuel_closes(y, day, now)), api


def test_rows_only_in_the_ten_minutes_after_five_in_new_york(world):
    assert D.target(CUT) == DAY and D.target(CUT + 599) == DAY
    assert E.decision("2026-07-10") == pd.Timestamp("2026-07-09 21:00", tz="UTC").timestamp()
    for t in (CUT - 1, CUT + 600, CUT + 7200, CUT - 43200):
        out, api = look(world, t)
        assert out["rows"] == [] and api.calls == []
    out, api = look(world)
    assert len(out["rows"]) == E.STRIKES and api.calls[0]["event_ticker"] == "KXAAAGASD-27JAN13"


def test_row_shape_shared_event_and_honest_note(world):
    out, _ = look(world)
    assert len({r["event"] for r in out["rows"]}) == 1 and len({r["group"] for r in out["rows"]}) == E.STRIKES
    for r in out["rows"]:
        assert {"ticker", "title", "plain", "plain_no", "chance", "bid", "ask", "quote_ts", "forecast_ts", "closes", "why"} <= set(r)
        assert 0 < r["chance"] < 1 and r["quote_ts"] <= r["forecast_ts"] < r["closes"]
    assert out["edge"] == E.THR == .02 and "did not pass" in out["note"] and "-0.6%" in out["note"] and "missed the test's minimum of 100 bets" in out["note"]


def test_uses_the_blend_and_never_the_forecast_alone(world):
    r = look(world)[0]["rows"]
    f = D._kept[2]
    for x in r:
        k = float(x["ticker"].split("-")[-1])
        z = -.12 + 1.14 * np.log(.49 / .51) + .12 * E.lg(E.above(*f, k))
        assert np.isclose(x["chance"], 1 / (1 + np.exp(-z)))
    assert max(x["chance"] for x in r) < .7  # the forecast alone would say 90% or more on the lowest strikes


def test_missing_or_late_aaa_value_gives_no_row(world):
    keep = world.copy()
    world.loc[world.index[-1], "known"] = CUT + 1
    assert look(world)[0]["rows"] == []
    world.loc[:] = keep
    world.loc[world.index[-3], ["value", "known"]] = np.nan
    assert look(world)[0]["rows"] == []
    world.loc[:] = keep
    assert look(world)[0]["rows"]


@pytest.mark.parametrize("y", [yahoo(drop=["2027-01-12"]), yahoo(drop=["2027-01-05"]), yahoo(finished=False)])
def test_missing_or_unfinished_fund_close_gives_no_row(world, y):
    assert look(world, y=y)[0]["rows"] == []


def test_weekend_and_holiday_need_no_new_close():
    for day in ("2027-01-10", "2027-01-19"):  # decided on a Saturday, and on Martin Luther King Day
        d = pd.Timestamp(day)
        assert D.fuel_closes(yahoo(d), d, E.decision(d)) is not None
    late = pd.Timestamp("2028-01-05")
    assert D.fuel_closes(yahoo(late), late, E.decision(late)) is None  # past the holiday list


@pytest.mark.parametrize("kw", [dict(bid=0), dict(ask=1), dict(bid=.30, ask=.41), dict(bid=.5, ask=.5), dict(status="closed")])
def test_unusable_quotes_give_no_row(world, kw):
    assert look(world, api=Api(listed(world.value.iloc[-1], **kw)))[0]["rows"] == []


def test_settled_contracts_must_agree():
    m = lambda k, res, v="3.3290": dict(event_ticker="KXAAAGASD-26DEC29", expiration_value=v, result=res, floor_strike=k, settlement_ts="2026-12-29T14:20:31Z")
    assert D.settled([m(3.325, "yes"), m(3.33, "no")])[pd.Timestamp("2026-12-29")][0] == 3.329
    for bad in ([m(3.325, "no")], [m(3.325, "yes"), m(3.33, "no", "3.3280")]):
        with pytest.raises(ValueError):
            D.settled(bad)


def test_history_adds_new_days_and_saves_them(tmp_path, monkeypatch):
    rel = past(pd.Timestamp("2026-12-30"))
    monkeypatch.setattr(E, "markets", lambda: None)
    monkeypatch.setattr(E, "releases", lambda m: rel.copy())
    monkeypatch.setattr(D, "SAVED", tmp_path / "v.json")
    calls = []

    class A:
        def pages(self, *a, **kw):
            calls.append(kw)
            return [dict(event_ticker="KXAAAGASD-26DEC30", expiration_value="3.3", result="no", floor_strike=3.31, settlement_ts="2026-12-30T14:00:00Z")]
    day = pd.Timestamp("2026-12-31")
    for _ in range(2):
        h = D.history(A(), day)
        assert h.value[pd.Timestamp("2026-12-30")] == 3.3 and np.isnan(h.value[day])
    assert len(calls) == 1
