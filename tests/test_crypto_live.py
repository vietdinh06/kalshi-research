"""Offline checks for the live crypto forecaster: order-book quotes, sources kept apart, and version 2 unable to touch version 1."""
import json, threading, time
from types import SimpleNamespace
import pandas as pd, pytest
import kalshiquant.crypto_live as C
import kalshiquant.crypto_v2 as V2

OPEN = 1_800_000_000
NOW = OPEN + 5 * 60 + 6  # six seconds into decision minute 5
TICK = {c: f"KX{c}15M-X" for c in C.COINS}
FAKE2 = {"formula v2": .61, "price + formula v2": .62}


def book(bid, ask):
    f = lambda p: [["0.0100", "3"], [f"{p:.4f}", "40"]] if p else []
    return dict(yes_dollars=f(bid), no_dollars=f(ask and 1 - ask))


class Api:
    """The cached /markets quote is wrong on purpose."""
    def __init__(self, *_):
        self.books, self.asked = {t: book(.40, .42) for t in TICK.values()}, []

    def get(self, path, **k):
        self.asked.append(path)
        if path == "/markets/orderbooks":
            if isinstance(self.books, Exception):
                raise self.books
            return self.books and dict(orderbooks=[dict(ticker=t, orderbook_fp=self.books[t]) for t in k["tickers"] if t in self.books])
        return dict(market=dict(status="active", yes_bid_dollars="0.9000", yes_ask_dollars="0.9100", yes_bid_size_fp="1", yes_ask_size_fp="1"))


class Feed:
    def __init__(self, coin, *_):
        self.coin, self.bars, self.strikes = coin, {OPEN: [1, 2]}, {OPEN: 100.0}
        self.cur = dict(ticker=TICK[coin], open=OPEN, close=OPEN + 900, strike=100.0)

    def market(self):
        return self.cur

    def candles(self, minute):
        pass

    def row(self, z, minute):
        return pd.DataFrame([dict(close=101.0, sig=.001)])


@pytest.fixture
def live(tmp_path, monkeypatch):
    """go() runs the real loop for one pass and returns (log rows, published views)."""
    monkeypatch.setattr(C, "time", SimpleNamespace(time=lambda: NOW, strftime=time.strftime))
    monkeypatch.setattr(C, "predict", lambda x, mid, k, z: {kind: round(mid + .1, 6) for kind, _ in C.RULE.values()})
    monkeypatch.setattr(C, "Feed", Feed)
    monkeypatch.setattr(C.signal, "signal", lambda *_: None)
    monkeypatch.setattr(V2, "live", lambda f, m, mid=None, frozen=None: dict(FAKE2))
    api = Api()
    monkeypatch.setattr(C, "Kalshi", lambda *_: api)

    def go(name="a", old=()):
        d = tmp_path / name
        d.mkdir()
        for k, v in dict(LOG=d / "f.jsonl", VIEW=d / "v.json", PID=d / "p.pid").items():
            monkeypatch.setattr(C, k, v)
        if old:
            C.LOG.write_text("".join(json.dumps(x) + "\n" for x in old))
        views, stop, replace = [], threading.Event(), C.VIEW.with_suffix(".tmp").__class__.replace
        monkeypatch.setattr(C.VIEW.__class__, "replace", lambda s, t: (views.append(json.loads(s.read_text())), replace(s, t))[1])
        stop.wait = lambda *_: stop.set()
        monkeypatch.setattr(C, "stop", stop)
        C.run()
        monkeypatch.setattr(C.VIEW.__class__, "replace", replace)
        return [json.loads(x) for x in C.LOG.read_text().splitlines()] if C.LOG.exists() else [], views
    go.api = api
    return go


def test_midpoint_comes_from_the_order_book(live):
    rows, views = live()
    assert [x["coin"] for x in rows] == list(C.COINS)
    for x in rows:
        assert (x["bid"], x["ask"], x["bid_n"], x["ask_n"], x["src"], x["k"]) == (.40, .42, 40, 40, "book", 5)
        assert x["p"][C.RULE[x["coin"]][0]] == pytest.approx(.51)  # .41 from the book, not .905 from the cache
        assert x["v2"] == FAKE2
    assert "/markets/orderbooks" in live.api.asked and not any(a.startswith("/markets/KX") for a in live.api.asked)
    assert all(x["src"] == "book" for x in views[-1]["now"].values())


@pytest.mark.parametrize("books", [RuntimeError("429"), None, {}, {t: book(None, .42) for t in TICK.values()}, {t: book(.40, None) for t in TICK.values()},
                                   {t: book(.43, .42) for t in TICK.values()}])
def test_no_forecast_without_a_two_sided_book(live, books):
    live.api.books = books
    rows, views = live()
    assert rows == [] and views[-1]["now"] == {} and views[-1]["errors"] == (2 if isinstance(books, Exception) or not books else 0)


def test_version_2_cannot_change_version_1(live, monkeypatch):
    strip = lambda rows: [{k: v for k, v in x.items() if k != "v2"} for x in rows]
    want, seen = live()

    def fail(*_, **__):
        raise ValueError("no")

    def meddle(f, *_, **__):
        f.bars.clear(); f.strikes.clear(); f.cur["strike"] = 0
        return dict(FAKE2)
    for i, (fn, v2) in enumerate([(fail, None), (lambda *_, **__: None, None), (lambda *_, **__: {"formula v2": float("nan")}, None), (meddle, FAKE2),
                                  (lambda *_, **__: (_ for _ in ()).throw(SystemExit(1)), None)]):
        monkeypatch.setattr(V2, "live", fn)
        rows, views = live(str(i))
        assert strip(rows) == strip(want) and views == seen and [x["v2"] for x in rows] == [v2, v2]


def test_a_stuck_version_2_costs_only_its_own_field(live, monkeypatch):
    free, real = threading.Event(), C.version2
    monkeypatch.setattr(V2, "live", lambda *_, **__: free.wait(20) and None)
    monkeypatch.setattr(C, "version2", lambda f, r: real(f, r, .05))
    t = time.monotonic()
    rows, _ = live()
    free.set()
    assert len(rows) == 2 and all(x["v2"] is None for x in rows) and time.monotonic() - t < 5


def test_the_view_is_out_before_version_2_starts_and_never_shows_it(live, monkeypatch):
    order = []
    monkeypatch.setattr(V2, "live", lambda *_, **__: order.append(set(json.loads(C.VIEW.read_text())["now"])) or dict(FAKE2))
    _, views = live()
    assert order == [set(C.COINS)] * 2 and all("v2" not in x and "formula v2" not in x["p"] for v in views for x in v["now"].values())


def test_version_2_gets_the_same_minute_and_midpoint(live, monkeypatch):
    got = []
    monkeypatch.setattr(V2, "live", lambda f, m, mid=None: got.append((f.coin, m, mid, f.cur["open"], f.cur["strike"])))
    live()
    assert got == [(c, OPEN + 300, pytest.approx(.41), OPEN, 100.0) for c in C.COINS]


def test_old_rows_stay_as_they_were_and_are_scored_apart(live):
    p = {k: .9 for k, _ in C.RULE.values()}
    old = [dict(coin="BTC", ticker=t, k=2, ts=OPEN - 5000 + i, minute=OPEN - 5000, close=OPEN - 4100 + i, strike=1.0, price=1.0, bid=.5, ask=.51, bid_n=9, ask_n=9, p=p)
           for i, t in enumerate(["OLD", "MIX", "MIX2", "NEW"])]
    old[3]["src"] = "book"
    old.append(old[1] | dict(k=5, src="book"))
    old += [dict(settle=x["ticker"], y=1.0) for x in old[:4]]
    rows, views = live(old=old)
    assert rows[:len(old)] == old and len(rows) == len(old) + 2
    book, cached = C.by_source([x for x in rows if "settle" not in x])
    assert [x["ticker"] for x in book] == ["NEW", *TICK.values()] and [x["ticker"] for x in cached] == ["OLD", "MIX", "MIX2"]
    v = views[-1]
    assert v["score"]["BTC"]["bets"] == 1 and v["score_cached"]["BTC"]["bets"] == 3 and v["since"] == old[3]["ts"] and v["since_cached"] == old[0]["ts"]


def test_quote_reads_the_best_price_on_each_side():
    assert C.quote(Api(), TICK["BTC"]) == dict(bid=.40, ask=.42, bid_n=40, ask_n=40)
