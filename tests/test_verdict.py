import json, random, subprocess, time
import pytest
import kalshiquant.verdict as V

NFL, BTC, NEW = "KXNFLGAME-26DEC31BALCIN-BAL", "KXBTC15M-26DEC291315-15", "KXHIGHNY-26DEC30-B46.5"
SERIES = {"KXNFLGAME": "quadratic_with_maker_fees", "KXBTC15M": "quadratic", "KXHIGHNY": "quadratic"}
RISK = dict(halt=None, positions=[], risk_today=0, open_risk=0, equity=5000, peak=5000)


class World:
    """Every file and request the verdict code uses, kept in a temporary folder. It is also the fake Kalshi client."""
    def __init__(self):
        self.markets, self.asked, self.sent, self.now = {}, [], [], time.time()

    def get(self, path, **_):
        self.asked.append(path)
        k = path.split("/")[-1]
        if path.startswith("/series/"):
            return {"series": dict(fee_type=SERIES[k], fee_multiplier=1, category="Climate and Weather")} if k in SERIES else None
        return {"market": self.markets[k]} if k in self.markets else None

    def pages(self, path, key, series_ticker, **_):
        self.asked.append(path)
        return [m for t, m in self.markets.items() if t.startswith(series_ticker + "-")]

    def put(self, path, o):
        path.write_text(json.dumps(o))

    def market(self, t, bid, ask, title="Baltimore wins", status="active", closes=5 * 3600):
        self.markets[t] = dict(ticker=t, title=title, yes_sub_title="", status=status, yes_bid_dollars=str(bid), yes_ask_dollars=str(ask), yes_bid_size_fp="100000",
                               yes_ask_size_fp="100000", close_time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + closes)))

    def nfl(self, passed, fair=.5, bid=.49, ask=.5, thr=.02, age=0, kick=3600, title="Baltimore (BAL at CIN)", lo=None):
        lo = (.01 if passed else -.4) if lo is None else lo
        self.put(V.REPORTS / "results.json", dict(final=True, chosen=dict(KXNFLGAME=dict(kind="model alone", thr=thr, passed=passed, test_n=150, test_roi=.05, test_lo=lo, test_hi=.2))))
        self.put(V.OPPS, dict(ts=self.now - age, rows=[dict(ticker=NFL, title=title, bid=bid, ask=ask, fair=fair, kick_ts=self.now + kick)]))
        self.market(NFL, bid, ask)

    def btc(self, passed=False, p=.65, bid=.55, ask=.56, age=5, settle=None):
        self.put(V.REPORTS / "crypto.json", dict(final=True, chosen=dict(BTC=dict(thr=.04, passed=passed, test_trades=174, test_roi=.11, test_lo=.01 if passed else -.12, test_hi=.45))))
        ts = self.now - age
        x = dict(coin="BTC", ticker=BTC, k=5, ts=ts, close=self.now + 300, strike=48005.75, bid=bid, ask=ask, bid_n=500, ask_n=500, p={"price + formula + momentum": p})
        V.FORECASTS.write_text(json.dumps(x) + "\n" + (json.dumps(dict(settle=BTC, y=settle)) + "\n" if settle is not None else ""))
        self.put(V.VIEW, dict(ts=ts, now=dict(BTC=x)))
        self.market(BTC, bid, ask, title="BTC price up in next 15 mins?", closes=300)


def out():
    return json.loads(V.OUT.read_text())


@pytest.fixture
def w(tmp_path, monkeypatch):
    for k, v in dict(REPORTS=tmp_path, OPPS=tmp_path / "opps.json", PAPER=tmp_path / "paper.json", VIEW=tmp_path / "view.json", FORECASTS=tmp_path / "f.jsonl",
                     OUT=tmp_path / "verdicts.json", LOG=tmp_path / "v.jsonl", PID=tmp_path / "v.pid", _cache={}, _series={}).items():
        monkeypatch.setattr(V, k, v)
    x = World()
    x.put(V.PAPER, RISK)
    monkeypatch.setattr(V, "client", lambda: x)
    monkeypatch.setattr(V.subprocess, "run", lambda a, **k: x.sent.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    return x


def test_failed_type_is_never_good_even_with_a_huge_edge(w):
    w.nfl(False, fair=.95)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "bad" and r["fair"] == .495 and r["max_stake"] == 0
    assert V.check(NFL, "yes", .02)["verdict"] == "unproven"
    V.Board().tick()
    assert not w.sent and out()["counts"]["good"] == 0


def test_passed_type_with_edge_is_good(w):
    w.nfl(True, fair=.60)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "good" and 0 < r["max_stake"] <= 25 and r["group"] == "NFL"
    assert r["ev"] == pytest.approx(.6 - .5 - .0175) and r["ev_pct"] == pytest.approx(r["ev"] / .5175, abs=1e-5)
    assert set(r) == set("ticker title group side price fair fee ev ev_pct verdict reason evidence max_stake ts closes".split())
    assert V.check(NFL, "no")["verdict"] == "bad"


@pytest.mark.parametrize("change", [dict(lo=-.01), dict(thr=.2), dict(kick=5 * 3600), dict(kick=-60), dict(age=7200)])
def test_missing_condition_is_not_good(w, change):
    w.nfl(True, fair=.60, **change)
    assert V.check(NFL, "yes")["verdict"] in ("bad", "unproven", "unknown")


def test_not_good_when_price_moved_risk_blocks_or_reports_are_broken(w):
    w.nfl(True, fair=.60)
    w.market(NFL, .40, .41)
    assert V.check(NFL, "yes")["verdict"] == "unknown"
    w.market(NFL, .49, .50)
    w.put(V.PAPER, RISK | dict(risk_today=100))
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unproven" and r["max_stake"] == 0
    V.PAPER.unlink()
    assert V.check(NFL, "yes")["verdict"] == "unproven"
    (V.REPORTS / "results.json").write_text("{broken")
    assert V.check(NFL, "yes")["verdict"] == "bad"


def test_stale_quote_closed_market_and_one_sided_price_are_unknown(w):
    w.nfl(True, fair=.60)
    q = dict(bid=.49, ask=.5, bid_n=9e4, ask_n=9e4, closes=w.now + 999, open=True)
    go = lambda ts, live: V.judge(NFL, "t", "NFL", "yes", q | dict(ts=ts), live=live)["verdict"]
    assert [go(w.now - 1800, True), go(w.now, True), go(w.now, False)] == ["unknown", "good", "unknown"]
    w.market(NFL, .49, .5, status="finalized")
    assert V.check(NFL, "yes")["verdict"] == "unknown"
    w.market(NFL, 0, .01)
    assert V.check(NFL, "yes")["verdict"] == "unknown"


def test_fees_turn_a_small_edge_bad(w):
    w.nfl(True, fair=.515)
    r = V.check(NFL, "yes")
    assert r["fair"] > r["price"] and r["verdict"] == "bad" and r["ev"] < 0


def test_no_side(w):
    w.nfl(True, fair=.40)
    r = V.check(NFL, "no")
    assert r["verdict"] == "good" and r["price"] == pytest.approx(.51) and r["fair"] == pytest.approx(.60)
    w.nfl(False)
    r = V.check(NFL, "no")
    assert r["verdict"] == "bad" and r["fair"] == pytest.approx(.505)


def test_untested_market_uses_the_midpoint(w):
    w.market(NEW, .40, .44)
    r = V.check(NEW, "yes")
    assert r["verdict"] == "bad" and r["fair"] == pytest.approx(.42) and "never been tested" in r["evidence"] and r["group"] == "Climate and Weather"
    r = V.check(NEW, "yes", "0.38")
    assert r["verdict"] == "unproven" and "waits" in r["reason"]
    assert V.check(NEW, "yes", .43)["verdict"] == "bad"


def test_price_below_the_offer_shows_no_gain(w):
    w.market(NEW, .98, .99)
    r = V.check(NEW, "yes", .55)
    assert r["verdict"] == "unproven" and r["ev"] is None and r["ev_pct"] is None and r["fair"] == pytest.approx(.985)
    assert "99¢" in r["reason"] and "only fill if the market moved that far" in r["reason"]
    assert V.check(NEW, "no", .01)["ev"] is None and V.check(NEW, "yes", .99)["ev"] < 0
    w.nfl(True, fair=.60)  # even a passed type was only tested buying at the offer
    r = V.check(NFL, "yes", .30)
    assert r["verdict"] == "unproven" and r["ev"] is None and r["max_stake"] == 0


@pytest.mark.parametrize("t", ["/markets/../portfolio/x", "../portfolio/x", "KXA-1/../../portfolio", "..", "KXA-..", "KXA-1..2", "KXA-%2E%2E", "KXA-1?x=1", "KXA-1#a", "KXA-1\nX",
                               "KXA_B-1", "KXA", "", None, 7, "KXA-" + "1" * 300, "KXA-١"])
def test_ticker_cannot_reach_another_address(w, t):
    with pytest.raises(ValueError):
        V.check(t, "yes")
    assert not w.asked


def test_client_refuses_private_paths():
    for p in ("/markets/../portfolio/x", "/portfolio/x", "/markets/A?x=1"):
        with pytest.raises(ValueError, match="public"):
            V.Quick().get(p)


@pytest.mark.parametrize("side,price", [("buy", None), (None, None), ("yes", "abc"), ("yes", 45), ("yes", 0), ("yes", -1), ("yes", "nan"), ("yes", True)])
def test_bad_side_or_price(w, side, price):
    with pytest.raises(ValueError):
        V.check(NFL, side, price)
    assert not w.asked


def test_unknown_ticker(w):
    with pytest.raises(ValueError, match="no market"):
        V.check("KXNOPE-1", "yes")


def test_crypto_rule_is_unproven_then_recorded_once_and_settled(w):
    w.btc()
    b = V.Board()
    b.tick(); b.tick()
    r, e = out(), .65 - .56 - .07 * .56 * .44
    assert r["counts"]["unproven"] == 1 and r["rows"][0]["side"] == "yes" and r["rows"][0]["ev"] == pytest.approx(e)
    assert len(r["recent"]) == 1 and r["recent"][0]["outcome"] is None and not w.sent
    assert V.check(BTC, "yes")["verdict"] == "unproven" and V.check(BTC, "no")["verdict"] == "bad"
    w.btc(settle=1.0)
    V.Board().tick()  # a restart keeps the record
    x = out()["recent"]
    assert len(x) == 1 and x[0]["outcome"] == 1 and x[0]["net"] == pytest.approx(1 - .56 - .07 * .56 * .44)


def test_passed_crypto_is_good_and_alerts_once(w):
    w.btc(passed=True)
    b = V.Board()
    b.tick(); b.tick()
    assert out()["counts"]["good"] == 1 and len(w.sent) == 1 and out()["recent"][0]["verdict"] == "good"


def test_crypto_below_threshold_or_expired_signal_is_bad(w):
    w.btc(p=.60)  # 2.3 cents of edge, under the 4 the rule needs
    assert V.check(BTC, "yes")["verdict"] == "bad"
    w.btc(age=200)
    r = V.check(BTC, "yes")
    assert r["verdict"] == "bad" and "already made" in r["reason"]


def test_crypto_matches_the_frozen_scoreboard(monkeypatch):
    from kalshiquant.crypto_live import scoreboard
    g, rows = random.Random(3), []
    for i in range(400):
        b = g.randint(1, 95) / 100
        rows.append(dict(coin="BTC", ticker=f"T-{i // 4}", ts=i, bid=b, ask=b + .01, bid_n=g.choice([0, .5, 900]), ask_n=900, y=1,
                         p={k: min(.99, max(.01, b + g.uniform(-.15, .15))) for k in ("formula alone", "price + formula + momentum")}))
    monkeypatch.setattr(V, "lines", lambda p: rows)
    assert sum(f["bet"] for f in V.fires().values()) == scoreboard(rows)["BTC"]["bets"] > 20


def test_one_alert_per_trade_after_a_live_requote(w):
    w.nfl(True, fair=.60)
    b = V.Board()
    b.tick(); b.tick()
    assert f"/markets/{NFL}" in w.asked
    V.Board().tick()  # still once after a restart
    assert len(w.sent) == 1 and out()["counts"]["good"] == 1


def test_alerts_are_capped_each_hour(w):
    b = V.Board()
    rows = [dict(ticker=f"KXA-{i}", side="yes", verdict="good", price=.5, max_stake=10, title="t") for i in range(9)]
    b.alert(rows, 1e6)
    assert len(w.sent) == V.PER_HOUR
    b.alert(rows, 1e6 + 3601)
    assert len(w.sent) == 2 * V.PER_HOUR


def test_malicious_title_is_only_ever_an_argument(w):
    evil = '-e" & (do shell script "touch /tmp/pwned") & "'
    w.nfl(True, fair=.60, title=evil)
    V.Board().tick()
    a, = w.sent
    assert a[:8] == ["/usr/bin/osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run", "Kalshi: good trade"]
    assert len(a) == 9 and evil in a[8] and a[8].startswith("YES at")


def test_scans_never_overlap(w, monkeypatch):
    made, found = [], [0]

    class P:
        returncode = None
        def __init__(self, *a, **k): made.append(a)
        def poll(self): return self.returncode
        def terminate(self): self.returncode = -15
        def wait(self, *_): return 0
    monkeypatch.setattr(V.subprocess, "Popen", P)
    monkeypatch.setattr(V.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, found[0]))
    b = V.Board()
    b.scans()
    assert not made  # someone else's scan is running
    found[0] = 1
    b.scans(); b.scans()
    assert len(made) == 1
    b.scan_ts -= V.SCAN_MAX + 1
    b.scans()  # times out and is stopped; the next one waits its turn
    assert b.scan is None and len(made) == 1
