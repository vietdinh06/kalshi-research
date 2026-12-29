import json, time
import httpx, pytest
import kalshiquant.board as B
import kalshiquant.verdict as V
from kalshiquant.fees import fee

G = "27JAN03BUFMIA"
FEES = dict(mult=1.0, maker=False)
BUF, MIA = f"KXNFLGAME-{G}-BUF", f"KXNFLGAME-{G}-MIA"


def opp(t, sub, bid, ask, model=.8, kick=9000, series="Game winner", at="BUF at MIA"):
    return dict(ticker=t, title=f"{sub} ({at})", series=series, bid=bid, ask=ask, fair=(bid + ask) / 2, model=model, kick_ts=time.time() + kick)


@pytest.fixture
def put(tmp_path, monkeypatch):
    for k, v in dict(REPORTS=tmp_path, OPPS=tmp_path / "o.json", OUT=tmp_path / "v.json", QUOTES=tmp_path / "q.json", LOG=tmp_path / "l.jsonl", _cache={}).items():
        monkeypatch.setattr(V, k, v)
    monkeypatch.setattr(B, "_history", {})

    def go(*rows, age=0, verdicts=(), quotes=None, fees=FEES):
        """By default the loop has just re-quoted every contract at its scan price."""
        V._cache.clear()
        q = {x["ticker"]: dict(bid=x["bid"], ask=x["ask"], bid_n=9, ask_n=9, ts=time.time() - age, closes=None, open=True) for x in rows} if quotes is None else quotes
        V.QUOTES.write_text(json.dumps(dict(ts=time.time() - age, fees={x["ticker"].split("-")[0]: fees for x in rows}, quotes=q)))
        V.OPPS.write_text(json.dumps(dict(ts=time.time() - age, rows=rows)))
        V.OUT.write_text(json.dumps(dict(rows=verdicts)))
        return B.nfl()
    return go


def test_likely_winner_still_needs_more_than_its_chance(put):
    r = put(opp(BUF, "Buffalo", .91, .92), opp(MIA, "Miami", .08, .09, model=.2))
    a, b = r["picks"]
    assert (a["plain"], a["rank"], a["side"]) == ("Buffalo beats Miami", 1, "yes") and b["plain"] == "Miami beats Buffalo"
    assert a["chance"] == pytest.approx(.915) and a["fee"] == pytest.approx(fee(.92, 1)) and a["qty"] == 1
    assert a["breakeven"] == pytest.approx(.93) and a["ev"] == pytest.approx(a["chance"] - a["breakeven"]) and a["ev"] < 0
    assert a["win"] == pytest.approx(.07) and a["lose"] == a["breakeven"] and a["verdict"] == "bad" and a["model"] == .8
    g, = r["games"]
    assert [t["name"] for t in g["teams"]] == ["Buffalo", "Miami"] and g["title"] == "Buffalo at Miami" and (g["away"], g["home"]) == ("BUF", "MIA")
    assert g["teams"][0]["ticker"] == BUF and g["teams"][0]["price"] == .92


def test_no_side_numbers_match_verdict_and_words_are_the_exact_opposite(put):
    t = f"KXNFLSPREAD-{G}-MIA11"
    r = put(opp(t, "Miami wins by over 10.5 points", .20, .24, model=.3, series="Spread"))
    no, yes = r["picks"]
    assert no["side"] == "no" and no["plain"] == "Miami does not win by more than 10.5" and yes["plain"] == "Miami wins by more than 10.5"
    assert no["price"] == pytest.approx(.80) and no["chance"] == pytest.approx(.78) and no["model"] == pytest.approx(.7)
    now = time.time()
    j = V.judge(t, "x", "NFL", "no", dict(bid=.20, ask=.24, bid_n=0, ask_n=0, ts=now), now=now, m=dict(p=None), fees=FEES)
    assert all(no[a] == j[b] for a, b in (("chance", "fair"), ("price", "price"), ("fee", "fee"), ("ev", "ev"), ("verdict", "verdict")))
    assert yes["chance"] + no["chance"] == pytest.approx(1)


@pytest.mark.parametrize("series,sub,side,text", [
    ("KXNFLGAME", "New York G", "yes", "New York Giants beat Miami"), ("KXNFLGAME", "Miami", "no", "Miami does not beat New York Giants"),
    ("KXNFLSPREAD", "New York G wins by over 3.5 points", "no", "New York Giants do not win by more than 3.5"),
    ("KXNFLTOTAL", "Over 44.5 points", "no", "New York Giants and Miami do not score more than 44.5 points combined"),
    ("KXNFLRECYDS", "Ja'Marr Chase: 60+", "yes", "Ja'Marr Chase gets 60 or more receiving yards"),
    ("KXNFLREC", "Ja'Marr Chase: 6+", "no", "Ja'Marr Chase does not get 6 or more receptions"), ("KXNFLNEW", "Odd thing", "no", "NO on Odd thing")])
def test_plain_words(series, sub, side, text):
    assert B.describe(series, sub, side, "NYG", "MIA") == text


def test_every_team_has_a_name():
    assert len(B.CITY) == 32 and all(len(n) > 4 for n in B.CITY.values())


def test_lines_are_thinned_and_near_certain_ones_dropped(put):
    spread = [opp(f"KXNFLSPREAD-{G}-BUF{i}", f"Buffalo wins by over {i}.5 points", m / 100 - .005, m / 100 + .005, series="Spread") for i, m in ((1, 88), (3, 76), (7, 52), (10, 40), (30, 2))]
    props = [opp(f"KXNFLREC-{G}-X{w}-{i}", f"{w}: {i}+", m / 100 - .01, m / 100 + .01, series="Receptions") for w in ("A B", "C D") for i, m in ((2, 80), (4, 55), (6, 20))]
    props = [p | dict(ticker=p["ticker"].replace(" ", "")) for p in props]
    r = put(*spread, *props, opp(BUF, "Buffalo", .985, .995))
    got = {(p["ticker"].split("-")[0], p["ticker"].split("-", 2)[2]) for p in r["picks"]}
    assert got == {("KXNFLSPREAD", "BUF7"), ("KXNFLSPREAD", "BUF3"), ("KXNFLREC", "XAB-4"), ("KXNFLREC", "XCD-4")}
    assert len(r["picks"]) == 8  # both sides of each
    assert [p["chance"] for p in r["picks"]] == sorted((p["chance"] for p in r["picks"]), reverse=True)


def test_missing_winner_contract_uses_the_no_side(put):
    r = put(opp(BUF, "Buffalo", .91, .92))
    assert [p["plain"] for p in r["picks"]] == ["Buffalo beats Miami", "Buffalo does not beat Miami"]
    m = r["games"][0]["teams"][1]
    assert m["abbr"] == "MIA" and m["side"] == "no" and m["chance"] == pytest.approx(.085) and m["ticker"] == BUF


def test_started_games_and_old_prices_are_not_ranked(put):
    late = opp("KXNFLGAME-27JAN03DENNE-NE", "New England", .95, .96, kick=-60, at="DEN at NE")
    r = put(late, opp(BUF, "Buffalo", .50, .52))
    assert [(p["rank"], p["status"]) for p in r["picks"]][:2] == [(1, "current"), (2, "current")]
    assert all(p["rank"] is None and p["status"] == "started" and p["verdict"] == "unknown" for p in r["picks"][2:])
    r = put(opp(BUF, "Buffalo", .5, .52), age=4000)
    assert {p["status"] for p in r["picks"]} == {"old price"} and all(p["rank"] is None for p in r["picks"]) and r["games"][0]["status"] == "old price"


def test_the_loops_quotes_replace_the_scan_prices(put):
    q = {BUF: dict(bid=.60, ask=.63, bid_n=9, ask_n=9, ts=time.time() - 60, closes=None, open=True)}
    a, b = put(opp(BUF, "Buffalo", .91, .92), quotes=q)["picks"]
    assert a["status"] == "current" and a["price"] == .63 and b["price"] == pytest.approx(.40) and a["chance"] == pytest.approx(.615) and a["ts"] == q[BUF]["ts"]


def test_a_scan_price_alone_is_never_current(put):
    r = put(opp(BUF, "Buffalo", .91, .92), quotes={})
    assert {p["status"] for p in r["picks"]} == {"old price"} and all(p["rank"] is None and p["ts"] < time.time() - 800 for p in r["picks"])


def test_unconfirmed_fee_leaves_the_costs_blank(put):
    a = put(opp(BUF, "Buffalo", .91, .92), fees=None)["picks"][0]
    assert a["chance"] == pytest.approx(.915) and a["price"] == .92 and a["verdict"] == "unknown"
    assert all(a[k] is None for k in ("fee", "breakeven", "ev", "win", "lose"))


def test_no_files_gives_an_empty_board(put):
    put()
    V.OPPS.unlink(); V.QUOTES.unlink(); V.OUT.write_text("{broken"); V._cache.clear()
    assert B.nfl() == dict(ts=None, picks=[], games=[])


class Api:
    def __init__(self, candles=None, err=None):
        self.asked, self.candles, self.err = [], candles, err

    def get(self, path, **kw):
        self.asked.append((path, kw))
        if self.err:
            raise self.err
        t = kw["market_tickers"]
        return dict(markets=[] if self.candles is None else [dict(market_ticker=t, candlesticks=self.candles)])


def candle(ts, bid, ask, v="3.00"):
    f = lambda x: {} if x is None else {"close_dollars": x}
    return dict(end_period_ts=ts, yes_bid=f(bid), yes_ask=f(ask), volume_fp=v)


def test_history_keeps_gaps_and_uses_one_request(put, monkeypatch):
    put(opp(BUF, "Buffalo", .91, .92))
    a = Api([candle(300, "0.90", "0.94"), candle(60, "0.80", "0.82"), candle(120, None, "0.90"), candle(180, "0.0000", "1.0000")])
    monkeypatch.setattr(V, "client", lambda: a)
    h = B.history(BUF.lower(), "1")
    assert h["title"] == "Buffalo (BUF at MIA)" and [p["ts"] for p in h["points"]] == [60, 120, 180, 300]  # nothing invented at 240
    assert [p["mid"] for p in h["points"]] == [.81, None, None, .92] and h["points"][1]["ask"] == .9 and h["points"][2]["bid"] is None
    assert h["points"][0]["volume"] == 3
    B.history(BUF, 1)
    assert len(a.asked) == 1
    B.history(BUF, 7); B.history(BUF, 30)
    assert [k["period_interval"] for _, k in a.asked] == [1, 60, 60]
    assert all((k["end_ts"] - k["start_ts"]) / 60 / k["period_interval"] <= 1440 for _, k in a.asked)
    B._history[(BUF, 1)]["ts"] -= 61
    B.history(BUF, 1)
    assert len(a.asked) == 4


@pytest.mark.parametrize("t,d", [("/markets/../portfolio/x", 1), ("KXA-1/x", 1), ("KXA-1,KXB-1", 1), ("KXA-..", 1), (None, 1), (BUF, 2), (BUF, "x"), (BUF, None), (BUF, True), (BUF, 1.5), (BUF, "")])
def test_history_rejects_bad_input_without_asking(put, monkeypatch, t, d):
    a = Api([])
    monkeypatch.setattr(V, "client", lambda: a)
    with pytest.raises(ValueError):
        B.history(t, d)
    assert not a.asked


def test_history_unknown_ticker_and_outage(put, monkeypatch):
    put(opp(BUF, "Buffalo", .91, .92))
    a = Api()
    monkeypatch.setattr(V, "client", lambda: a)
    with pytest.raises(ValueError, match="no price history"):
        B.history("KXNOPE-1", 1)
    assert B.history(BUF, 1)["points"] == []  # known, but nothing recorded yet
    a.err = RuntimeError("Kalshi did not answer")
    with pytest.raises(RuntimeError):
        B.history(BUF, 7)
    a.err = httpx.HTTPStatusError("x", request=None, response=httpx.Response(400))
    with pytest.raises(ValueError, match="400"):
        B.history(BUF, 7)
    a.err = None
    B.history(BUF, 7)  # a failure is never cached
    assert len(a.asked) == 5
