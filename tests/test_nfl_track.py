"""The NFL forward log: right moment, once only, never after kickoff, and nothing guessed. No network."""
import json, os, time
import httpx, pandas as pd, pytest
from kalshiquant import nfl_track as T

KICK = 1_798_766_100
TICK = "KXNFLTOTAL-26DEC31BALCIN-30"
KICKS = {"26DEC31BALCIN": ("2026_17_BAL_CIN", KICK)}


def row(ticker=TICK, title="Over 29.5 points (BAL at CIN)", **k):
    return dict(ticker=ticker, title=title, model=.9, kick_ts=KICK) | k


class Api:
    def __init__(self, clock, fail=(), missing=(), slow=0):
        self.clock, self.fail, self.missing, self.slow, self.calls = clock, set(fail), set(missing), slow, 0

    def books(self, tickers):
        self.calls += 1
        self.clock[0] += self.slow
        if self.calls in self.fail:
            raise httpx.ConnectError("down")
        return {t: dict(bid=.4, ask=.42, bid_n=5., ask_n=6., ts=self.clock[0]) for t in tickers if t not in self.missing}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A clock, a scan file and a stand-in for the slow forecast."""
    clock = [KICK - 3500.]
    monkeypatch.setattr(T.time, "time", lambda: clock[0])
    monkeypatch.setattr(T, "OPPS", tmp_path / "opp.json")
    monkeypatch.setattr(T, "LOG", tmp_path / "live" / "log.jsonl")
    monkeypatch.setattr(T, "kickoffs", lambda: KICKS)
    monkeypatch.setattr(T, "freshen", lambda: None)
    monkeypatch.setattr(T, "FREE", 0)  # the free space of the machine running the tests must not matter
    monkeypatch.setattr(T, "forecast", lambda rows: [r | dict(v2=.8, v2_ts=clock[0], inputs_age=60.) for r in rows])
    T.stop.clear()

    def scan(age=60, rows=None):
        T.OPPS.write_text(json.dumps(dict(ts=clock[0] - age, rows=rows or [row()])))
    scan()
    return clock, scan


def saved():
    return [json.loads(x) for x in T.LOG.read_text().splitlines()] if T.LOG.exists() else []


@pytest.mark.parametrize("before,want", [(25 * 3600, None), (24 * 3600, "day"), (22 * 3600, "day"), (21 * 3600, None), (3601, None), (3600, "hour"), (3000, "hour"), (2999, None), (0, None), (-60, None)])
def test_windows(before, want):
    assert T.window(KICK, KICK - before) == want


def test_a_due_contract_is_saved_with_all_its_times(world):
    assert T.step(Api(world[0]), T.Log(T.LOG)) == (1, "")
    r, = saved()
    assert (r["old"], r["v2"], r["bid"], r["ask"], r["snapshot"], r["floor_strike"]) == (.9, .8, .4, .42, "hour", 29.5)
    assert r["old_ts"] <= r["v2_ts"] <= r["quote_ts"] < r["kick_ts"] and r["inputs_age"] == 60


def test_once_only_also_after_a_restart_and_a_cut_line(world):
    log = T.Log(T.LOG)
    T.step(Api(world[0]), log)
    assert T.step(Api(world[0]), log) == (0, "")
    with open(T.LOG, "a") as f:
        f.write('{"ticker": "KXNFLTOTAL-26DEC31BAL')
    assert T.step(Api(world[0]), T.Log(T.LOG)) == (0, "")
    assert len(T.LOG.read_text().splitlines()) == 2


def test_both_snapshots_are_kept(world):
    clock, scan = world
    log = T.Log(T.LOG)
    clock[0] = KICK - 23.5 * 3600
    scan()
    T.step(Api(clock), log)
    clock[0] = KICK - 3300
    scan()
    T.step(Api(clock), log)
    assert [r["snapshot"] for r in saved()] == ["day", "hour"]


def test_old_or_broken_scans_are_refused(world):
    clock, scan = world
    scan(age=46 * 60)
    n, why = T.step(Api(clock), T.Log(T.LOG))
    assert n == 0 and "46 minutes" in why
    T.OPPS.write_text("{")
    assert T.step(Api(clock), T.Log(T.LOG))[0] == 0 and not saved()


@pytest.mark.parametrize("start,slow", [(3010, 20), (3010, 4000)])
def test_a_quote_that_arrives_after_the_window_or_kickoff_is_not_saved(world, start, slow):
    clock, scan = world
    clock[0] = KICK - start
    scan()
    n, why = T.step(Api(clock, slow=slow), T.Log(T.LOG))
    assert n == 0 and "no quote in time" in why and not saved()


def test_a_failed_request_loses_only_its_batch_and_is_retried(world, monkeypatch):
    clock, scan = world
    monkeypatch.setattr(T, "BATCH", 2)
    scan(rows=[row(f"KXNFLTOTAL-26DEC31BALCIN-{k}", f"Over {k}.5 points (BAL at CIN)") for k in range(30, 35)])
    log = T.Log(T.LOG)
    n, why = T.step(Api(clock, fail=[2]), log)
    assert n == 3 and why.startswith("2 due")
    assert T.step(Api(clock), log) == (2, "")
    assert len({r["ticker"] for r in saved()}) == len(saved()) == 5


def test_a_contract_without_a_book_is_not_invented(world):
    assert T.step(Api(world[0], missing=[TICK]), T.Log(T.LOG))[0] == 0 and not saved()


def test_limits_stop_logging(world, monkeypatch):
    log = T.Log(T.LOG)
    monkeypatch.setattr(T, "FREE", 10 ** 18)
    assert "disk" in T.step(Api(world[0]), log)[1]
    monkeypatch.setattr(T, "FREE", 0)
    T.LOG.write_text("x" * 50 + "\n")
    monkeypatch.setattr(T, "CAP", 10)
    assert "100 MB" in T.step(Api(world[0]), log)[1]


@pytest.mark.parametrize("ticker,title,strike", [
    ("KXNFLGAME-26DEC31BALCIN-BAL", "Baltimore (BAL at CIN)", 0),
    ("KXNFLSPREAD-26DEC31BALCIN-BAL2", "Baltimore wins by over 1.5 points (BAL at CIN)", 1.5),
    (TICK, "Over 29.5 points (BAL at CIN)", 29.5),
    ("KXNFLREC-26DEC31BALCIN-BALJLANE6-2", "Ja'Kobi Lane: 2+ (BAL at CIN)", 1.5)])
def test_strikes_come_from_the_title(ticker, title, strike):
    c = T.contract(row(ticker, title), KICKS)
    assert c["floor_strike"] == strike and c["game_id"] == "2026_17_BAL_CIN"


@pytest.mark.parametrize("bad", [dict(title="Over thirty points (BAL at CIN)"), dict(ticker="KXNFLTOTAL-26DEC31XXXYYY-30"), dict(kick_ts=KICK + 3600), dict(model=None), dict(ticker="KXOTHER-26DEC31BALCIN-1")])
def test_unclear_rows_are_left_out(bad):
    assert T.contract(row(**bad), KICKS) is None


def test_inputs_refresh_only_when_old_and_a_failure_is_not_hidden(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "RAW", tmp_path)
    calls = []

    def refresh():
        calls.append(1)
        raise httpx.ConnectError("down")
    monkeypatch.setattr(T.scan, "refresh", refresh)
    monkeypatch.setattr(T.subprocess, "run", lambda *a, **k: type("R", (), dict(returncode=1)))
    for f in T.INPUTS:
        (tmp_path / f).write_text("x")
    T.freshen()
    assert not calls
    os.utime(tmp_path / T.INPUTS[1], (time.time() - 2 * 86400,) * 2)
    T.freshen()
    assert calls == [1] and T.inputs_age(time.time()) > 86400
    monkeypatch.setattr(T.subprocess, "run", lambda *a, **k: type("R", (), dict(returncode=0)))  # a scan is running
    T.freshen()
    assert calls == [1]


def test_forecast_reruns_when_an_input_changes_and_leaves_gaps_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "RAW", tmp_path)
    for f in T.INPUTS:
        (tmp_path / f).write_text("x")
    calls = []

    def chances(q):
        calls.append(1)
        if len(calls) == 1:
            os.utime(tmp_path / "games.csv", (1, 1))
        return q.assign(v2=float("nan"))
    monkeypatch.setattr(T.nfl_v2, "chances", chances)
    monkeypatch.setattr(T, "starters", lambda g: {"2026_17_BAL_CIN": dict(home_qb="Joe Burrow")})
    monkeypatch.setattr(T, "version", lambda: "v")
    r, = T.forecast([T.contract(row(), KICKS)])
    assert len(calls) == 2 and r["v2"] is None and r["home_qb"] == "Joe Burrow" and r["inputs_age"] > 1e6
    json.dumps(r, allow_nan=False)


def test_starters_say_where_they_came_from(monkeypatch):
    g = pd.DataFrame(dict(game_id=["a", "b"], season=2026, week=[16, 18], home_team="BAL", away_team="CIN", home_qb_id=["1", None], away_qb_id=["2", "3"],
                          home_qb_name=["One", None], away_qb_name=["Two", "Three"]))
    monkeypatch.setattr(T.nfl_v2, "load_games", lambda reserved: g)
    monkeypatch.setattr(T.nfl_v2, "RAW", T.Path("/nonexistent"))
    s = T.starters({"b"})["b"]
    assert (s["home_qb"], s["home_qb_from"], s["away_qb"], s["away_qb_from"]) == ("One", "last starter", "Three", "schedule")


def test_request_rate_stays_in_budget():
    q = T.client()
    for _ in range(50):
        q.lim.ok()
    assert q.lim.rate <= .2


def test_only_one_writer(monkeypatch):
    monkeypatch.setattr(T.pid, "claim", lambda *a: False)
    with pytest.raises(SystemExit):
        T.main("once")
