import hashlib, json, random, subprocess, time
import pytest
import kalshiquant.verdict as V
from kalshiquant.fees import fee

NFL, BTC, NEW = "KXNFLGAME-26DEC31BALCIN-BAL", "KXBTC15M-26DEC291315-15", "KXHIGHNY-26DEC30-B46.5"
SERIES = {"KXNFLGAME": "quadratic_with_maker_fees", "KXBTC15M": "quadratic", "KXETH15M": "quadratic", "KXHIGHNY": "quadratic", "KXNFLSPREAD": "quadratic", "KXNFLTOTAL": "quadratic", "KXNFLRECYDS": "quadratic"}
FEES = dict(mult=1.0, maker=True)
RISK = dict(halt=None, positions=[], risk_today=0, open_risk=0, equity=5000, peak=5000)


PASS = dict(thr=.02, passed=True, test_n=150, test_roi=.05, test_lo=.01, test_hi=.2)


class World:
    """Every file and request the verdict code uses, kept in a temporary folder. It is also the fake Kalshi client."""
    def __init__(self):
        self.markets, self.books, self.asked, self.sent, self.now, self.series = {}, {}, [], [], time.time(), {}

    def get(self, path, tickers=(), **_):
        self.asked.append(path)
        if path == "/markets/orderbooks":
            assert 1 <= len(tickers) <= 100  # Kalshi refuses more
            return {"orderbooks": [{"ticker": t, "orderbook_fp": self.books[t]} for t in tickers if t in self.books]}
        if path == "/markets":
            return {"markets": [self.markets[t] for t in tickers.split(",") if t in self.markets]}
        k = path.split("/")[-1]
        if path.startswith("/series/"):
            got = self.series.get(k, dict(fee_type=SERIES.get(k), fee_multiplier=1, category="Climate and Weather"))
            return {"series": got} if got and k in SERIES else None
        return {"market": self.markets[k]} if k in self.markets else None

    def pages(self, path, key, series_ticker, **_):
        self.asked.append(path)
        return [m for t, m in self.markets.items() if t.startswith(series_ticker + "-")]

    def put(self, path, o):
        path.write_text(json.dumps(o))

    def approve(self, file, *types):
        old = json.loads((V.REPORTS / "approved.json").read_text())["approved"] if (V.REPORTS / "approved.json").exists() else []
        sha = hashlib.sha256((V.REPORTS / file).read_bytes()).hexdigest()
        self.put(V.REPORTS / "approved.json", dict(approved=old + [dict(report=f"reports/{file}", sha256=sha, type=t, by="auditor", ts=self.now) for t in types]))

    def many(self, tickers, fair=.7, bid=.49, ask=.5):
        """Passed, approved contracts at one price."""
        kinds = sorted({t.split("-")[0] for t in tickers})
        self.put(V.REPORTS / "results.json", dict(final=True, chosen={k: PASS for k in kinds}))
        self.approve("results.json", *kinds)
        fair = fair if isinstance(fair, list) else [fair] * len(tickers)
        self.put(V.OPPS, dict(ts=self.now, rows=[dict(ticker=t, title="T " + t, bid=bid, ask=ask, fair=f, kick_ts=self.now + 3600) for t, f in zip(tickers, fair)]))
        for t in tickers:
            self.market(t, bid, ask)

    def market(self, t, bid, ask, title="Baltimore wins", status="active", closes=5 * 3600):
        """The cached prices are wrong on purpose: any code that reads them fails the test."""
        self.books[t] = dict(yes_dollars=[["0.0010", "5"], [str(bid), "100000"]] if bid else [], no_dollars=[["0.0010", "5"], [str(round(1 - ask, 6)), "100000"]] if ask else [])
        self.markets[t] = dict(ticker=t, title=title, yes_sub_title="", status=status, yes_bid_dollars="0.0200", yes_ask_dollars="0.0300", yes_bid_size_fp="7",
                               yes_ask_size_fp="7", close_time=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + closes)))

    def nfl(self, passed, fair=.5, bid=.49, ask=.5, thr=.02, age=0, kick=3600, title="Baltimore (BAL at CIN)", lo=None):
        lo = (.01 if passed else -.4) if lo is None else lo
        self.put(V.REPORTS / "results.json", dict(final=True, chosen=dict(KXNFLGAME=dict(kind="model alone", thr=thr, passed=passed, test_n=150, test_roi=.05 if passed else -.05, test_lo=lo, test_hi=.2))))
        self.approve("results.json", "KXNFLGAME")
        self.put(V.OPPS, dict(ts=self.now - age, rows=[dict(ticker=NFL, title=title, bid=bid, ask=ask, fair=fair, kick_ts=self.now + kick)]))
        self.market(NFL, bid, ask)

    def btc(self, passed=False, p=.65, bid=.55, ask=.56, age=5, settle=None):
        self.put(V.REPORTS / "crypto.json", dict(final=True, chosen=dict(BTC=dict(thr=.04, passed=passed, test_trades=174, late_roi=.03, val_roi=.08, test_roi=.11 if passed else -.05, test_lo=.01 if passed else -.12, test_hi=.45))))
        self.approve("crypto.json", "KXBTC15M")
        ts = self.now - age
        x = dict(coin="BTC", src="book", ticker=BTC, k=5, ts=ts, close=self.now + 300, strike=48005.75, bid=bid, ask=ask, bid_n=500, ask_n=500, p={"price + formula + momentum": p})
        V.FORECASTS.write_text(json.dumps(x) + "\n" + (json.dumps(dict(settle=BTC, y=settle)) + "\n" if settle is not None else ""))
        self.put(V.VIEW, dict(ts=ts, now=dict(BTC=x)))
        self.market(BTC, bid, ask, title="BTC price up in next 15 mins?", closes=300)


def out():
    return json.loads(V.OUT.read_text())


@pytest.fixture
def w(tmp_path, monkeypatch):
    for k, v in dict(REPORTS=tmp_path, OPPS=tmp_path / "opps.json", PAPER=tmp_path / "paper.json", VIEW=tmp_path / "view.json", FORECASTS=tmp_path / "f.jsonl",
                     SPORTS=tmp_path / "sports_desk.json", OUT=tmp_path / "verdicts.json", LOG=tmp_path / "v.jsonl", PID=tmp_path / "v.pid", QUOTES=tmp_path / "q.json", _cache={}, _series={}).items():
        monkeypatch.setattr(V, k, v, raising=False)
    x = World()
    x.put(V.REPORTS / "sports.json", dict(rows=[]))
    x.put(V.PAPER, RISK)
    monkeypatch.setattr(V, "client", lambda: x)
    monkeypatch.setattr(V.subprocess, "run", lambda a, **k: x.sent.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
    return x


def test_failed_type_is_never_good_even_with_a_huge_edge(w):
    w.nfl(False, fair=.95)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "bad" and r["fair"] == .495 and r["max_stake"] == 0
    assert V.check(NFL, "yes", .02)["verdict"] == "unknown"
    V.Board().tick()
    assert not w.sent and out()["counts"]["good"] == 0


def test_passed_type_with_edge_is_good(w):
    w.nfl(True, fair=.60)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "good" and 0 < r["max_stake"] <= 25 and r["group"] == "NFL"
    f = fee(.5, r["qty"]) / r["qty"]
    assert r["qty"] > 1 and r["qty"] * .5 + fee(.5, r["qty"]) <= r["max_stake"] and "if our estimate is right" in r["reason"] and "simulated" in r["evidence"]
    assert r["ev"] == pytest.approx(.6 - .5 - f, abs=1e-6) and r["ev_pct"] == pytest.approx(r["ev"] / (.5 + f), abs=1e-5)
    assert set(r) == set("qty ticker title group side price fair fee ev ev_pct proven verdict reason evidence max_stake ts closes".split())
    assert V.check(NFL, "no")["verdict"] == "bad"


@pytest.mark.parametrize("change", [dict(thr=.2), dict(kick=5 * 3600), dict(kick=-60), dict(age=7200)])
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
    go = lambda ts, live: V.judge(NFL, "t", "NFL", "yes", q | dict(ts=ts), live=live, fees=FEES)["verdict"]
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
    r = V.check(NEW, "yes", "0.40")
    assert r["verdict"] == "unproven" and "waits" in r["reason"] and r["ev"] is None and r["qty"] == 1
    assert V.check(NEW, "yes", .43)["verdict"] == "bad"


def test_price_below_the_offer_shows_no_gain(w):
    w.market(NEW, .98, .99)
    r = V.check(NEW, "yes", .55)  # below the best bid: only a fall could fill it, and then the estimate is void
    assert r["verdict"] == "unknown" and r["ev"] is None and r["ev_pct"] is None and r["fair"] == pytest.approx(.985)
    assert "99¢" in r["reason"] and "only fill if the market moved that far" in r["reason"]
    assert V.check(NEW, "no", .01)["ev"] is None and V.check(NEW, "yes", .99)["ev"] < 0
    w.nfl(True, fair=.60)  # even a passed type was only tested buying at the offer
    r = V.check(NFL, "yes", .30)
    assert r["verdict"] == "unknown" and r["ev"] is None and r["max_stake"] == 0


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
    r, e = out(), .65 - .56 - fee(.56, 1)
    assert r["counts"]["unproven"] == 1 and r["rows"][0]["side"] == "yes" and r["rows"][0]["ev"] == pytest.approx(e)
    assert len(r["recent"]) == 1 and r["recent"][0]["outcome"] is None and not w.sent
    assert V.check(BTC, "yes")["verdict"] == "unproven" and V.check(BTC, "no")["verdict"] == "bad"
    w.btc(settle=1.0)
    V.Board().tick()  # a restart keeps the record
    x = out()["recent"]
    assert len(x) == 1 and x[0]["outcome"] == 1 and x[0]["net"] == pytest.approx(1 - .56 - fee(.56, 1))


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
        rows.append(dict(coin="BTC", src="book", ticker=f"T-{i // 4}", ts=i, close=i, strike=1.0, bid=b, ask=b + .01, bid_n=g.choice([0, .5, 900]), ask_n=900, y=1,
                         p={k: min(.99, max(.01, b + g.uniform(-.15, .15))) for k in ("formula alone", "price + formula + momentum")}))
    monkeypatch.setattr(V, "lines", lambda p: rows)
    assert sum(f["bet"] for f in V.fires().values()) == scoreboard(rows)["BTC"]["bets"] > 20


def test_one_alert_per_trade_after_a_live_requote(w):
    w.nfl(True, fair=.60)
    b = V.Board()
    b.tick(); b.tick()
    assert w.asked[-2:] == ["/markets", "/markets/orderbooks"] and f"/markets/{NFL}" not in w.asked
    V.Board().tick()  # still once after a restart
    assert len(w.sent) == 1 and out()["counts"]["good"] == 1


def test_alerts_are_capped_each_hour(w):
    ts = [f"KXNFLGAME-27JAN03G{i}-A" for i in range(9)]
    w.many(ts)
    w.put(V.PAPER, RISK)
    rows = [V.check(t, "yes") for t in ts]
    assert {r["verdict"] for r in rows} == {"good"}
    b = V.Board()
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
    b.scan_ts -= V.RETRY + 1
    b.scans()  # a failed scan is tried again after two minutes, not thirty
    assert len(made) == 2


# ---------- found by the auditor ----------
@pytest.mark.parametrize("passed", [False, True])
@pytest.mark.parametrize("ask", [.30, .54, .58])
def test_crypto_signal_is_void_once_the_price_has_moved(w, passed, ask):
    w.btc(passed=passed)
    w.market(BTC, round(ask - .01, 2), ask, closes=300)
    r = V.check(BTC, "yes")
    assert r["verdict"] in ("bad", "unknown") and "would bet" not in r["reason"] and "moved" in r["reason"]
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and not w.sent


def test_crypto_signal_expires_after_30_seconds_and_survives_one_cent(w):
    w.btc(age=40)
    assert V.check(BTC, "yes")["verdict"] == "bad"
    w.btc(age=5)
    w.market(BTC, .56, .57, closes=300)
    assert V.check(BTC, "yes")["verdict"] == "unproven"


def test_nfl_edge_must_exist_at_the_scan_price_too(w):
    w.nfl(True, fair=.535, bid=.50, ask=.51)
    w.market(NFL, .48, .49)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unproven" and "after the price moved" in r["reason"]


def test_good_row_is_requoted_every_tick(w):
    w.btc(passed=True, age=2)
    b = V.Board()
    b.tick()
    assert out()["counts"]["good"] == 1
    w.market(BTC, .80, .81, closes=300)
    b.tick()
    assert out()["counts"]["good"] == 0 and len(w.sent) == 1


@pytest.fixture
def clock(monkeypatch):
    class T:
        off = 0

        def __getattr__(self, k):
            return getattr(time, k)

        def time(self):
            return time.time() + self.off
    t = T()
    monkeypatch.setattr(V, "time", t)
    return t


def test_good_row_is_dropped_when_its_quote_ages_before_writing(w, clock, monkeypatch):
    a, b = "KXNFLGAME-27JAN03AAABBB-AAA", "KXNFLGAME-27JAN03CCCDDD-CCC"
    w.many([a, b], fair=[.71, .70])
    real = V.Board.confirm

    def slow(self, r, *k):
        clock.off += 11 if r["ticker"] == b else 0
        return real(self, r, *k)
    monkeypatch.setattr(V.Board, "confirm", slow)
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and not w.sent


def test_alert_needs_the_trade_to_be_good_still(w, monkeypatch):
    w.nfl(True, fair=.60)
    real = V.save
    monkeypatch.setattr(V, "save", lambda p, o: (real(p, o), w.market(NFL, .70, .71) if p == V.OUT else None))
    V.Board().tick()  # the price jumps after the file is written
    assert not w.sent


def test_stakes_already_called_count_against_the_limits(w):
    games = ["26DEC31BALCIN", "27JAN03BUFMIA", "27JAN03DETCHI"]
    w.many([f"{k}-{g}-A" for g in games for k in ("KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL")])
    b = V.Board()
    for _ in range(3):
        b.tick()
    V.Board().tick()
    good = [r for r in out()["recent"] if r["verdict"] == "good"]
    assert good and sum(r["max_stake"] for r in good) <= 100
    for g in games:
        assert sum(r["max_stake"] for r in good if g in r["ticker"]) <= 50


def test_one_bet_per_game_persists_and_applies_to_check(w):
    ts = ["KXNFLSPREAD-26DEC31BALCIN-BAL3", "KXNFLSPREAD-26DEC31BALCIN-BAL7"]
    w.many(ts, fair=[.70, .60])
    V.Board().tick()
    w.many(ts, fair=[.60, .71])
    V.Board().tick()  # the other line now looks better, after a restart
    assert len(w.sent) == 1 and [r["ticker"] for r in out()["recent"] if r["verdict"] == "good"] == ts[:1]
    assert [V.check(t, "yes")["verdict"] for t in ts] == ["good", "unproven"]


def test_both_sides_of_a_contract_never_alert(w):
    w.nfl(True, fair=.60)
    V.Board().tick()
    w.nfl(True, fair=.38)
    assert V.check(NFL, "no")["verdict"] == "unproven"
    V.Board().tick()
    assert len(w.sent) == 1


INF, NAN = float("inf"), float("nan")


@pytest.mark.parametrize("bad", [dict(test_lo=INF), dict(test_lo=NAN), dict(test_lo=True), dict(test_lo="0.1"), dict(thr=NAN), dict(thr=-5), dict(thr=0), dict(thr=1), dict(thr=True),
                                 dict(thr="0.02"), dict(thr=None), dict(test_n=99), dict(test_n=None), dict(test_n=NAN), dict(test_roi=NAN), dict(test_roi=-.5), dict(test_hi=-1), dict(test_hi=None),
                                 dict(min_bets=500)])
def test_report_values_must_make_sense(w, bad):
    w.nfl(True, fair=.60)
    w.put(V.REPORTS / "results.json", dict(final=True, chosen=dict(KXNFLGAME=PASS | bad)))
    w.approve("results.json", "KXNFLGAME")
    r = V.check(NFL, "yes")
    assert r["verdict"] == "bad" and "never been tested" not in r["evidence"]


def test_only_an_independent_check_of_this_exact_report_makes_it_proven(w):
    w.nfl(True, fair=.60)
    f = V.REPORTS / "approved.json"
    good = json.loads(f.read_text())["approved"][0]
    assert V.check(NFL, "yes")["proven"] is True
    for x in (None, "{broken", "[]", json.dumps(dict(approved=good)), *(json.dumps(dict(approved=[good | c])) for c in (dict(sha256="0" * 64), dict(type="KXNFLSPREAD"), dict(report="crypto.json"), dict(by=""), dict(ts=None)))):
        f.unlink(missing_ok=True) if x is None else f.write_text(x)
        r = V.check(NFL, "yes")
        assert r["verdict"] == "good" and r["proven"] is False and "independently" in r["reason"] and not V.standing("KXNFLGAME")["approved"]
    f.write_text(json.dumps(dict(approved=[good])))
    assert V.check(NFL, "yes")["proven"] is True
    (V.REPORTS / "results.json").write_text((V.REPORTS / "results.json").read_text() + " ")  # any edit voids it
    assert V.check(NFL, "yes")["proven"] is False


# ---------- the lower bar ----------
YDS, NBA = "KXNFLRECYDS-26DEC31BALCIN-BALZFLOWERS4-60", "KXNBASPREAD-26DEC29SASMEM-SAS4"
LEAN = dict(kind="model alone", thr=.04, passed=False, val_roi=.045, test_n=903, test_roi=.045, test_lo=-.07, test_hi=.16)


def yards(w, model=.60, bid=.49, ask=.50, kick=3600, **change):
    w.put(V.REPORTS / "results.json", dict(final=True, chosen=dict(KXNFLRECYDS=LEAN | change)))
    w.put(V.OPPS, dict(ts=w.now, rows=[dict(ticker=YDS, title="Zay Flowers: 60+ (BAL at CIN)", bid=bid, ask=ask, fair=(bid + ask) / 2, model=model, kick_ts=w.now + kick)]))
    w.market(YDS, bid, ask)


def test_a_rule_that_made_money_is_good_but_marked_not_proven(w):
    yards(w)
    r = V.check(YDS, "yes")
    assert r["verdict"] == "good" and r["proven"] is False and r["fair"] == .60 and 0 < r["max_stake"] <= 25
    assert "Not proven" in r["reason"] and "luck" in r["evidence"] and not V.standing("KXNFLRECYDS")["approved"]
    V.Board().tick()
    a, = w.sent
    assert a[7] == "Kalshi: good trade, not proven" and out()["counts"]["good"] == 1


@pytest.mark.parametrize("change", [dict(test_roi=-.01), dict(test_roi=0), dict(val_roi=-.01), dict(val_roi=None), dict(test_n=99), dict(min_bets=1000), dict(thr=.2), dict(thr=None), dict(model=.55),
                                    dict(kick=5 * 3600), dict(kick=-60), dict(kind="price + model"), dict(test_hi=INF)])
def test_the_lower_bar_still_needs_every_condition(w, change):
    yards(w, **change)
    r = V.check(YDS, "yes")
    assert r["verdict"] == "bad" and r["fair"] == pytest.approx(.495) and r["max_stake"] == 0


def test_the_lower_bar_needs_a_final_report(w):
    yards(w)
    w.put(V.REPORTS / "results.json", dict(final=False, chosen=dict(KXNFLRECYDS=LEAN)))
    assert V.check(YDS, "yes")["verdict"] == "bad"


@pytest.mark.parametrize("late,val,want", [(.03, .08, "good"), (-.19, .09, "unproven"), (.03, -.01, "unproven")])
def test_crypto_must_also_have_paid_a_minute_late(w, late, val, want):
    w.btc()
    w.put(V.REPORTS / "crypto.json", dict(final=True, chosen=dict(BTC=dict(thr=.04, passed=False, test_trades=174, late_roi=late, val_roi=val, test_roi=.11, test_lo=-.12, test_hi=.45))))
    V.Board().tick()
    r = out()
    assert r["rows"][0]["verdict"] == want and [x["verdict"] for x in r["recent"]] == [want] and len(w.sent) == (want == "good")


def nba(w, monkeypatch, roi=.10, starts=3400, chance=.60, seen=5):
    monkeypatch.setitem(SERIES, "KXNBASPREAD", "quadratic")
    w.put(V.REPORTS / "sports.json", dict(rows=[dict(series="KXNBASPREAD", n=584, trades=124, passed=False, roi=roi, lo=-.09, hi=.31, strict=-.2)]))
    w.put(V.SPORTS, dict(rows=[dict(ticker=NBA, title="San Antonio by more than 3.5", chance=chance, bid=.49, ask=.50, quote_ts=w.now - seen, starts=w.now + starts)]))
    w.market(NBA, .49, .50)


def test_sports_signals_reach_the_verdicts(w, monkeypatch):
    nba(w, monkeypatch)
    assert V.check(NBA, "yes")["verdict"] == "good"
    V.Board().tick()
    assert out()["counts"]["good"] == 1 and out()["rows"][0]["group"] == "NBA" and len(w.sent) == 1


@pytest.mark.parametrize("change", [dict(roi=-.01), dict(starts=7200), dict(starts=1800), dict(chance=.52), dict(seen=700)])
def test_sports_signals_need_every_condition(w, monkeypatch, change):
    nba(w, monkeypatch, **change)
    assert V.check(NBA, "yes")["verdict"] == "bad"
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and not w.sent


def test_a_sports_signal_is_void_once_the_price_moves(w, monkeypatch):
    nba(w, monkeypatch)
    w.market(NBA, .47, .48)
    r = V.check(NBA, "yes")
    assert r["verdict"] == "bad" and "moved" in r["reason"]


@pytest.mark.parametrize("info", [None, dict(fee_type="flat", fee_multiplier=1), dict(fee_type="quadratic", fee_multiplier=None), dict(fee_multiplier=1), dict(fee_type="quadratic", fee_multiplier=NAN)])
def test_unconfirmed_fee_is_unknown_in_check_and_loop(w, info):
    w.nfl(True, fair=.60)
    w.series["KXNFLGAME"] = info
    V.Board().tick()
    for r in (V.check(NFL, "yes"), out()["rows"][0]):
        assert r["verdict"] == "unknown" and r["fee"] is None and r["ev"] is None and "fee" in r["reason"]


def test_the_loop_uses_the_real_fee_multiplier(w):
    w.nfl(False)
    w.series["KXNFLGAME"] = dict(fee_type="quadratic", fee_multiplier=2)
    V.Board().tick()
    assert out()["rows"][0]["fee"] == fee(.5, 1, 2) == V.check(NFL, "yes")["fee"] == .04


def test_fee_is_for_the_number_bought(w):
    w.nfl(True, fair=.538)  # 2.05 cents of edge before rounding
    w.put(V.PAPER, RISK | dict(risk_today=99.4))
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unproven" and r["qty"] == 1 and r["fee"] == .02 and r["ev"] == pytest.approx(.018)
    w.nfl(False)
    assert V.check(NFL, "yes")["fee"] == .02 and V.check(NFL, "yes")["qty"] == 1


@pytest.mark.parametrize("bad", [dict(risk_today=NAN), dict(risk_today=-1e9), dict(open_risk=NAN), dict(open_risk=-1), dict(equity=NAN), dict(peak=NAN), dict(peak=0), dict(equity="5000"), dict(equity=True),
                                 dict(positions=[dict(ticker="ABC", status="Open", qty=-9, price=1, fee=0)]), dict(positions=5)])
def test_nonsense_paper_values_block(w, bad):
    w.nfl(True, fair=.60)
    w.put(V.PAPER, RISK | bad)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unproven" and r["max_stake"] == 0


def test_paper_position_without_a_dash_is_harmless(w):
    w.nfl(True, fair=.60)
    w.put(V.PAPER, RISK | dict(positions=[dict(ticker="ABC", status="Open", qty=1, price=1, fee=0)]))
    assert V.check(NFL, "yes")["verdict"] == "good"


def test_edge_just_over_the_threshold_counts(w):
    w.btc(p=.5 + .07 * .25 + .04 + 3e-7, bid=.49, ask=.50)
    V.Board().tick()
    assert len(out()["recent"]) == 1 and V.check(BTC, "yes")["verdict"] == "unproven"


@pytest.mark.parametrize("line", ['{"coin": "BTC", "ts": 1}', '{"coin": "BTC", "ts": null, "ticker": 5, "p": {}}', "[1]", "7", '{"coin": "BT'])
def test_one_bad_forecast_line_hides_nothing_else(w, line):
    w.btc()
    V.FORECASTS.write_text(line + "\n" + V.FORECASTS.read_text())
    V.Board().tick()
    assert out()["counts"]["unproven"] == 1


def test_scan_price_without_its_own_time_is_unknown(w):
    w.nfl(False)
    w.markets.clear()  # no longer listed as open
    V.Board().tick()
    r = out()["rows"][0]
    assert r["verdict"] == "unknown" and r["ts"] is None


def test_one_trade_is_listed_once_when_it_becomes_good(w):
    w.nfl(True, fair=.60)
    w.put(V.PAPER, RISK | dict(risk_today=100))
    V.Board().tick()
    w.put(V.PAPER, RISK | dict(risk_today=0.0))
    V.Board().tick()
    assert [r["verdict"] for r in out()["recent"]] == ["good"]


def test_half_written_log_line_does_not_swallow_the_next_record(w):
    w.nfl(True, fair=.60)
    V.LOG.write_text('{"call": {"ticker": "KXA')
    V.Board().tick()
    kept = [x for x in V.LOG.read_text().splitlines() if x.endswith("}")]
    assert [list(json.loads(x))[0] for x in kept] == ["call", "alert"]
    V.Board().tick()
    assert len(w.sent) == 1 and len(out()["recent"]) == 1


def test_unreadable_log_blocks_good(w, monkeypatch):
    w.nfl(True, fair=.60)
    V.LOG.mkdir()
    assert V.check(NFL, "yes")["verdict"] == "unproven"


def test_alert_never_rounds_the_stake_up(w):
    V.notify(dict(side="yes", price=.5, max_stake=.6, title="t"))
    V.notify(dict(side="yes", price=.5, max_stake=24.999, title="t"))
    assert "$0.60" in w.sent[0][-1] and "$24.99" in w.sent[1][-1]


def test_wording_when_results_are_missing_or_nothing_was_offered(w):
    w.market(NFL, .49, .5)
    assert "could not be read" in V.check(NFL, "yes")["evidence"]  # no results.json at all
    w.btc()
    x = json.loads(V.FORECASTS.read_text())
    V.FORECASTS.write_text(json.dumps(x | dict(ask_n=0)) + "\n")
    r = V.check(BTC, "yes")
    assert r["verdict"] == "bad" and "one bet" not in r["reason"] and "nothing was on offer" in r["reason"]
    w.put(V.REPORTS / "weather.json", dict(series="KXHIGHNY"))
    w.market(NEW, .40, .44)
    assert "own report (weather)" in V.check(NEW, "yes")["evidence"]


def test_quotes_are_saved_with_their_own_times_and_fees(w):
    w.nfl(False)
    V.Board().tick()
    q = json.loads(V.QUOTES.read_text())
    assert q["fees"] == dict(KXNFLGAME=dict(mult=1.0, maker=True)) and q["quotes"][NFL]["ask"] == .5 and abs(q["quotes"][NFL]["ts"] - time.time()) < 5
    assert not V.QUOTES.with_suffix(".tmp").exists()


# ---------- order-book quotes ----------
def no_book(w, monkeypatch, how):
    """The order book stops answering while the cached listing still does."""
    real = w.get

    def get(path, **k):
        if path != "/markets/orderbooks":
            return real(path, **k)
        if isinstance(how, Exception):
            raise how
        return how
    monkeypatch.setattr(w, "get", get)


FAILURES = [RuntimeError("429"), V.httpx.ConnectError("down"), None, {}, {"orderbooks": None}, {"orderbooks": []}, {"orderbooks": [{"ticker": NFL}]},
            {"orderbooks": [{"ticker": NFL, "orderbook_fp": {"yes_dollars": [["x", "1"]]}}]}]


def test_check_uses_the_book_and_not_the_cached_quote(w):
    w.nfl(True, fair=.60, bid=.49, ask=.50)
    m = w.markets[NFL]
    r = V.check(NFL, "yes")
    assert (m["yes_bid_dollars"], m["yes_ask_dollars"]) == ("0.0200", "0.0300") and (r["price"], r["verdict"]) == (.50, "good")
    assert V.check(NFL, "no")["price"] == pytest.approx(.51)
    w.market(NFL, .60, .61)
    assert V.check(NFL, "yes")["price"] == .61


@pytest.mark.parametrize("how", FAILURES)
def test_a_failed_book_is_unknown_everywhere(w, monkeypatch, how):
    w.nfl(True, fair=.60)
    w.markets[NFL] |= dict(yes_bid_dollars="0.4900", yes_ask_dollars="0.5000")  # a fallback to these would say good
    assert V.check(NFL, "yes")["verdict"] == "good"
    no_book(w, monkeypatch, how)
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unknown" and "order book" in r["reason"] and r["price"] is None
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and not w.sent and all(x["verdict"] == "unknown" for x in out()["rows"] if x["ticker"] == NFL)


@pytest.mark.parametrize("bid,ask", [(None, .5), (.49, None), (None, None)])
def test_an_empty_side_is_unknown(w, bid, ask):
    w.nfl(True, fair=.60)
    w.market(NFL, bid, ask)
    w.markets[NFL] |= dict(yes_bid_dollars="0.4900", yes_ask_dollars="0.5000")
    r = V.check(NFL, "yes")
    assert r["verdict"] == "unknown" and "Nobody is quoting" in r["reason"]
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and not w.sent


def test_book_lost_between_the_pass_and_the_requote_is_not_good(w, monkeypatch):
    w.nfl(True, fair=.60)
    b, real = V.Board(), V.Board.requote

    def lose(self, rows):
        no_book(w, monkeypatch, RuntimeError("timeout"))
        return real(self, rows)
    monkeypatch.setattr(V.Board, "requote", lose)
    b.tick()
    assert out()["counts"]["good"] == 0 and not w.sent


def test_books_are_read_in_batches_and_every_contract_stays_fresh(w, clock, monkeypatch):
    from kalshiquant import crypto_live
    monkeypatch.setattr(crypto_live, "time", clock)
    ts = [f"KXNFLGAME-27JAN03G{i:04}-A" for i in range(1776)]
    w.many(ts)
    b, n = V.Board(), lambda: w.asked.count("/markets/orderbooks")
    b.listed = dict(w.markets)
    w.asked.clear()
    b.reread(ts, V.time.time())
    assert n() == 18 and len(b.quotes) == 1776
    start = n()
    for _ in range(30):  # five minutes
        clock.off += V.TICK
        b.reread(ts, V.time.time())
        assert max(V.time.time() - q["ts"] for q in b.quotes.values()) <= 80
    assert n() - start == 90  # 18 a minute


def test_a_contract_that_leaves_the_listing_loses_its_quote(w):
    w.nfl(False)
    b = V.Board()
    b.tick()
    assert NFL in b.quotes
    w.markets.clear()
    b.list_ts = 0
    b.tick()
    assert NFL not in b.quotes and NFL not in b.listed


def test_crypto_view_without_an_order_book_source_is_not_judged(w):
    w.btc(True, p=.70)
    assert V.check(BTC, "yes")["verdict"] == "good"
    w.put(V.VIEW, dict(ts=w.now, now=dict(BTC={k: v for k, v in json.loads(V.VIEW.read_text())["now"]["BTC"].items() if k != "src"})))
    V.FORECASTS.write_text(V.FORECASTS.read_text().replace('"src": "book", ', ""))
    V._cache.clear()
    V.Board().tick()
    assert out()["counts"]["good"] == 0 and V.check(BTC, "yes")["verdict"] != "good" and not V.fires()


def test_new_calls_carry_their_source(w):
    w.nfl(True, fair=.60)
    V.Board().tick()
    calls = [json.loads(x)["call"] for x in V.LOG.read_text().splitlines() if "call" in json.loads(x)]
    assert calls and all(c["src"] == "book" for c in calls)
