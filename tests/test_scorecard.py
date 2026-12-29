"""The scorecard must not flatter anyone. No network."""
import json
import numpy as np, pytest
from kalshiquant import scorecard as S

NOW = 1_800_000_000.0


class Api:
    def __init__(self, final=None):
        self.final, self.calls = final or {}, []

    def get(self, path, **k):
        self.calls.append(k["tickers"].split(","))
        return {"markets": [dict(ticker=t, status="finalized", settlement_value_dollars=self.final[t]) if t in self.final else dict(ticker=t, status="active")
                            for t in self.calls[-1]]}


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(S.time, "time", lambda: NOW)
    for d in ("live", "sim", "state"):
        (tmp_path / d).mkdir()

    def write(path, rows):
        with (tmp_path / path).open("a") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)

    def card(api=None):
        return S.Card(tmp_path, tmp_path / "state", api or Api())
    card.write, card.dir = write, tmp_path
    return card


def row(ticker="T-1", chance=.6, bid=.49, ask=.51, t=NOW - 5000, **k):
    return dict(ticker=ticker, chance=chance, bid=bid, ask=ask, quote_ts=t, forecast_ts=t, event=ticker, closes=NOW - 1000) | k


def bet(ticker="T-1", side="yes", t=NOW - 5000, mid=.5, qty=10, cost=5.2, **k):
    return dict(type="bet", id=f"x:{ticker}", ts=t, ticker=ticker, side=side, qty=qty, cost=cost, event=ticker, market_chance=mid, closes=NOW - 1000) | k


def test_the_midpoint_has_exactly_no_advantage_over_itself():
    r = np.random.default_rng(1)
    m = r.uniform(.05, .95, 500)
    d = S.accuracy([(i // 3, p, p, float(r.random() < p)) for i, p in enumerate(m)])
    assert d["advantage"] == d["advantage_lo"] == d["advantage_hi"] == 0 and d["our_error"] == d["kalshi_error"]


def test_better_and_worse_forecasts_are_told_apart():
    r = np.random.default_rng(2)
    true = r.uniform(.1, .9, 3000)
    noisy, y = np.clip(true + r.normal(0, .15, 3000), .01, .99), (r.random(3000) < true).astype(float)
    assert S.accuracy(list(zip(range(3000), true, noisy, y)))["advantage_lo"] > 0
    assert S.accuracy(list(zip(range(3000), noisy, true, y)))["advantage_hi"] < 0


def test_repeated_forecasts_of_one_event_do_not_count_as_more_evidence():
    r = np.random.default_rng(3)
    one = [(i, .5 + r.normal(0, .1), .5, float(r.random() < .5)) for i in range(100)]
    a, b = S.accuracy(one), S.accuracy(one * 20)
    assert b["forecasts"] == 2000 and b["events"] == 100
    assert (b["advantage_lo"], b["advantage_hi"]) == pytest.approx((a["advantage_lo"], a["advantage_hi"]))


def test_no_range_with_few_events():
    d = S.accuracy([(i % 29, .9, .5, 1.0) for i in range(5000)])
    assert d["events"] == 29 and d["advantage"] > 0 and d["advantage_lo"] is None and d["advantage_hi"] is None


def test_random_entries_gain_nothing_before_costs_and_lose_after():
    r, n = np.random.default_rng(4), 8000
    p0 = r.uniform(.2, .8, n)
    p1 = p0 + r.choice([-.05, .05], n)  # a fair price moves either way equally often
    y, side = r.random(n) < p1, r.choice(["yes", "no"], n)
    bets, quotes = [], {}
    for i in range(n):
        m, won = (p0[i], y[i]) if side[i] == "yes" else (1 - p0[i], not y[i])
        cost = m + .01 + .07 * m * (1 - m)
        bets.append(dict(ticker=str(i), side=side[i], ts=NOW, mid=m, event=i, qty=1, cost=cost, net=won - cost))
        quotes[str(i)] = [(NOW + 300, p1[i])]
    m = S.moves(bets, quotes)
    assert abs(m["move_after"]["5"]) < 4 * .05 / n ** .5 and m["move_counts"] == {"5": n, "15": 0, "60": 0} and m["move_after"]["60"] is None
    assert S.returns(bets)["roi_hi"] < 0


@pytest.mark.parametrize("cost", [.5, .3])
def test_bets_needed_holds_in_a_simulation(cost):
    n, r = S.bets_needed([cost] * 100, [1] * 100), np.random.default_rng(5)

    def found(edge, runs=4000):
        won = r.binomial(n, cost * (1 + edge), runs) / n
        return np.mean((won / cost - 1) / (np.sqrt(won * (1 - won) / n) / cost) > 1.6449)
    assert .035 < found(0) < .065
    assert .77 < found(.05) < .85


def test_bets_needed_grows_with_long_shots_and_uneven_stakes():
    assert S.bets_needed() == 2500
    assert S.bets_needed([.1] * 50, [1] * 50) > 5 * S.bets_needed()
    assert S.bets_needed([.5] * 50, [100] + [1] * 49) > 5 * S.bets_needed()
    assert S.bets_needed([.99] * 50, [1] * 50) >= 200


@pytest.mark.parametrize("n", [1, 14, 99, 1000, 2400])
def test_no_number_of_early_wins_reads_as_proof(n):
    d = S.accuracy([(i, .99, .5, 1.0) for i in range(n)]) | S.returns([dict(event=i, qty=1, cost=.5, net=.5) for i in range(n)])
    text = S.sentence(d)
    assert text == f"Too early to tell: {n:,} of about 2,500 independent bets." and d["roi_lo"] is None


def test_many_bets_on_one_event_count_once_in_the_text():
    d = S.accuracy([]) | S.returns([dict(event="same game", qty=1, cost=.5, net=.5)] * 5000)
    assert S.sentence(d).startswith("Too early to tell: 1 of about")


@pytest.mark.parametrize("wins,words", [(.60, "not a passed test"), (.505, "no profit has been shown"), (.40, "unlikely to be bad luck")])
def test_text_after_enough_bets(wins, words):
    n = 3000
    d = S.accuracy([]) | S.returns([dict(event=i, qty=1, cost=.5, net=.5 if i < wins * n else -.5) for i in range(n)])
    assert words in S.sentence(d)


def test_rows_left_out_are_counted(make):
    make.write("live/desk_x.jsonl", [row("A"), row("B", bid=None), row("C", ask=1.0), row("D", chance=None), row("E", quote_ts=NOW - 6000), row("V"),
                                     row("F", quote_ts=NOW - 500), row("W"), row("A")])  # the last is a duplicate
    c = make(Api({t: "1.0000" for t in "ABCDEF"}))
    c.final["V"] = None
    d = c.once()["desks"]["x"]
    assert d["left_out"] == dict(no_price=2, no_forecast=1, bad_timing=2, void=1) and d["waiting"] == 1 and d["forecasts"] == 1
    assert d["our_error"] == pytest.approx(.16) and d["kalshi_error"] == pytest.approx(.25) and d["advantage"] == pytest.approx(.36)


def test_final_results_are_cached_for_good_and_others_are_not_asked_again_at_once(make):
    make.write("live/desk_x.jsonl", [row("A"), row("B"), row("LATER", closes=NOW + 900), row("bad,ticker")])
    api = Api({"A": "0.0000"})
    c = make(api)
    c.once(), c.once()
    assert api.calls == [["A", "B"]]
    again = Api({"B": "1.0000"})
    d = make(again).once()  # a restart
    assert again.calls == [["B"]] and d["desks"]["x"]["forecasts"] == 2


def test_at_most_three_requests_a_pass_and_nothing_starves(make):
    make.write("live/desk_x.jsonl", [row(f"T{i}") for i in range(450)])
    api = Api()
    c = make(api)
    c.once(), c.once()
    assert [len(x) for x in api.calls] == [100, 100, 100, 100, 50] and len({t for x in api.calls for t in x}) == 450
    assert (S.Client().lim.rate, S.Client().lim.hi) == (.3, .3)


def test_a_failed_request_is_reported_and_the_rest_still_graded(make):
    make.write("live/desk_x.jsonl", [row("A"), row("B")])

    class Down:
        def get(self, *a, **k):
            raise S.httpx.ConnectError("down")
    c = make(Down())
    c.final["A"] = 1.0
    o = c.once()
    assert "down" in o["error"] and o["desks"]["x"]["forecasts"] == 1


def test_bets_settle_and_moves_use_later_quotes_on_both_sides(make):
    t = NOW - 5000
    make.write("live/desk_x.jsonl", [row("A", t=t + 310, bid=.54, ask=.56), row("A", t=t + 900 + 170, bid=.59, ask=.61), row("B", t=t + 280, bid=.44, ask=.46)])
    make.write("sim/x.jsonl", [dict(type="start", ts=1, amount=5000), bet("A"), bet("B", side="no"), bet("V"), dict(type="settle", id="x:A", yes_value=1.0),
                               dict(type="settle", id="x:V", yes_value=None)])
    d = make(Api({"B": "1.0000"})).once()["desks"]["x"]
    assert d["move_after"] == {"5": pytest.approx(.05), "15": pytest.approx(.10), "60": None} and d["move_counts"] == {"5": 2, "15": 1, "60": 0}
    assert d["bets"] == 2 and d["roi"] == pytest.approx((4.8 - 5.2) / 10.4) and d["open_bets"] == 0


def test_crypto_forecasts_use_the_frozen_rule_and_are_not_counted_twice(make):
    close = NOW - 1000
    k = dict(ts=close - 300, minute=close - 315, close=close, bid=.49, ask=.51, src="book")
    make.write("live/crypto_forecasts.jsonl", [dict(coin="BTC", ticker="B", p={S.RULE["BTC"][0]: .7}, **k), dict(coin="ETH", ticker="E", p={S.RULE["ETH"][0]: .7}, **k),
                                               dict(settle="B", y=1.0), dict(settle="E", y=1.0)])
    make.write("live/desk_crypto.jsonl", [row("B", chance=.1)])
    api = Api()
    d = make(api).once()["desks"]["crypto"]
    assert d["forecasts"] == 2 and d["events"] == 1 and d["our_error"] == pytest.approx(.09) and not api.calls


def test_cached_and_order_book_crypto_forecasts_are_graded_apart(make):
    close = NOW - 1000
    k = dict(coin="BTC", ts=close - 300, minute=close - 315, close=close, bid=.49, ask=.51)
    f = lambda t, p, **x: dict(ticker=t, p={S.RULE["BTC"][0]: p}, **k, **x)
    make.write("live/crypto_forecasts.jsonl", [f("OLD", .6), f("MIX", .6), f("MIX", .6, src="book"), f("NEW", .7, src="book")] + [dict(settle=t, y=1.0) for t in ("OLD", "MIX", "NEW")])
    make.write("live/desk_crypto.jsonl", [row("D1", chance=.6), row("D2", chance=.7) | dict(src="book")])
    d = make(Api({"D1": "1.0", "D2": "1.0"})).once()["desks"]
    assert (d["crypto"]["forecasts"], d["crypto_cached"]["forecasts"]) == (2, 3)
    assert d["crypto"]["our_error"] == pytest.approx(.09) and d["crypto_cached"]["our_error"] == pytest.approx(.16)


def test_half_written_and_broken_lines(make):
    make.write("live/desk_x.jsonl", [row("A")])
    p = make.dir / "live/desk_x.jsonl"
    line = json.dumps(row("B"))
    with p.open("a") as f:
        f.write("{broken\n" + line[:20])
    c = make(Api({"A": "1.0", "B": "1.0"}))
    o = c.once()
    assert o["unreadable_lines"] == 1 and o["desks"]["x"]["forecasts"] == 1
    with p.open("a") as f:
        f.write(line[20:] + "\n")
    assert c.once()["desks"]["x"]["forecasts"] == 2


def test_nothing_yet_and_the_contract(make):
    assert make().once()["desks"] == {}
    make.write("live/desk_x.jsonl", [row(closes=NOW + 99)])
    d = make().once()["desks"]["x"]
    want = "forecasts events our_error kalshi_error advantage advantage_lo advantage_hi bets roi roi_lo roi_hi move_after bets_needed text"
    assert set(want.split()) <= set(d)
    assert d["text"].startswith("Nothing has settled yet")
    json.loads((make.dir / "state/scorecard.json").read_text())
