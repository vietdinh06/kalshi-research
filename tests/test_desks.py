"""The desk runner: one broken desk must not stop the others, and new desks must not touch old accounts. No network."""
import json, threading, time
import pytest
from kalshiquant import desks, sim


def book(bid=.49, ask=.50, n=1e6):
    return dict(bid=bid, ask=ask, bid_n=n, ask_n=n, ts=time.time())


def row(ticker="S-1", **k):
    now = time.time()
    return dict(ticker=ticker, title="t", plain="A beats B", plain_no="B beats A", chance=.6, bid=.49, ask=.50, quote_ts=now - 2, forecast_ts=now - 1, event="G", group=ticker,
                starts=now + 3000, closes=now + 9000, why="Because.") | k


def answer(*rows, **k):
    return lambda: dict(ts=time.time(), name="x", rule="A rule.", note="A note.", every=300, rows=list(rows)) | k


class Api:
    def __init__(self, q=None):
        self.q, self.fail, self.final, self.asked = q, False, {}, 0

    def markets(self, t):
        return {x: self.final.get(x, dict(status="active")) for x in t}

    def books(self, t):
        self.asked += 1
        if self.fail:
            raise RuntimeError("down")
        return {x: self.q or book() for x in t}


@pytest.fixture
def floor(tmp_path, monkeypatch):
    monkeypatch.setattr(desks.V, "load", lambda p: {})
    monkeypatch.setattr(desks, "FREE", 0)

    def make(**signals):
        f = desks.Floor(tmp_path / "sim", tmp_path / "live", tmp_path, signals)
        f.api = Api()
        return f
    (tmp_path / "live").mkdir()
    return make


def go(f):
    for d in f.desks.values():
        d.once()
    f.step(everything=True)
    return f


def lines(p):
    return [json.loads(x) for x in p.read_text().splitlines()]


def test_a_broken_desk_does_not_stop_the_others(floor, tmp_path):
    def broken():
        raise SystemExit("bad")
    f = go(floor(weather=broken, economics=answer(dict(ticker=1), "junk", row(chance=float("nan")), rows=None), sports=answer(row())))
    out = json.loads((tmp_path / "sim.json").read_text())["accounts"]
    assert set(out) == {"nfl", "crypto", "sports"} and out["sports"]["bets"] == 1
    assert "bad" in json.loads((tmp_path / "desk_weather.json").read_text())["error"]


def test_a_new_desk_leaves_the_first_two_accounts_alone(floor, tmp_path):
    f = floor()
    for n in ("nfl", "crypto"):
        now = time.time()
        s = dict(ticker="T", title="t", p=.6, side="yes", saw=(.49, .50), made=now, asof=now, event="E", group="T", last=now + 60, closes=now + 600, why="", plain=str)
        assert isinstance(f.acc[n].buy(s, book()), dict)
    old = {n: (tmp_path / "sim" / f"{n}.jsonl").read_bytes() for n in ("nfl", "crypto")}
    view = {n: f.acc[n].view(5.0) for n in old}
    g = floor(sports=answer(row()))  # a restart with one more desk
    assert {n: (tmp_path / "sim" / f"{n}.jsonl").read_bytes() for n in old} == old and {n: g.acc[n].view(5.0) for n in old} == view
    before = time.time()
    go(g)
    assert g.acc["sports"].put_in == 5000 and g.acc["sports"].started >= before > g.acc["nfl"].started
    for n in old:
        now = (tmp_path / "sim" / f"{n}.jsonl").read_bytes()
        assert now.startswith(old[n]) and {json.loads(x)["type"] for x in now[len(old[n]):].splitlines()} <= {"point"}
        assert len(g.acc[n].bets) == 1 and g.acc[n].put_in == 5000


def test_restart_repeats_nothing(floor, tmp_path):
    r = row()
    go(floor(sports=answer(r)))
    a, b = lines(tmp_path / "sim" / "sports.jsonl"), lines(tmp_path / "live" / "desk_sports.jsonl")
    g = go(floor(sports=answer(r)))
    assert [x for x in lines(tmp_path / "sim" / "sports.jsonl")[len(a):] if x["type"] != "point"] == [] and lines(tmp_path / "live" / "desk_sports.jsonl") == b and len(b) == 1
    assert [x["type"] for x in a].count("rules") == 1 and g.acc["sports"].view(1.0)["note"] == "A note."


def test_an_account_outlives_its_desk(floor):
    go(floor(sports=answer(row())))
    f = floor()
    f.api.final["S-1"] = dict(status="finalized", settlement_value_dollars="1.0000")
    f.step(everything=True)
    assert f.acc["sports"].closed[0]["result"] == "won" and f.acc["sports"].view(1.0)["rule"] == "A rule."


@pytest.mark.parametrize("change", [dict(starts=time.time() - 1), dict(closes=time.time() + 30, starts=None), dict(quote_ts=time.time() - 9999), dict(forecast_ts=time.time() - 9999), dict(chance=.505), dict(chance=.9)])
def test_rows_that_must_not_become_bets(floor, change):
    f = go(floor(sports=answer(row(**change))))
    assert not f.acc["sports"].bets and f.api.asked == 0


def test_moved_price_and_one_bet_per_group(floor):
    f = floor(sports=answer(row()))
    f.api.q = book(.47, .48)
    assert not go(f).acc["sports"].bets
    f = go(floor(sports=answer(row("S-1", group="g"), row("S-2", group="g", chance=.65), row("S-3", group="h", chance=.3))))
    b = {x["ticker"]: x for x in f.acc["sports"].bets.values()}
    assert set(b) == {"S-2", "S-3"} and b["S-2"]["plain"] == "A beats B" and (b["S-3"]["side"], b["S-3"]["plain"]) == ("no", "B beats A")


def test_sports_stakes_are_flat(floor):
    f = go(floor(sports=answer(row("S-1", chance=.54), row("S-2", chance=.70))))
    small, large = sorted(f.acc["sports"].bets.values(), key=lambda b: b["chance"])
    assert abs(small["qty"] - large["qty"]) <= 5 and .019 * 5000 < small["cost"] <= .02 * 5000


def test_a_failed_quote_is_tried_again(floor):
    f = floor(sports=answer(row()))
    f.api.fail = True
    go(f)
    assert not f.acc["sports"].bets and f.errors
    f.api.fail = False
    f.step(everything=True)
    assert len(f.acc["sports"].bets) == 1


def test_log_skips_repeats_and_stops_at_the_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(desks, "FREE", 0)
    (tmp_path / "live").mkdir()
    now, d = time.time(), desks.Desk("x", None, tmp_path / "live" / "desk_x.jsonl", tmp_path / "x.json")
    n = lambda: len(lines(d.log)) if d.log.exists() else 0
    d.write([row(starts=now - 1), row(starts=None, closes=now - 1)], now)
    assert n() == 0  # the outcome could already be known
    d.write([row(forecast_ts=now)], now)
    d.write([row(forecast_ts=now, chance=.9)], now)          # same forecast time
    d.write([row(forecast_ts=now + 1, chance=.604)], now)    # hardly moved
    assert n() == 1
    d.write([row(forecast_ts=now + 2, chance=.605)], now)
    d.held = {"S-1"}
    d.write([row(forecast_ts=now + 3, chance=.605)], now)    # an open bet is always followed
    d.held = set()
    d.write([row(forecast_ts=now + 4 + 6 * 3600, chance=.605)], now)
    assert n() == 4
    monkeypatch.setattr(desks, "LOG_CAP", 10)
    d.write([row("S-9")], now)
    assert n() == 4 and d.full


def test_nfl_rows_carry_the_real_quote_time(monkeypatch):
    now = time.time()
    x = dict(ticker="KXNFLGAME-27JAN03BUFMIA-BUF", title="Buffalo (BUF at MIA)", bid=.7, ask=.72, model=.6, why="x", kick_ts=now + 9000)
    q = {"bid": .74, "ask": .75, "ts": now - 30, "closes": now + 20000, "open": True}
    for change, n in (({}, 1), ({"ts": now - 400}, 0), ({"open": False}, 0)):
        monkeypatch.setattr(desks.V, "load", lambda p: dict(ts=now, rows=[x]) if p == desks.V.OPPS else dict(quotes={x["ticker"]: q | change}))
        r = desks.nfl()["rows"]
        assert len(r) == n
        if n:
            assert (r[0]["bid"], r[0]["quote_ts"], r[0]["forecast_ts"], r[0]["plain"]) == (.74, now - 30, now, "Buffalo beats Miami") and desks.usable(r[0], now)


def test_scorecard_failure_is_contained(monkeypatch):
    from kalshiquant import scorecard
    calls = []

    def bad():
        calls.append(1)
        if len(calls) == 2:
            desks.stop.set()
        raise SystemExit("broken")
    monkeypatch.setattr(desks, "stop", threading.Event())
    monkeypatch.setattr(desks, "SCORE_S", .01)
    monkeypatch.setattr(scorecard, "once", bad)
    desks.score()
    assert len(calls) == 2
