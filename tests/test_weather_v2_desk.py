import json, time
import pytest
from kalshiquant import desks, sim, weather_v2_desk as D
from test_desks import Api, book, floor, go  # noqa: F401 (floor is a fixture)

T = 1798664400  # 21:00 UTC on 2026-12-30


def row(**k):
    return dict(ticker="KXHIGHNY-26DEC31-B46.5", event="KXHIGHNY-26DEC31", when="evening", day="2026-12-31", station="NYC", kind="between", lo=46, hi=47, bid=.30, ask=.32,
                quote_ts=T + .5, v1=.4, v2=.45, high1=44.0, high2=46.2, decision=T, logged=T + 7) | k


def write(p, *rows, tail=""):
    p.write_text("".join(json.dumps(r) + "\n" for r in rows) + tail)
    return p


def test_labels_match_kalshi_wording():
    assert D.label(row(kind="greater", lo=49, hi=None)) == "50° or above"
    assert D.label(row(kind="less", lo=None, hi=42)) == "41° or below"
    assert D.label(row()) == "46° to 47°"


def test_rows_only_in_the_quarter_hour_after_the_decision(tmp_path):
    p = write(tmp_path / "l.jsonl", row(), row(ticker="KXHIGHNY-26DEC31-T49", bid=0.0, ask=.01), tail='{"ticker": "half')
    at = lambda s: D.signals(p, lambda: T + s)["rows"]
    assert not at(-1) and not at(900) and len(at(8)) == 1  # nothing to sell to at a zero bid
    x = at(8)[0]
    assert desks.usable(x, T + 8) and x["chance"] == .45 and x["plain"] == "New York's high on Dec 31 is 46° to 47°"
    assert x["closes"] == T + 32 * 3600  # midnight in New York after the market day
    assert D.signals(tmp_path / "none.jsonl")["rows"] == []


def test_new_lines_are_picked_up(tmp_path):
    p = write(tmp_path / "l.jsonl", row())
    assert len(D.signals(p, lambda: T + 8)["rows"]) == 1
    write(p, row(), row(ticker="KXHIGHNY-26DEC31-B48.5", lo=48, hi=49))
    assert len(D.signals(p, lambda: T + 8)["rows"]) == 2


@pytest.mark.parametrize("v2, side", [(.45, "yes"), (.15, "no"), (.35, None)])
def test_it_bets_its_own_account_only_past_five_cents(floor, tmp_path, v2, side):
    now = time.time()
    p = write(tmp_path / "l.jsonl", row(v2=v2, decision=now - 5, quote_ts=now - 5, day="2099-01-01", event="KXHIGHNY-99JAN01"))
    f = floor(weather_v2=lambda: D.signals(p))
    f.api = Api(book(.30, .32))
    go(f), go(f)
    a = f.acc["weather_v2"]
    assert "weather" not in f.acc and [b["side"] for b in a.open.values()] == ([side] if side else [])
    assert sum(b["cost"] for b in a.open.values()) <= .02 * sim.START + 1
