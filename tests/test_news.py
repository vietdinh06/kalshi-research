"""Offline: no network, torch or defusedxml needed."""
import json, sys, time
from types import SimpleNamespace
import pytest
from kalshiquant import news

NOW = 1_800_000_000


def item(name, sport=None, **k):
    it = news.team(sport, name) if sport else dict(name=name, group="Added by you", strong=[name], kind="user")
    return news.compiled(it | dict(markets=[], why="", pinned=False) | k)


def player(name, full="Kansas City Chiefs", shared=False):
    return news.compiled(dict(name=name, group="NFL", strong=[name, news.base(name)], kind="player", shared=shared, markets=[], why="", pinned=False,
                              **{"with": [full, news.nick(full)]}))


def college(n):
    return news.compiled(dict(name=n, group="College basketball", strong=[n], kind="college", markets=[], why="", pinned=False))


def coin(c):
    return news.compiled(news.coin(c) | dict(markets=[], why="", pinned=False))


def hit(it, title, about="web", summary=""):
    return bool(news.match([it], title, summary, about)[0])


@pytest.mark.parametrize("name,sport,title,about,want", [
    ("New York Giants", "NFL", "Giants QB Suffers Fractured Thumb", "NFL", True),
    ("New York Giants", "NFL", "New York Giants bench quarterback", "web", True),
    ("New York Giants", "NFL", "Tech giants cut jobs", "web", False),
    ("New York Giants", "NFL", "San Francisco Giants sign pitcher", "web", False),
    ("New York Giants", "NFL", "Tech Giants Face New Rules", "web", False),
    ("Philadelphia Eagles", "NFL", "Bald Eagles return to river", "web", False),
    ("Philadelphia Eagles", "NFL", "Crystal Palace Eagles win football match", "web", False),
    ("Philadelphia Eagles", "NFL", "Eagles quarterback limited in practice", "web", True),
    ("Arizona Cardinals", "NFL", "St. Louis Cardinals trade shortstop", "web", False),
    ("Arizona Cardinals", "NFL", "Cardinals gather in Rome to elect pope", "web", False),
    ("Arizona Cardinals", "NFL", "Cardinals Place Tackle On IR", "NFL", True),
    ("Buffalo Bills", "NFL", "Senate passes spending bills", "NFL", False),
    ("Buffalo Bills", "NFL", "How to cut medical Bills in 2027", "web", False),
    ("Buffalo Bills", "NFL", "Bills' Josh Allen questionable", "NFL", True),
    ("Winnipeg Jets", "NHL", "Jets Activate Nico Daws", "NHL", True),
    ("New York Jets", "NFL", "Jets Activate Nico Daws", "NHL", False),
    ("Atlanta Hawks", "NBA", "Blackhawks win again", "NBA", False),
    ("Miami Heat", "NBA", "Heat wave hits Miami", "web", False),
    ("Tennessee Titans", "NFL", "Tennessee DT Xavier Gilliam Declaring For 2027 Draft", "NFL", False),
])
def test_teams(name, sport, title, about, want):
    assert hit(item(name, sport), title, about) == want


def test_players():
    assert hit(player("Patrick Mahomes"), "Chiefs QB Patrick Mahomes out")
    assert hit(player("Patrick Mahomes"), "Injury report", "NFL", "Coach said Patrick Mahomes will play.")
    assert not hit(player("Patrick Mahomes"), "Patrick Mahomes Sr. pleads guilty")  # his father, no football context
    assert not hit(player("Mike Williams", shared=True), "Mike Williams signs", "NFL")  # several players have this name
    assert hit(player("Mike Williams", shared=True), "Chiefs sign Mike Williams", "NFL")
    assert hit(player("AJ Brown", "Philadelphia Eagles"), "Eagles' A.J. Brown out for Sunday", "NFL")
    assert not hit(player("Josh Allen"), "Josh Hines-Allen signs extension", "NFL")
    assert not hit(player("Will Smith"), "Will Smith slaps host at awards")


def test_college_and_coins():
    assert hit(college("Houston"), "No. 14 LSU stuns No. 1 Houston", "College basketball")
    assert not hit(college("Houston"), "Houston Christian wins opener", "College basketball")
    assert not hit(college("Michigan"), "Western Michigan and Michigan State fall", "College basketball")
    assert not hit(college("Houston"), "Houston police arrest two")
    assert not hit(college("Miami"), "Miami (Ohio) headline a marquee weekend", "College basketball")
    assert hit(coin("BTC"), "BTC slides below $47K", "finance") and hit(coin("BTC"), "Why bitcoin fell today")
    assert not hit(coin("BTC"), "Bitcoin Cash jumps 9%", "finance") and not hit(coin("BTC"), "BTC opens new Dhaka office")
    assert not hit(coin("ETH"), "ETH Zurich builds a robot") and hit(coin("ETH"), "ETH/BTC ratio hits low", "finance")
    assert not hit(coin("ETH"), "Together, whether or not", "finance")


@pytest.mark.parametrize("title,want", [
    ("Ravens QB Lamar Jackson Will Not Return This Season", "injury: out"),
    ("Bucs LB Josiah Trotter Suffers Torn ACL", "injury: out"),
    ("Dolphins To Shut Down QB Malik Willis", "injury: out"),
    ("Wolves’ Kuminga To Miss 3-4 Weeks With Shoulder Sprain", "injury: out"),
    ("Ivan Demidov To Return In A Month", "injury: out"),
    ("Drake Maye’s Return To Practice Will Not Happen This Week", "injury: out"),
    ("Wild Place Zach Bogosian On IR", "injury: out"),
    ("Mahomes ruled out for Sunday", "injury: out"),
    ("Panthers LG Damien Lewis “Week To Week” With Knee Sprain", "injury: doubtful"),
    ("Kelce listed as doubtful", "injury: doubtful"),
    ("Stephen Curry Day-To-Day With Right Knee Bone Bruise", "injury: questionable"),
    ("Kelce questionable for Saturday", "injury: questionable"),
    ("Kelce not expected to miss Sunday's game", "injury: returning"),
    ("Tests show Kelce won’t miss time", "injury: returning"),
    ("Damian Lillard Expected To Return On Tuesday", "injury: returning"),
    ("Hawks’ McCollum On Track To Return Tuesday", "injury: returning"),
    ("Jets Activate Nico Daws, Assign Domenic DiVincentiis", "injury: returning"),
    ("Chiefs not expected to activate Rice", "injury: out"),
    ("Bears RB Kyle Monangai Avoids Serious Knee Injury; NFL Could Discipline Packers LB", None),
    ("Giants QB J.J. McCarthy Suffers Fractured Thumb", "injury"),
    ("NFL suspends Packers linebacker for one game", "suspension"),
    ("Packers LB avoids suspension", None),
    ("Rice reinstated from suspension", "suspension: ended"),
    ("Broncos trade Jerry Jeudy to Browns", "trade"),
    ("Heat Have Interest In Pacers’ Aaron Nesmith", None),
    ("NBA trade deadline: five needs", None),
    ("Bulls could trade LaVine to Kings", None),
    ("Heavy snow expected in Buffalo for Sunday's game", "weather"),
    ("Hurricanes beat Lightning, Avalanche rout Thunder", None),
    ("Patriots rule out QB Drake Maye vs. Broncos, leave return open", "injury: out"),
    ("Reports: Giants QB J.J. McCarthy (thumb) out this week, may be done for season", "injury: out"),
    ("Giants quarterback has a broken right thumb, according to report", "injury"),
    ("Mahomes has not been ruled out for Sunday", "injury: questionable"),
    ("Coach won't rule out Kelce return", None),
    ("Bills vs. Dolphins Prediction, Odds, Spread, Injuries, Trends for NFL Week 17", None),
    ("Sharks send Igor Chernyshov, Quentin Musty to Barracuda", None),
    ("NFL to investigate whether Bengals covered up Joe Burrow's wrist injury", None),
    ("Lions WR Amon-Ra St. Brown active for MNF despite broken rib", "injury: returning"),
    ("Dolphins deciding whether to shut down quarterback Malik Willis", "injury: questionable"),
    ("NBA Analyst Floats Jaylen Brown Trade Ideas, Sending 76ers Star to Western Conference", None),
    ("Xavier Worthy won't practice for Chiefs on Tuesday with shoulder injury", "injury: questionable"),
    ("Injury Notes: McCollum, J. Smith, Mavericks, Hornets", None),
    ("Commanders To Sign WR Jauan Jennings", None),
    ("Eli Manning Snubbed By Hall Of Fame Voters", None),
    ("Chiefs sell out Saturday's game", None),
])
def test_events(title, want):
    assert news.event(title) == want


def test_old_pages_are_not_news():
    now = news.when("2026-12-29T18:00:00Z")
    assert news.stale("NFL 2024 free agency: Cousins to Falcons", "https://a.com/x", now)
    assert news.stale("Panthers hire coach", "https://a.com/2023/01/26/x", now)
    assert not news.stale("Bitcoin has worst year since 2022 in 2026", "https://a.com/2026/12/29/x", now)
    assert not news.stale("Titans 2027 mock draft", "https://a.com/sports/2026/12/x", now)


def test_untrusted_text():
    assert news.clean("<b>Hi</b><script>x()</script> &lt;img src=x onerror=1&gt;\u202e there", 50) == "Hi there"
    assert len(news.clean("word " * 500, 100)) <= 100
    for bad in ("javascript:alert(1)", "data:text/html,x", "https://user:pw@a.com/", "//a.com", "https://localhost/x", "https://a.com/\"x", None):
        assert news.link(bad) is None
    assert news.link("https://A.com/x?utm_source=rss&id=3#top") == "https://a.com/x?id=3"


class FakeHttp:
    def __init__(self, replies, addr="8.8.8.8"):
        self.replies, self.addr, self.urls = replies, addr, []

    def stream(self, method, url, headers):
        assert method == "GET"
        self.urls.append(url)
        code, head, body = self.replies.pop(0)
        r = SimpleNamespace(status_code=code, headers=head, extensions={"network_stream": SimpleNamespace(get_extra_info=lambda _: (self.addr, 443))}, iter_bytes=lambda: iter(body))

        class C:
            __enter__ = lambda s: r
            __exit__ = lambda s, *a: None
        return C()


def test_fetch_is_limited():
    ok = (200, {}, [b"ab", b"c"])
    assert news.fetch(FakeHttp([ok]), "https://a.com/f", ["a.com"])[2] == b"abc"
    assert news.fetch(FakeHttp([(301, {"location": "/g"}, []), ok]), "https://a.com/f", ["a.com"])[0] == 200
    for to in ("https://evil.com/", "http://a.com/", "https://127.0.0.1/", "https://a.com:8765/", "file:///etc/passwd"):
        with pytest.raises(news.Refused):
            news.fetch(FakeHttp([(302, {"location": to}, []), ok]), "https://a.com/f", ["a.com"])
    for addr in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "fd00::1"):
        with pytest.raises(news.Refused):
            news.fetch(FakeHttp([ok], addr), "https://a.com/f", ["a.com"])
    with pytest.raises(news.Refused):
        news.fetch(FakeHttp([(200, {}, [b"x" * 60] * 3)]), "https://a.com/f", ["a.com"], cap=100)


@pytest.fixture
def files(tmp_path, monkeypatch):
    for n in ("VIEW", "WATCH", "STORIES", "QUOTES", "HTTP", "COLLEGE"):
        monkeypatch.setattr(news, n, tmp_path / f"{n.lower()}.json")
    monkeypatch.setattr(news, "STATE", tmp_path)
    monkeypatch.setattr(news, "DATA", tmp_path)
    monkeypatch.setattr(news, "DIR", tmp_path)
    return tmp_path


def test_watchlist(files):
    news.save(news.VIEW, dict(items=[dict(name="Buffalo Bills"), dict(name="Josh Allen")]))
    news.watch_add("Taylor Swift", ["Swifties"])
    news.watch_remove("buffalo bills")
    assert news.watch_list() == [dict(name="Taylor Swift", aliases=["Swifties"], hidden=False), dict(name="Buffalo Bills", aliases=[], hidden=True)]
    news.watch_add("Buffalo Bills", [])
    assert [x["name"] for x in news.watch_list()] == ["Taylor Swift"]
    news.watch_add("giants")
    assert news.watch_list()[-1]["name"] == "New York Giants"
    news.watch_remove("New York Giants")
    news.watch_remove("Taylor Swift")
    assert news.watch_list() == []
    for bad in ("", "x", "a" * 61, "<b>hi</b>", "a\nb;c", "Jets", "to"):
        with pytest.raises(ValueError):
            news.watch_add(bad)
    with pytest.raises(ValueError):
        news.watch_add("Fed", ["x y"] * 11)
    with pytest.raises(ValueError):
        news.watch_remove("Nobody Here")
    for i in range(50):
        news.watch_add(f"Name {i}")
    with pytest.raises(ValueError):
        news.watch_add("One more")
    news.WATCH.write_text("{broken")
    assert news.watch_list() == []


ROWS = [dict(ticker="KXNFLGAME-27JAN02BUFMIA-BUF", title="Buffalo (BUF at MIA)", series="Game winner", bid=.6, ask=.62, kick_ts=NOW + 9000),
        dict(ticker="KXNFLGAME-27JAN02BUFMIA-MIA", title="Miami (BUF at MIA)", series="Game winner", bid=.38, ask=.4, kick_ts=NOW + 9000),
        dict(ticker="KXNFLRECYDS-27JAN02WASJAC-JACPWASHINGTON11-30", title="Parker Washington: 30+ (WAS at JAX)", series="Receiving yards", bid=.8, ask=.84, kick_ts=NOW + 9000),
        dict(ticker="KXNFLRECYDS-27JAN02WASJAC-JACPWASHINGTON11-50", title="Parker Washington: 50+ (WAS at JAX)", series="Receiving yards", bid=.48, ask=.5, kick_ts=NOW + 9000),
        dict(ticker="KXNFLGAME-26DEC20KCLAC-KC", title="Kansas City (KC at LAC)", series="Game winner", bid=.6, ask=.62, kick_ts=NOW - 90000)]


def test_watchlist_follows_the_markets():
    a = {x["name"]: x for x in news.nfl_items(ROWS, NOW, set())}
    assert set(a) == {"Buffalo Bills", "Miami Dolphins", "Parker Washington"}  # the finished game is gone
    assert a["Parker Washington"]["with"][0] == "Jacksonville Jaguars" and a["Parker Washington"]["markets"][0].endswith("-50")
    assert news.nfl_items(ROWS, NOW + 90000, set()) == []
    rec = [dict(ticker="KXNBAGAME-27JAN02CLECHA-CLE", start=NOW + 60, volume=5), dict(ticker="KXNCAAMBGAME-27JAN02COLGLAF-LAF", start=NOW + 60, volume=5),
           dict(ticker="KXNHLGAME-27JAN02PHILA-LA", start=NOW - 90000, volume=5), dict(ticker="KXNBATOTAL-27JAN02CLECHA-200", start=NOW, volume=1)]
    g, unknown = news.game_items(rec, NOW, {})
    assert [x["name"] for x in g] == ["Cleveland Cavaliers"] and unknown == 1
    sim = dict(accounts=dict(nfl=dict(open=[dict(ticker="KXNFLSPREAD-27JAN02BUFMIA-MIA7")]), crypto=dict(open=[dict(ticker="KXBTC15M-X-15")])))
    b = {x["name"]: x["why"] for x in news.paper_bets(news.nfl_items(ROWS, NOW, set()), sim)}
    assert b["Miami Dolphins"] == b["Bitcoin"] == "open paper bet" != b["Buffalo Bills"]


def test_cap_and_hidden():
    auto = [dict(name=f"P{i}", group="NFL", strong=[f"P{i}"], kind="player", start=NOW + i, volume=1, markets=[], why="") for i in range(200)]
    items, left = news.choose(auto, dict(add=[dict(name="P199", aliases=[])], hidden=["P0"]))
    names = [x["name"] for x in items]
    assert names[:2] == ["P199", "P1"] and len(names) == news.AUTO_CAP + 1 and "Left out: 78 names" in left


def art(title, ago_h, about="finance", score=None, **k):
    raw = news.story(dict(title=title, link=f"https://a.com/{abs(hash(title + str(ago_h)))}", date=""), "S", about, NOW)
    raw |= dict(ts=NOW - ago_h * 3600, score=score, items=[], kind="finance" if about == "finance" else "sports") | k
    return raw


def test_view_and_signals():
    s = [art(f"Bitcoin story {i}", 2, score=.6) for i in range(5)] + [art(f"Bitcoin tale {i}", 30, score=-.6) for i in range(5)]
    v = news.view(s + [art("Bitcoin again", 1, score=.9, same="x")], [coin("BTC"), coin("ETH")], NOW, [], ["note"], {})
    b, e = v["items"]
    assert (b["signal"], b["score"], b["delta"], b["articles_24h"]) == ("more positive", .6, 1.2, 5)
    assert e["signal"] == "too little news" and e["score"] is None and e["delta"] is None and e["latest"] is None
    assert v["feed"][0]["label"] == "positive" and len(v["feed"]) == 10
    json.dumps(v, allow_nan=False)
    assert news.trend([(NOW - 9, .1)] * 4 + [(NOW - news.DAY - 9, 0)] * 9, NOW, news.DAY, 5)["signal"] == "too little news"
    assert news.trend([(NOW - 9, .1)] * 5 + [(NOW - news.DAY - 9, 0)] * 9, NOW, news.DAY, 5)["signal"] == "steady"


def test_sports_scores_use_rules_only():
    out = "Bills QB Josh Allen ruled out for Sunday"
    v = news.view([art(out, 1, "NFL"), art("Bills, Dolphins both have starters ruled out", 1, "NFL")], [item("Buffalo Bills", "NFL")], NOW, [], [], {})
    assert v["items"][0]["score"] == -1 and v["feed"][-1]["score"] is None and v["feed"][-1]["label"] == "injury: out"
    v = news.view([art("Bills beat Dolphins as starter ruled out", 1, "NFL")], [item("Buffalo Bills", "NFL"), item("Miami Dolphins", "NFL")], NOW, [], [], {})
    assert all(x["score"] is None for x in v["items"])  # unclear whose player it is


def test_same_story():
    a = lambda t: dict(title=t, event=news.event(t))
    assert news.same_story(a("Commanders To Sign WR Jauan Jennings"), a("Commanders Officially Sign WR Jauan Jennings"))
    assert not news.same_story(a("Kelce will play Sunday against Broncos"), a("Kelce will not play Sunday against Broncos"))
    assert not news.same_story(a("Bitcoin price drops to $47,000 today"), a("Bitcoin price drops to $45,000 today"))


def test_failing_source_backs_off_and_recovers(files, monkeypatch):
    monkeypatch.setattr(news, "client", lambda: None)
    r = news.Reader()

    def boom(s):
        raise OSError("down")
    for i in range(12):
        r.state.get("S", {}).pop("next", None)
        assert r.guarded("S", 300, NOW, False, boom) == []
    assert r.state["S"]["next"] == NOW + 7200
    assert r.guarded("S", 300, NOW + 60, True, lambda s: [1]) == []  # still waiting
    assert r.guarded("S", 300, NOW + 7300, False, lambda s: [1]) == [1] and "fails" not in r.state["S"]
    r.state["T"] = {"wait": 9000}
    r.guarded("T", 300, NOW, False, boom)
    assert r.state["T"]["next"] == NOW + 9000  # what the site asked for


def test_no_model_means_no_score(files, monkeypatch):
    monkeypatch.setattr(news, "client", lambda: None)
    monkeypatch.setattr(news, "NLP", files / "missing")
    monkeypatch.setattr(news, "checked", [True])
    r = news.Reader()
    a = art("Bitcoin falls", 1)
    r.score([a])
    assert a["score"] is None
    r.stories, r.items = [a], [coin("BTC")]
    r.publish()
    v = json.loads(news.VIEW.read_text())
    assert "Crypto sentiment is off" in v["headline"] and v["feed"][0]["label"] is None


def test_quotes_are_logged_at_the_planned_times(files, monkeypatch):
    p, asked = news.Prices(), []

    class Api:
        def get(self, path, **k):
            asked.append(k)
            return dict(markets=[dict(ticker=t, yes_bid_dollars="0.40", yes_ask_dollars="0.42", status="active") for t in k["tickers"].split(",") if t != "GONE"])
    p.api = Api()
    t0 = time.time()
    p.add("s1", t0, ["A", "GONE"])
    for m in (0, 1, 5, 6, 15, 60, 90):
        p.step(t0 + 60 * m)
    q = [json.loads(x) for x in news.QUOTES.read_text().splitlines()]
    assert [x["after"] for x in q if x["ticker"] == "A"] == [0, 5, 15, 60] and len(asked) == 4 and not p.jobs
    assert q[0]["bid"] == .4 and next(x for x in q if x["ticker"] == "GONE")["bid"] is None


def test_kalshi_budget():
    lim = news.Prices().kalshi().lim
    for _ in range(100):
        lim.ok()
    assert lim.rate <= .3
    lim.limited()
    assert lim.rate <= .3


def test_website_does_not_need_the_scorer():
    assert "torch" not in sys.modules and "defusedxml" not in sys.modules


def test_quotes_carry_on_after_a_restart(files, monkeypatch):
    monkeypatch.setattr(news, "client", lambda: None)
    t = time.time() - 600
    news.append(news.STORIES, [dict(id="s1", title="x", summary="", ts=t, seen=t, score=None, tickers=["A"]), dict(id="old", title="y", summary="", ts=t - 9e3, seen=t - 9e3, score=None, tickers=["B"])])
    news.append(news.QUOTES, [dict(id="s1", ticker="A", after=a) for a in (0, 5)] + [dict(id="old", ticker="B", after=0)])
    r = news.Reader()
    assert [(j["id"], j["h"], j["tickers"]) for j in r.prices.jobs] == [("s1", 2, ["A"])] and r.logged == 2


def test_winner_contract_is_always_logged():
    assert news.linked(["KXNFLSPREAD-X-A3", "KXNFLSPREAD-X-A4", "KXNFLTOTAL-X-40", "KXNFLREC-X-1", "KXNFLGAME-X-A"])[0] == "KXNFLGAME-X-A"
