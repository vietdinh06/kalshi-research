"""The shared list of open markets and its word search."""
import json, time
from kalshiquant import markets


def ev(t, title, names=("Yes",), vol=0, cat="Politics"):
    return dict(event=t, series=t, category=cat, title=title, sub="", volume24=vol, markets=[dict(ticker=t + "-" + n, name=n, bid=.4, ask=.5, volume24=vol, closes=None) for n in names])


class Api:
    calls = 0

    def pages(self, path, key, **p):
        self.calls += 1
        yield dict(event_ticker="E1", series_ticker="S", category="Economics", title="Gas prices", markets=[
            dict(ticker="E1-A", status="active", yes_sub_title="Above 3", yes_bid_dollars="0.4000", yes_ask_dollars="0.4500", volume_24h_fp="12.00", close_time="x"),
            dict(ticker="E1-B", status="closed")])
        yield dict(event_ticker="E2", title="All closed", markets=[dict(ticker="E2-A", status="closed")])


def test_list_is_shared_and_only_downloaded_when_old(tmp_path, monkeypatch):
    monkeypatch.setattr(markets, "FILE", tmp_path / "m.json")
    api = Api()
    a = markets.universe(api=api)
    assert a == markets.universe(api=api) and api.calls == 1
    assert [e["event"] for e in a] == ["E1"] and a[0]["markets"] == [dict(ticker="E1-A", name="Above 3", bid=.4, ask=.45, volume24=12.0, closes="x")]
    markets.FILE.write_text(json.dumps(dict(ts=time.time() - 9999, events=[])))
    assert markets.universe(api=api) == a and api.calls == 2


def test_a_damaged_file_is_downloaded_again(tmp_path, monkeypatch):
    monkeypatch.setattr(markets, "FILE", tmp_path / "m.json")
    markets.FILE.write_text("{")
    assert markets.universe(api=Api())


def test_search_prefers_rare_words_then_volume():
    es = [ev("A", "Will it rain in Austin"), ev("B", "Will it rain in Dallas", vol=5), ev("C", "Next Fed chair", ("Kevin Hassett", "Someone else")), ev("D", "Rain in Dallas", vol=50)]
    assert [e["event"] for e in markets.find("rain dallas", es)][:2] == ["D", "B"]
    assert markets.find("hassett", es)[0]["event"] == "C"
    assert markets.find("the of zzz", es) == []
