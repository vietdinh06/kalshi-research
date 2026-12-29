import sqlite3, time
import pytest
from kalshiquant.paper import Paper
from kalshiquant.risk import Limits, size
OK = dict(prob=.65, price=.5, quote_age=1, displayed=1e5, risk_today=0, game_risk=0, open_risk=0, equity=5000, peak=5000)


@pytest.mark.parametrize("change,why", [
    ({}, "per-market cap"), ({"quote_age": 999}, "stale quote"), ({"equity": 4400}, "drawdown halt"),
    ({"prob": .4}, "no edge"), ({"prob": float("nan")}, "abnormal price or forecast"), ({"risk_today": 100}, "daily risk cap"),
    ({"game_risk": 50}, "game cap"), ({"open_risk": 500}, "open risk cap"), ({"displayed": 10}, "displayed size")])
def test_limits(change, why):
    usd, w = size(**(OK | change))
    assert w == why and 0 <= usd <= Limits().per_market


def test_paper_account(tmp_path):
    p = Paper(tmp_path / "a.db")
    q, _ = p.buy("T1", "t", "G", "yes", .7, .5, 1e5, time.time(), {})
    assert q > 0 and p.buy("T1", "t", "G", "yes", .7, .5, 1e5, time.time(), {}) == (0, "already held")
    for i in range(30):
        p.buy(f"X{i}", "t", f"G{i}", "yes", .7, .5, 1e5, time.time(), {})
    a = p.account({})
    assert a["risk_today"] <= 100
    with pytest.raises(sqlite3.IntegrityError):
        p.db.execute("delete from fills")
    p.settle("T1", 1.0); p.settle("T1", 0.0)
    b = Paper(tmp_path / "a.db").account({})  # survives a restart, first settlement stands
    cost = [x for x in b["positions"] if x["ticker"] == "T1"][0]
    assert b["realized"] == pytest.approx(q - q * .5 - cost["fee"])


def test_no_side_settlement(tmp_path):
    p = Paper(tmp_path / "b.db")
    q, _ = p.buy("N", "t", "G", "no", .8, .6, 1e5, time.time(), {})
    p.settle("N", 0.0)
    assert p.account({})["realized"] > 0
