import base64, hashlib, json, re, sys, threading, time, types
import httpx, pytest
from fastapi.testclient import TestClient
from kalshiquant import server

ROW = dict(ticker="KXNFLGAME-26DEC29DALNYG-DAL", title="Dallas wins", group="NFL", side="yes", price=.55, fair=.5, fee=.02,
           ev=-.07, ev_pct=-.1228, verdict="bad", reason="Loses after fees.", evidence="Did not pass.", max_stake=0, ts=1, closes=2)
T = ROW["ticker"]


@pytest.fixture
def web(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "STATE", tmp_path)
    monkeypatch.setattr(server, "busy", threading.Lock())
    monkeypatch.setattr(server, "CHECK_GAP", 0)
    monkeypatch.setattr(server, "QUEUE", .05)
    monkeypatch.setattr(server, "FORECASTS", tmp_path / "forecasts.jsonl")
    monkeypatch.setattr(server, "nfl", lambda: None)
    return TestClient(server.app, base_url="http://127.0.0.1:8766")


@pytest.fixture
def calls(monkeypatch):
    seen = []
    fake = types.SimpleNamespace(check=lambda *a: seen.append(a) or ROW)
    monkeypatch.setattr(server, "verdict", fake)
    return types.SimpleNamespace(seen=seen, mod=fake)


@pytest.mark.parametrize("path", ["/", "/api/state", "/api/check?ticker=X", "/nothing"])
@pytest.mark.parametrize("host", ["evil.example", "evil.example:8766", "127.0.0.1", "127.0.0.1:8765", "127.0.0.1.evil.example:8766", ""])
def test_other_hosts_are_refused_on_every_route(web, path, host):
    assert web.get(path, headers={"Host": host}).status_code == 403


def test_local_hosts_are_served_with_the_content_policy(web):
    for host in ("127.0.0.1:8766", "localhost:8766"):
        r = web.get("/", headers={"Host": host})
        assert r.status_code == 200 and "default-src 'self'" in r.headers["content-security-policy"]
        for path in ("/", "/api/state", "/nothing"):
            r = web.get(path, headers={"Host": host})
            assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"


def test_only_the_page_script_may_run(web):
    r = web.get("/")
    (script,) = re.findall(r"<script[^>]*>(.*?)</script>", r.text, re.S)
    rule = next(x for x in r.headers["content-security-policy"].split("; ") if x.startswith("script-src"))
    assert rule == f"script-src 'sha256-{base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()}'"


def test_other_sites_cannot_start_checks(web, calls):
    ask = lambda **h: web.get("/api/check", params=dict(ticker=T, side="yes"), headers=h).status_code
    assert ask(**{"Sec-Fetch-Site": "cross-site"}) == ask(**{"Sec-Fetch-Site": "same-site"}) == 403 and not calls.seen
    assert ask() == ask(**{"Sec-Fetch-Site": "none"}) == ask(**{"Sec-Fetch-Site": "same-origin"}) == 200


def test_damaged_log_lines_are_skipped(web, tmp_path):
    assert web.get("/api/state").json()["log"] == []
    a, b = dict(ts=1, title="a", detail="x"), dict(ts=2, title="b", detail="y")
    (tmp_path / "log.jsonl").write_bytes(b"\n".join([json.dumps(a).encode(), b'{"ts": 3, "ti', b"", b"7", b"{}", b"\xff\xfe", json.dumps(b).encode()]))
    r = web.get("/api/state")
    assert r.status_code == 200 and r.json()["log"] == [b, a]


def test_check_passes_clean_input_and_returns_the_row(web, calls):
    r = web.get("/api/check", params=dict(ticker=f" {T.lower()} ", side="YES", price="0.55"))
    assert r.status_code == 200 and r.json() == ROW
    web.get("/api/check", params=dict(ticker=T, side="no", price=""))
    assert calls.seen == [(T, "yes", .55), (T, "no", None)]


@pytest.mark.parametrize("bad", [dict(ticker=""), dict(ticker="../portfolio"), dict(ticker="A B C"), dict(ticker="<b>"), dict(side="maybe"),
                                 dict(side=""), dict(price="0"), dict(price="1"), dict(price="55"), dict(price="-1"), dict(price="nan"), dict(price="x")])
def test_bad_input_is_refused_before_kalshi_is_asked(web, calls, bad):
    r = web.get("/api/check", params=dict(ticker=T, side="yes") | bad)
    assert r.status_code == 400 and r.json()["error"] and not calls.seen


def test_links(web):
    f = server.ticker_from
    assert f(f"https://kalshi.com/markets/kxnflgame/nfl-game/{T.lower()}?x=1#y") == T
    assert f(f"kalshi.com/markets/kxnflgame/nfl-game/{T}/") == T
    for bad in ("https://kalshi.com/markets/kxnflgame/nfl-game/kxnflgame-26dec29dalnyg", "https://kalshi.com/markets/kxhighny",
                "https://kalshi.com/markets/x/top-10-songs-this-week", f"https://kalshi.com.evil.example/{T}", f"https://evilkalshi.com/{T}", "http://[x/"):
        with pytest.raises(ValueError):
            f(bad)


@pytest.mark.parametrize("err,code", [(ValueError("No such contract."), 400), (httpx.ConnectError("x"), 502), (RuntimeError("HTTP 503"), 502),
                                      (json.JSONDecodeError("x", "y", 0), 502), (KeyError("x"), 500)])
def test_errors_are_plain(web, calls, err, code):
    def boom(*a):
        raise err
    calls.mod.check = boom
    r = web.get("/api/check", params=dict(ticker=T, side="yes"))
    assert r.status_code == code and set(r.json()) == {"error"}
    assert (r.json()["error"] == "No such contract.") == (code == 400)


@pytest.fixture
def news(monkeypatch):
    import kalshiquant
    seen = []

    def add(name, aliases):
        if name == "bad":
            raise ValueError("Too broad.")
        seen.append(("add", name, aliases))
    fake = types.ModuleType("kalshiquant.news")
    fake.watch_add, fake.watch_remove = add, lambda name: seen.append(("remove", name))
    fake.watch_list = lambda: [dict(name="Bitcoin", aliases=["BTC"], hidden=False)]
    monkeypatch.setitem(sys.modules, "kalshiquant.news", fake)
    monkeypatch.setattr(kalshiquant, "news", fake, raising=False)
    return seen


def test_watchlist_reads_and_changes(web, news):
    now = web.get("/api/watchlist").json()
    assert now[0]["name"] == "Bitcoin"
    assert web.post("/api/watchlist", json=dict(action="add", name=" Josh Allen ", aliases=["J. Allen ", ""])).json() == now
    assert web.post("/api/watchlist", json=dict(action="remove", name="Josh Allen")).status_code == 200
    assert news == [("add", "Josh Allen", ["J. Allen"]), ("remove", "Josh Allen")]


@pytest.mark.parametrize("body", [[], 7, {}, dict(action="buy", name="x"), dict(action="add"), dict(action="add", name=" "), dict(action="add", name=5),
                                  dict(action="add", name="x" * 81), dict(action="add", name="a\nb"), dict(action="add", name="x", aliases="y"),
                                  dict(action="add", name="x", aliases=[1]), dict(action="add", name="x", aliases=["y"] * 21), dict(action="add", name="bad")])
def test_bad_watchlist_changes_are_refused(web, news, body):
    r = web.post("/api/watchlist", json=body)
    assert r.status_code == 400 and r.json()["error"] and not news


def test_watchlist_changes_need_this_page_json_and_a_small_body(web, news):
    ok = json.dumps(dict(action="add", name="x"))
    post = lambda body=ok, **h: web.post("/api/watchlist", content=body, headers={"Content-Type": "application/json"} | h).status_code
    assert post(Host="evil.example:8766") == post(**{"Sec-Fetch-Site": "cross-site"}) == post(**{"Sec-Fetch-Site": "same-site"}) == 403
    assert post(**{"Content-Type": "text/plain"}) == post(**{"Content-Type": "application/x-www-form-urlencoded"}) == 415
    assert post(" " * 9000 + ok) == 413 and post(iter([b" " * 5000, b" " * 5000])) == 413
    assert post("{") == 400 and not news
    assert post(**{"Sec-Fetch-Site": "same-origin", "Content-Type": "application/json; charset=utf-8"}) == 200


@pytest.fixture
def board(monkeypatch):
    seen = []
    fake = types.SimpleNamespace(seen=seen, nfl=lambda: dict(ts=1, picks=[dict(chance=float("nan"))], games=[]),
                                 history=lambda *a: seen.append(a) or dict(ticker=a[0], points=[]))
    monkeypatch.setattr(server, "board", fake)
    return fake


def test_history(web, board):
    get = lambda days="7", ticker=T, **h: web.get("/api/history", params=dict(ticker=ticker, days=days), headers=h)
    assert get().json() == dict(ticker=T, points=[]) and board.seen == [(T, 7)]
    assert [get(d).status_code for d in ("0", "2", "365", "x", "", "-7")] == [400] * 6 and get(ticker="../x").status_code == 400
    assert get(**{"Sec-Fetch-Site": "cross-site"}).status_code == get(Host="evil.example").status_code == 403
    assert len(board.seen) == 1

    def down(*a):
        raise RuntimeError("HTTP 503")
    board.history = down
    assert get().status_code == 502 and "error" in get().json()


def test_history_and_check_share_one_turn(web, board, calls):
    server.busy.acquire()
    assert web.get("/api/history", params=dict(ticker=T, days="1")).status_code == 429
    assert web.get("/api/check", params=dict(ticker=T, side="yes")).status_code == 429
    server.busy.release()


def test_moves_compare_with_up_to_an_hour_ago(monkeypatch):
    monkeypatch.setattr(server, "seen", {})
    at = lambda t, c: server.moves(dict(picks=[dict(series="Game winner", ticker="A", side="yes", chance=c, ts=t), dict(series="Spread", ticker="B", side="no", chance=.5, ts=t)]), t)["picks"]
    a, b = at(1000, .6)
    assert a["was"] is None and "was" not in b
    assert (at(1030, .61)[0]["was"], at(2000, .65)[0]["was_ts"]) == (.6, 1000)
    late = at(5000, .7)[0]
    assert (late["was_ts"], late["was"]) == (2000, .65)  # the first one is more than an hour old
    assert at(99999, .8)[0]["was"] is None


@pytest.mark.parametrize("age,stale", [(0, False), (110, False), (130, True), (-60, True), (None, True)])
def test_old_verdicts_are_not_served_as_current(web, tmp_path, monkeypatch, age, stale):
    rows = [dict(ticker=v, verdict=v, max_stake=9, reason="r") for v in ("good", "unproven", "bad", "unknown")]
    picks = [dict(ticker=v, verdict=v) for v in ("good", "unproven", "bad")]
    monkeypatch.setattr(server, "nfl", lambda: dict(ts=1, picks=list(picks), games=[]))
    (tmp_path / "verdicts.json").write_text(json.dumps(dict(ts=None if age is None else time.time() - age, headline="1 good trade right now", rows=rows,
                                                            counts=dict(good=1, unproven=2, bad=3, unknown=4), recent=[dict(verdict="good")])))
    d = web.get("/api/state").json()
    v, kinds = d["verdicts"], lambda rs: [r["verdict"] for r in rs]
    assert v["stale"] is stale and v["recent"] == [dict(verdict="good")]
    if stale:
        assert v["counts"] == dict(good=0, unproven=0, bad=3, unknown=7) and "out of date" in v["headline"]
        assert kinds(v["rows"]) == ["unknown", "unknown", "bad", "unknown"] and v["rows"][0]["max_stake"] == 0
        assert kinds(d["nfl"]["picks"]) == ["unknown", "unknown", "bad"]
    else:
        assert v["counts"]["good"] == 1 and v["rows"] == rows and d["nfl"]["picks"] == picks


def test_missing_verdicts_also_void_nfl_verdicts(web, monkeypatch):
    monkeypatch.setattr(server, "nfl", lambda: dict(ts=1, picks=[dict(verdict="good")], games=[]))
    d = web.get("/api/state").json()
    assert d["verdicts"] is None and d["nfl"]["picks"][0]["verdict"] == "unknown"


def test_state_lists_desks_and_weather(web, tmp_path):
    assert web.get("/api/state").json()["desks"] == {}
    (tmp_path / "desk_weather.json").write_text(json.dumps(dict(ts=5, name="Weather", rule="r", note="n", every=600, rows=[1, 2], secret=1)))
    (tmp_path / "desk_sports.json").write_text("{")
    (tmp_path / "weather.json").write_text('{"ts": 5, "cities": []}')
    d = web.get("/api/state").json()
    assert d["desks"] == {"weather": dict(ts=5, name="Weather", rule="r", note="n", every=600, signals=2)} and d["weather"] == {"ts": 5, "cities": []}


def test_state_carries_the_scorecard_and_keeps_empty_ranges_empty(web, tmp_path):
    f = tmp_path / "scorecard.json"
    assert web.get("/api/state").json()["scorecard"] is None
    f.write_text('{"ts": 5, "desks": {"nfl": {"advantage": 0.1, "advantage_lo": null, "advantage_hi": NaN}}}')
    assert web.get("/api/state").json()["scorecard"] == {"ts": 5, "desks": {"nfl": {"advantage": .1, "advantage_lo": None, "advantage_hi": None}}}
    f.write_text('{"ts"')
    assert web.get("/api/state").json()["scorecard"] is None


def test_a_broken_board_does_not_break_the_page(board):
    assert server.nfl() == dict(ts=1, picks=[dict(chance=None)], games=[])
    board.nfl = lambda: {}["x"]
    assert server.nfl() is None


def test_crypto_points_keep_only_open_windows(web):
    row = dict(coin="BTC", ticker="A", k=2, ts=5, price=1, strike=2, close=time.time() + 60, bid=.1, ask=.2, p={"formula alone": .3})
    lines = [json.dumps(row | dict(ticker="OLD", close=9)), '{"settle": "A", "y": 1}', '{"coin": "B', "[]", json.dumps(row)]
    server.FORECASTS.write_text("\n".join(lines))
    (got,) = web.get("/api/state").json()["crypto_points"]
    assert got["ticker"] == "A" and got["p"] == {"formula alone": .3}


def test_a_hung_check_times_out_and_blocks_new_ones(web, calls, monkeypatch):
    go = threading.Event()
    calls.mod.check = lambda *a: go.wait(5) and ROW
    monkeypatch.setattr(server, "CHECK_TIMEOUT", .05)
    ask = lambda: web.get("/api/check", params=dict(ticker=T, side="yes")).status_code
    assert ask() == 502 and ask() == 429
    go.set()
    assert server.busy.acquire(timeout=5)  # released once the slow call ends
    server.busy.release()
    monkeypatch.setattr(server, "CHECK_TIMEOUT", 5)
    assert ask() == 200


def test_checks_are_spaced_out(web, calls, monkeypatch):
    monkeypatch.setattr(server, "CHECK_GAP", .2)
    t = time.monotonic()
    for _ in range(3):
        assert web.get("/api/check", params=dict(ticker=T, side="yes")).status_code == 200
    assert time.monotonic() - t >= .4


def test_state_carries_verdicts_and_survives_bad_files(web, tmp_path):
    f = tmp_path / "verdicts.json"
    assert web.get("/api/state").json()["verdicts"] is None
    f.write_text('{"ts": 1, "rows": [{"fair": NaN}]}')
    assert web.get("/api/state").json()["verdicts"]["rows"] == [{"fair": None}]
    f.write_text('{"ts": 1, "ro')
    assert web.get("/api/state").json()["verdicts"] is None
