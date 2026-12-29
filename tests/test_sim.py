"""The play-money accounts must keep honest books. No network."""
import json, time
import pytest
from kalshiquant import sim
from kalshiquant.fees import fee


def sig(ticker="T-1", p=.6, side="yes", saw=(.49, .50), event="E", group=None, left=600, age=2):
    now = time.time()
    return dict(ticker=ticker, title="t", p=p, side=side, saw=saw, made=now - age, asof=now - age - 5, event=event, group=group or ticker,
                last=now + left, closes=now + left, why="Because.", plain=lambda s: f"plain {s}")


def book(bid=.49, ask=.50, n=1e6, age=0):
    return dict(bid=bid, ask=ask, bid_n=n, ask_n=n, ts=time.time() - age)


def done(ticker="T-1", v="1.0000", **k):
    return {ticker: dict(status="finalized", settlement_value_dollars=v, settlement_ts="2026-12-29T18:15:01.823297Z") | k}


@pytest.fixture
def acc(tmp_path):
    def make(name="nfl"):
        a = sim.Account(name, tmp_path)
        a.begin(1000.0)
        return a
    return make


def same(a, b):
    now = time.time()
    return a.view(now) == b.view(now) and a.groups == b.groups and a.events == b.events and a.bets == b.bets


@pytest.mark.parametrize("side,p,value,won", [("yes", .6, "1.0000", 1), ("yes", .6, "0.0000", 0), ("no", .39, "0.0000", 1), ("no", .39, "1.0000", 0)])
def test_fee_and_profit_on_both_sides(acc, side, p, value, won):
    a = acc()
    b = a.buy(sig(p=p, side=side), book())
    price = .50 if side == "yes" else .51
    assert b["price"] == price and b["fee"] == fee(price, b["qty"]) and b["cost"] == pytest.approx(b["qty"] * price + b["fee"])
    assert b["cost"] <= .025 * 5000 and b["mark"] == (.49 if side == "yes" else .50)
    assert a.cash == pytest.approx(5000 - b["cost"]) and a.equity == pytest.approx(5000 - b["cost"] + b["qty"] * b["mark"])
    assert (b["saw_bid"], b["saw_ask"], b["forecast_age"], b["input_age"]) == (.49, .50, 2.0, 7.0)
    a.settle(done(v=value), time.time())
    v = a.view(time.time())
    assert v["closed"][0]["outcome"] == won and v["pnl"] == pytest.approx(round(b["qty"] * won - b["cost"], 2)) and (v["wins"], v["losses"]) == (won, 1 - won)
    assert v["realized"] == v["pnl"] and v["unrealized"] == 0 and v["cash"] == v["equity"] and v["pnl_pct"] == pytest.approx(v["pnl"] / 5000, abs=1e-5)


@pytest.mark.parametrize("q", [None, {}, dict(age=6), dict(age=-5), dict(bid=None), dict(ask=None)])
def test_no_bet_without_a_fresh_two_sided_quote(acc, q):
    a = acc()
    assert a.buy(sig(), q and book(**q)) == "no fresh quote" and not a.bets and a.cash == 5000


@pytest.mark.parametrize("s,q,why", [({}, (.56, .57), "edge is gone"), ({}, (.62, .63), "edge is gone"), (dict(saw=(.42, .43)), (.49, .50), "price moved"),
                                     (dict(side="no"), (.49, .50), "edge is gone"), (dict(p=float("nan")), (.49, .50), "edge is gone"), (dict(p=.9), (.49, .50), "edge is gone")])
def test_edge_is_checked_again(acc, s, q, why):
    a = acc()
    assert a.buy(sig(**s), book(*q)) == why and not a.bets


@pytest.mark.parametrize("bid,ask,ok", [(.48, .49, True), (.50, .51, True), (.47, .48, False), (.47, .50, False), (.49, .52, False), (.40, .41, False)])
def test_crypto_edge_made_by_a_moving_price_is_refused(acc, bid, ask, ok):
    """When the coin falls the YES price drops while the old forecast stays high, so the bet looks better as it gets worse."""
    got = acc("crypto").buy(sig(), book(bid, ask))
    assert isinstance(got, dict) if ok else got == "price moved"


def test_never_more_than_displayed(acc):
    a = acc()
    assert a.buy(sig(), book(n=100.9))["qty"] == 100
    assert a.buy(sig("T-2"), book(n=5)) == "stake too small"


def test_caps_for_one_outcome_and_overall(acc):
    a = acc()
    for i in range(10):
        a.buy(sig(f"T-{i}"), book())
    assert .06 * 5000 < sum(b["cost"] for b in a.open.values()) <= .075 * 5000
    for i in range(300):
        a.buy(sig(f"U-{i}", event=f"E{i}"), book())
    assert sum(b["cost"] for b in a.open.values()) <= .9 * 5000 and a.cash >= 0


def test_no_bet_after_kickoff_or_close(acc):
    now, a = time.time(), acc()
    assert a.buy(sig(left=-1), book()) == "too late"
    row = dict(ticker="KXNFLGAME-26DEC31BUFMIA-BUF", title="Buffalo (BUF at MIA)", bid=.49, ask=.50, model=.6, why="x", kick_ts=now + 3600)
    d = lambda **k: dict(ts=now, rows=[row | k])
    (s,) = sim.nfl_signals(d(), now)
    assert s["plain"]("yes") == "Buffalo beats Miami" and s["side"] == "yes"
    for bad in (dict(kick_ts=now + 299), dict(kick_ts=now - 1), dict(kick_ts=None), dict(model=None), dict(model=float("nan")), dict(model=.8), dict(model=.99)):
        assert not sim.nfl_signals(d(**bad), now), bad
    assert not sim.nfl_signals(d() | {"ts": now - 2701}, now)


class Api:
    """Stands in for Kalshi. `end` is the expected end of the game."""
    def __init__(self, end, status="active", q=None):
        self.end, self.status, self.q = end, status, q

    def markets(self, t):
        return {x: dict(status=self.status, expected_expiration_time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.end))) for x in t}

    def books(self, t):
        if self.q == "fail":
            raise RuntimeError("down")
        return {x: self.q or book() for x in t}


def game(now, bid=.49, ask=.50):
    return dict(ts=now, rows=[dict(ticker=f"KXNFLSPREAD-26DEC31BUFMIA-BUF{k}", title=f"Buffalo wins by over {k}.5 points (BUF at MIA)", bid=bid, ask=ask,
                                   model=.6, why="x", kick_ts=now + 7200) for k in (3, 4, 5)])


def test_an_earlier_kalshi_kickoff_wins_and_one_bet_per_group(acc):
    now, a = time.time(), acc()
    assert not sim.nfl_bets(a, Api(now + 3 * 3600 + 100), game(now)) and not sim.nfl_bets(a, Api(now + 5 * 3600, "closed"), game(now))
    assert len(sim.nfl_bets(a, Api(now + 5 * 3600), game(now))) == 1 and not sim.nfl_bets(a, Api(now + 5 * 3600), game(now))


def test_nfl_needs_the_edge_at_the_scan_price_and_the_live_price(acc):
    now, a = time.time(), acc()
    assert not sim.nfl_bets(a, Api(now + 5 * 3600), game(now, .53, .54))                        # only the live price has it
    assert not sim.nfl_bets(a, Api(now + 5 * 3600, q=book(.53, .54)), game(now)) and not a.bets  # only the scan price has it


def test_crypto_signal_timing():
    minute = 1798568700.0  # 10 minutes into the window that closes at 1798569000
    row = lambda k, late=4: dict(ticker="KXETH15M-X-30", strike=1530.71, close=minute - k * 60 + 900, price=1528.5, ts=minute + late, bid=.49, ask=.50, bid_n=1e4, ask_n=1e4, p={"formula alone": .6})
    f = lambda x, now: sim.crypto_signals(dict(now=dict(ETH=x)), now)
    (s,) = f(row(8), minute + 6)
    assert s["side"] == "yes" and s["last"] == minute + 9 and s["saw"] == (.49, .50) and s["asof"] == minute
    assert s["plain"]("no").startswith("ETH ends below $1,530.71 at ")
    assert not f(row(8), minute + 9.5)                                    # forecast over 5 seconds old
    assert f(row(8, 17), minute + 19) and not f(row(8, 18), minute + 21)  # new forecast, but its price inputs are too old
    assert not f(row(7), minute + 6) and not f(row(8, 1), minute + 4) and not f(row(8), minute + 2)
    assert not f(row(8) | {"ticker": "KXBTC15M-X-30"}, minute + 6)


def test_restart_rebuilds_the_same_state(acc, tmp_path):
    a = acc()
    for i in range(6):
        a.buy(sig(f"T-{i}", event=f"E{i % 3}"), book())
    a.point(2000.0, {"nfl:T-0": .7, "nfl:T-1": .1})
    a.settle(done("T-0") | done("T-1", "0.5000"), 2100.0)
    a.point(2200.0, {"nfl:T-2": .33})
    with open(a.path, "a") as f:
        f.write('{"type": "bet", "id": "nfl:T-9", "co')  # power cut in the middle of a line
    b = sim.Account("nfl", tmp_path)
    assert same(a, b) and b.bad == 1 and b.buy(sig("T-3"), book()) == "already bet"
    b.begin(3000.0)
    b.buy(sig("T-9", event="E9"), book())
    assert same(b, sim.Account("nfl", tmp_path)) and "nfl:T-9" in b.bets
    assert b.path.read_text().count('"type": "start"') == 1


def test_nothing_counts_twice(acc, tmp_path):
    a = acc()
    a.buy(sig(), book())
    a.settle(done(), 2000.0)
    cash = a.cash
    a.settle(done(v="0.0000"), 2001.0)
    lines = a.path.read_text()
    a.path.write_text(lines + "".join(x + "\n" for x in lines.splitlines() if '"bet"' in x or '"settle"' in x))
    b = sim.Account("nfl", tmp_path)
    assert a.cash == b.cash == cash and len(b.closed) == 1 and len(b.bets) == 1


@pytest.mark.parametrize("side,p,v,paid", [("yes", .6, "0.5000", .5), ("no", .39, "0.5000", .5), ("no", .39, "0.3000", .7)])
def test_tie_and_partial_value(acc, side, p, v, paid):
    a = acc()
    b = a.buy(sig(p=p, side=side), book())
    a.settle(done(v=v), 2000.0)
    assert a.closed[0]["result"] == "partial" and a.closed[0]["net"] == pytest.approx(b["qty"] * paid - b["cost"])


def test_void_and_unfinished(acc):
    a = acc()
    a.buy(sig(), book())
    for m in (done(status="determined"), done(v=""), done(v=None, result=""), {}):
        a.settle(m, 2000.0)
    assert len(a.open) == 1
    a.settle(done(v=None, result="void"), 2000.0)
    assert a.cash == pytest.approx(5000) and a.closed[0]["net"] == 0 and a.closed[0]["result"] == "void"


def test_bust_starts_a_new_round_and_keeps_the_loss(acc, tmp_path):
    a = acc()
    a.record(dict(type="bet", id="nfl:Z", ts=1.0, ticker="Z", side="yes", qty=9900, price=.5, fee=10.0, cost=4960.0, mark=.5, event="Z", group="Z", closes=2.0))
    a.settle(done("Z", "0.0000"), 2000.0)
    a.point(2000.0, {})
    v = a.view(3000.0)
    assert v["busts"] == 1 and v["equity"] == 5000 and v["pnl"] == -4960 and v["worst_drop"] == pytest.approx(.992)
    assert [x["equity"] for x in v["curve"]] == [5000, 40, 5000] and v["curve"][-1]["pnl"] == -4960
    assert same(a, sim.Account("nfl", tmp_path)) and a.buy(sig(), book())["round"] == 2


@pytest.mark.parametrize("name", ["nfl", "crypto"])
def test_a_loss_never_raises_the_stake(acc, name):
    a, last = acc(name), 1e9
    for i in range(25):
        b = a.buy(sig(f"T-{i}", event=f"E{i}"), book())
        assert b["cost"] <= last
        last = b["cost"]
        a.settle(done(f"T-{i}", "0.0000"), 2000.0 + i)
    assert last < .7 * 5000 * a.R["bet"]


def test_failed_quotes_add_no_point_and_no_bet(acc):
    a = acc()
    a.buy(sig(), book())
    n = len(a.curve)
    with pytest.raises(RuntimeError):
        sim.revalue(a, Api(0, q="fail"), time.time())
    assert len(a.curve) == n
    sim.revalue(a, Api(0, q=dict(bid=None, ask=None)), time.time())
    assert a.open["nfl:T-1"]["mark"] == .49  # closed book: last value stands
    sim.revalue(a, Api(0, q=dict(bid=None, ask=.02)), time.time())
    assert a.open["nfl:T-1"]["mark"] == 0 and a.curve[-1]["equity"] == round(a.cash, 2)


def test_curve_stays_small_and_keeps_busts():
    now = 90 * 86400.0
    c = [dict(ts=t, equity=1.0) for t in range(0, int(now), 60)]
    c[5000]["bust"] = True
    out = sim.thin(c, now)
    assert len(out) < 2200 and out[0] is c[0] and out[-1] is c[-1] and c[5000] in out and out == sorted(out, key=lambda x: x["ts"])


def test_rule_change_is_logged_once(acc, monkeypatch):
    a = acc()
    n = lambda: a.path.read_text().count('"type": "rules"')
    a.begin(1100.0)
    assert n() == 1
    monkeypatch.setitem(sim.RULES, "nfl", sim.RULES["nfl"] | {"edge": .06})
    acc().begin(1300.0)
    acc().begin(1400.0)
    assert n() == 2


def test_quotes_client(monkeypatch):
    q = sim.Quotes()
    assert q.lim.rate == q.lim.hi == .4
    with pytest.raises(ValueError):
        q.get("/exchange/../markets")
    monkeypatch.setattr(q, "get", lambda *a, **k: dict(orderbooks=[dict(ticker="A", orderbook_fp=dict(yes_dollars=[["0.0100", "9"], ["0.4900", "7.5"]], no_dollars=[["0.4900", "3"], ["0.0200", "8"]])),
                                                                   dict(ticker="B", orderbook_fp=dict(yes_dollars=[], no_dollars=[]))]))
    b = q.books(["A", "B"])
    assert (b["A"]["bid"], b["A"]["bid_n"], b["A"]["ask"], b["A"]["ask_n"]) == (.49, 7.5, .51, 3) and b["B"]["bid"] is b["B"]["ask"] is None
