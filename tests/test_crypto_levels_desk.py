import json
from datetime import datetime
import httpx, numpy as np, pandas as pd, pytest
from kalshiquant import crypto_levels as L, crypto_levels_desk as D

at = lambda s: int(pd.Timestamp(s, tz="America/New_York").timestamp())
MARK = at("2026-12-28 10:15")                      # 45 minutes before 11 AM
iso = lambda t: pd.Timestamp(t, unit="s").strftime("%Y-%m-%dT%H:%M:%SZ")
PX = {"BTC": 48000.0, "ETH": 1550.0}


def bars(coin, end, n=2400, hole=()):
    r = np.random.default_rng(4).normal(0, 4e-4, n)
    px = PX[coin] * np.exp(np.cumsum(r) - r.sum())
    ts = end - 60 * np.arange(n, 0, -1)
    return {int(t): [int(t), p, p, p, p, 1.0] for t, p in zip(ts, px) if t not in hole}


class Http:
    """Coinbase and Deribit. Only shows trades that have happened, and a bar's candle once the bar has started."""
    def __init__(self, clock, hole=(), iv_age=0, copy_age=0, trade_lag=0, busy=False, candle_lag=0):
        self.clock, self.hole, self.iv_age, self.copy_age, self.trade_lag, self.busy, self.candle_lag = clock, hole, iv_age, copy_age, trade_lag, busy, candle_lag
        self.b, self.asked = {c: bars(c, MARK + 3600, 3600, hole) for c in PX}, []

    def get(self, url, params):
        self.asked.append((url, tuple(params.items())))
        head = {}
        if "deribit" in url:
            end = params["end_timestamp"] // 1000 - self.iv_age
            body = dict(result=dict(data=[[t * 1000, 0, 0, 0, 40.0] for t in range(end // 3600 * 3600 - 30 * 3600, end + 1, 3600)]))
        elif url.endswith("trades"):
            c, now = url.split("/")[-2][:3], self.clock() - self.trade_lag
            if "after" in params:
                now = params["after"] - .5  # a trade's number is its time here
            b, step = self.b[c], .02 if self.busy else 1
            body = [dict(trade_id=t, time=iso_ms(t), price=str(b[int(t // 60 * 60)][4])) for t in (now - step * i for i in range(200)) if int(t // 60 * 60) in b]
        else:
            a, b = (int(pd.Timestamp(params[k]).timestamp()) for k in ("start", "end"))
            body, head = [v for t, v in self.b[url.split("/")[-2][:3]].items() if a <= t <= min(b, self.clock() - self.candle_lag)], {"age": str(self.copy_age)}
        return httpx.Response(200, json=body, headers=head, request=httpx.Request("GET", url))


iso_ms = lambda t: pd.Timestamp(t, unit="s").strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class Api:
    def __init__(self, bid=.40, ask=.42):
        self.bid, self.ask, self.calls = bid, ask, []

    def get(self, path, **kw):
        self.calls.append(path)
        if path.endswith("orderbooks"):
            side = lambda p: [[f"{p:.4f}", "10.00"], ["0.0100", "5.00"]] if p > 0 else []
            return dict(orderbooks=[dict(ticker=t, orderbook_fp=dict(yes_dollars=side(self.bid), no_dollars=side(1 - self.ask))) for t in kw["tickers"]])
        if "series_ticker" in kw:
            c = kw["series_ticker"][2:5]
            return dict(markets=[dict(open_time=iso(t), floor_strike=PX[c]) for t in range(kw["min_close_ts"] // 900 * 900, kw["max_close_ts"] - 900, 900)])
        out = []
        for t in kw["tickers"].split(","):
            c = t[2:5]
            if "15M" in t:
                out += [dict(ticker=t, event_ticker=t[:-3], open_time=iso(o), floor_strike=PX[c]) for o in range(MARK - 3600, MARK, 900) if D.window(c, o) == t]
            else:
                out.append(dict(ticker=t, event_ticker=t.split("-T")[0], floor_strike=float(t.split("-T")[1])))
        return dict(markets=out)


def feed(start=MARK - 100, http=None, api=None, slow=0):
    """`slow` seconds are lost on every wait."""
    now = [float(start)]
    clock = lambda: now[0]
    def sleep(s):
        now[0] += s + slow
    f = D.Feed(api or Api(), Http(clock, **(http or {})), clock, sleep)
    return f, now


def run(**kw):
    f, now = feed(**kw)
    f.signals()
    now[0] = MARK - 3
    return f.signals(), f, now


def test_decision_times_are_the_tests():
    kinds = lambda s: [(k, left) for k, _, left, _ in D.due(at(s))]
    assert kinds("2026-12-28 10:15") == [("hourly", 45)] and kinds("2026-12-28 10:40") == [("hourly", 20)]
    assert kinds("2026-12-28 13:00") == [("5 PM", 240)] and kinds("2026-12-28 16:00") == [("5 PM", 60)]
    assert not any(kinds(f"2026-12-28 {t}") for t in ("16:15", "16:40", "10:16", "12:00"))
    assert D.following(MARK + 1) == MARK and D.following(MARK + 10) == at("2026-12-28 10:40")


def test_names_match_kalshi():
    assert D.name("BTC", at("2026-12-29 13:00")) == "KXBTCD-26DEC2913"
    assert D.window("BTC", at("2026-11-22 18:30")) == "KXBTC15M-26NOV221845-45"


def test_rows_are_complete_and_one_event_per_coin():
    d, f, now = run()
    assert d["edge"] == .04 and "-3.0%" in d["note"] and "174 bets" in d["note"] and "-22.5% to +20.5%" in d["note"]
    assert {r["event"] for r in d["rows"]} == {"KXBTCD-26DEC2811", "KXETHD-26DEC2811"} and 4 <= len(d["rows"]) <= 8
    for r in d["rows"]:
        assert 0 < r["chance"] < 1 and r["forecast_ts"] == MARK and 0 <= r["quote_ts"] - MARK < 8 and r["closes"] == MARK + 2700 and r["plain_no"]
    b = sorted((r for r in d["rows"] if "BTC" in r["ticker"]), key=lambda r: float(r["ticker"].split("-T")[1]))
    assert all(x["chance"] >= y["chance"] for x, y in zip(b, b[1:]))  # a higher level is never likelier
    json.dumps(d, allow_nan=False)


def test_quiet_between_decisions():
    f, now = feed(MARK - 1000)
    assert f.signals()["rows"] == [] and not f.api.calls
    d, f, now = run()
    n = len(f.api.calls)
    now[0] = MARK + 30
    assert f.signals()["rows"] == d["rows"] and len(f.api.calls) == n
    now[0] = MARK + 2701
    f.prepare = lambda m: None
    assert f.signals()["rows"] == []


def test_a_missing_minute_means_no_row():
    assert run(http=dict(hole=(MARK - 60,)))[0]["rows"] == []
    assert run(http=dict(hole=(MARK - 300,)))[0]["rows"] == []
    assert run(http=dict(hole=(MARK - 600 * 60,)))[0]["rows"] == []


def test_an_old_volatility_index_means_no_row():
    assert run(http=dict(iv_age=5 * 3600))[0]["rows"] == []


def test_one_failed_volatility_request_is_tried_again():
    f, now = feed()
    f.signals()
    real, left = f.dvol, [2]
    def dvol(c, m):
        left[0] -= 1
        if left[0] >= 0:
            raise httpx.HTTPError("busy")
        return real(c, m)
    f.dvol, now[0] = dvol, MARK - 3
    assert {r["ticker"][2:5] for r in f.signals()["rows"]} == {"BTC", "ETH"}


def test_late_or_unprepared_means_no_row():
    assert run(slow=8)[0]["rows"] == []
    f, now = feed(MARK - 10)
    assert f.signals()["rows"] == [] and not f.api.calls


def test_an_unfinished_minute_is_never_used():
    """No trade after the minute yet means it may still change."""
    assert run(http=dict(trade_lag=30))[0]["rows"] == []
    d, f, now = run(http=dict(trade_lag=3))  # shown late, but in time
    assert d["rows"] and now[0] - MARK >= 3


def test_last_minutes_come_from_trades():
    f, now = feed(MARK + 2)
    b = f.last_bars("BTC", MARK)
    assert b == {t: f.http.b["BTC"][t][:5] + [0.0] for t in (MARK - 60, MARK - 120, MARK - 180)}
    assert run(http=dict(candle_lag=150))[0]["rows"]  # candles two minutes behind do not matter
    assert run(http=dict(candle_lag=300))[0]["rows"] == []
    f, now = feed(MARK + 2, http=dict(busy=True))
    assert f.last_bars("BTC", MARK) is None  # too many trades to reach the start of the first minute


def test_an_old_copy_of_the_candles_is_refused():
    f, now = feed(MARK + 2, http=dict(copy_age=60))
    with pytest.raises(httpx.HTTPError):
        f.candles("BTC", MARK - 900, MARK - 120)
    assert len(feed(MARK + 2, http=dict(copy_age=30))[0].candles("BTC", MARK - 900, MARK - 120)) == 14


def test_a_refused_copy_does_not_block_the_preparation():
    """Coinbase returns the same saved copy for the same address for five minutes, so asking again must use another address."""
    f, now = feed()
    real, saved = f.http.get, {}
    def get(url, params):
        r, key = real(url, params), (url, tuple(params.items()))
        if url.endswith("candles") and (key in saved or now[0] == MARK - 100):
            saved[key] = 1
            r.headers["age"] = "200"
        return r
    f.http.get = get
    with pytest.raises(httpx.HTTPError):
        f.signals()
    now[0] += 5
    f.signals()
    assert f.ready[0] == MARK and set(f.ready[1]) == {"BTC", "ETH"}
    now[0] = MARK - 3
    assert f.signals()["rows"]


def test_no_address_is_asked_twice_around_the_decision():
    d, f, now = run(http=dict(trade_lag=3))
    asked = [x for x in f.http.asked if "coinbase" in x[0]]
    assert len(asked) == len(set(asked))


@pytest.mark.parametrize("q", [dict(bid=0), dict(ask=1), dict(bid=.40, ask=.46)])
def test_unusable_quotes_are_left_out(q):
    assert run(api=Api(**q))[0]["rows"] == []


def test_later_data_changes_nothing():
    b, iv = bars("BTC", MARK), [(MARK - 900, 40.0)]
    s = {t: PX["BTC"] for t in range(MARK - 36000, MARK + 1, 900)}
    f = D.moves()["BTC"]
    one = D.model(MARK, b, iv, s, f)
    more = b | {MARK + 60 * i: [MARK + 60 * i, 9.0, 9.0, 9.0, 9.0, 1.0] for i in range(9)}
    two = D.model(MARK, more, iv + [(MARK + 60, 99.0)], s | {MARK + 900: 9.0}, f)
    pd.testing.assert_frame_equal(one.at([MARK], 45), two.at([MARK], 45))
    assert one.at([MARK], 45).notna().all().all()


def test_frozen_model_is_the_tests_model(monkeypatch):
    """Same forecast from the frozen file as from the code that was scored."""
    f, z = D.moves(), json.loads(D.FROZEN.read_text())
    m, x = f["ETH"][20], pd.DataFrame([dict(zip(L.HAR, np.linspace(-1, 1, len(L.HAR))))])
    want = np.exp((z["coins"]["ETH"]["20"]["har"][0] + x.values[0] @ np.array(z["coins"]["ETH"]["20"]["har"][1:])) / 2) / np.sqrt(60) * np.sqrt(20 * 60 - 40)
    assert np.isclose(m.width(x)[0], want) and len(m.u) > 8000 and (np.diff(m.u) >= 0).all()


def test_freeze_never_overwrites():
    before = D.FROZEN.read_bytes()
    with pytest.raises(SystemExit):
        D.freeze()
    assert D.FROZEN.read_bytes() == before
