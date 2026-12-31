"""The wide news reader: which headline belongs to which event, the price log, and a rule that never looks ahead."""
import json, random, time
import pytest
from kalshiquant import news, news_wide as w

NOW = 1_798_600_000  # late December 2026


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def ev(series, title, names, category="Politics", volume=1000, days=60, bid=.4, ask=.42):
    return dict(event=f"{series}-X", series=series, category=category, title=title, sub="", volume24=volume,
                markets=[dict(ticker=f"{series}-X-{i}", name=n, bid=bid, ask=ask, volume24=volume, closes=iso(NOW + days * 86400)) for i, n in enumerate(names)])


EVENTS = [
    ev("KXFEDDECISION", "Fed decision in Jan 2027?", ["Hike 25bps", "Hold"], "Economics"),
    ev("KXPRESNOMD", "2028 Democratic presidential nominee", ["Ro Khanna", "Gavin Newsom", "Future"], "Elections"),
    ev("KXPRESMD", "Maryland Democratic presidential primary winner?", ["Ro Khanna", "Wes Moore"], "Elections", 500),
    ev("KXBRENTHIT", "Will Brent crude oil hit $84 before $91?", ["$84 first"], "Commodities"),
    ev("KXHOUSEIMPEACH", "Will the House impeach Trump?", ["Before 2028"]),
    ev("KXACQ", "Which companies will be acquired before 2028?", ["OpenAI", "PayPal"], "Financials"),
    ev("KXLEAVE", "Which world leaders will leave office before 2028?", ["Donald Trump", "Andy Burnham"]),
    ev("KXEPLGAME", "Everton vs Aston Villa", ["Everton", "Aston Villa", "Tie"], "Sports", days=5),
    ev("KXGOVTSHUTDOWN", "Government shutdown on Mar 20, 2027?", ["Yes"]),
    ev("KXBTCY", "Bitcoin price at the end of 2026", ["Above 50,000"], "Crypto"),
    ev("KXMEASLES", "Measles cases in 2026?", ["Above 11000"], "Science and Technology"),
    ev("KXQUIET", "Will Elizabeth Holmes be pardoned?", ["Yes"], volume=1),
    ev("KXBTC15M", "BTC 15 min target", ["Up"], "Crypto"),
]


@pytest.fixture(scope="module")
def m():
    return w.Matcher(EVENTS, NOW)


@pytest.mark.parametrize("title,series", [
    ("Dollar slips in thin trading as Fed minutes loom", "KXFEDDECISION"),
    ("Rep. Ro Khanna to court Black voters as he mulls likely presidential bid", "KXPRESNOMD"),
    ("Brent crude may fall up to 30 pc to $63 in near term: Report", "KXBRENTHIT"),
    ("Rep. Green files articles to impeach Trump over Cuba strikes", "KXHOUSEIMPEACH"),
    ("Stripe in talks to buy PayPal for $60 billion, sources say", "KXACQ"),
    ("Andy Burnham resigns after losing confidence vote in Commons", "KXLEAVE"),
    ("Everton vs Aston Villa preview: team news and predicted lineups", "KXEPLGAME"),
    ("Senate leaves town with government shutdown looming in March", "KXGOVTSHUTDOWN"),
    ("Bitcoin Recovers Above $48,000 After Wednesday's Drop", "KXBTCY"),
    ("CDC reports nearly 10,000 US measles cases across 45 states", "KXMEASLES"),
])
def test_a_headline_finds_its_market(m, title, series):
    assert m.find(title, NOW) and m.find(title, NOW)[0][0]["series"] == series


@pytest.mark.parametrize("title", [
    "Brent Cross flyover closure, lane restrictions to April",
    "Oracle borrowing up to $16B to buy OpenAI's Jalapeno chips: report",
    "Oracle reportedly borrowing up to $15.7B to buy OpenAI chips",
    "Rep. Green to file articles against Donald Trump again before leaving office",
    "Everton and Aston Villa plot move to sign young midfielder Delgado",
    "Chicago budget talks aim to prevent government shutdown this week",
    "New NC laws include Bitcoin ATM protections and Medicaid work requirements",
    "Local measles outbreak in Switzerland a burden on health system, cases rise",
    "There's no longer a single most likely Future for the 2028 energy race",
    "Elizabeth Holmes pardon is coming in 2027, lawyer claims in interview",
    "AI model's predictions for 2027 include a government shutdown and more",
    "Live updates on August Fed rate decision and what the Fed said for August",
    "Bitcoin price",
    "",
])
def test_ordinary_words_and_other_stories_are_left_out(m, title):
    assert m.find(title, NOW) == []


def test_a_state_market_needs_its_state(m):
    got = [e["series"] for e, _ in m.find("Ro Khanna eyes a White House bid in crowded field", NOW)]
    assert "KXPRESNOMD" in got and "KXPRESMD" not in got


def test_new_is_part_of_a_state_name():
    assert w.proper("New Mexico gas price tomorrow") == ["New Mexico"]
    g = w.Matcher([ev("KXAAAGASCDNM", "New Mexico gas price tomorrow", ["Large decrease", "Increase"], "Economics")], NOW)
    assert g.find("Drivers in New Mexico see gas prices fall before the holiday", NOW)
    assert not g.find("Mexico gas tax rises Jan. 1: what drivers will pay", NOW)


def test_the_named_contract_is_followed(m):
    assert m.find("Gavin Newsom's 2028 White House chances as he leaves office", NOW)[0][1] == "KXPRESNOMD-X-1"


def test_a_site_name_at_the_end_is_not_part_of_the_headline():
    assert w.headline("Cuba strikes show divide among candidates – NBC4 Washington") == "Cuba strikes show divide among candidates"


def test_no_contract_without_a_two_sided_price_or_close_to_its_end():
    e = ev("KXGOVTSHUTDOWN", "Government shutdown?", ["Yes"])
    t = "Senate leaves town with government shutdown looming in March"
    assert w.Matcher([e], NOW).find(t, NOW)
    e["markets"][0]["bid"] = 0
    assert not w.Matcher([e], NOW).find(t, NOW)
    assert not w.Matcher([ev("KXGOVTSHUTDOWN", "Government shutdown?", ["Yes"], days=.05)], NOW).find(t, NOW)


# ---------- the rule ----------
def story(sid="s", event="E", series="S", seen=NOW, **k):
    return dict(id=sid, seen=seen, ts=seen - 60, live=True, links=[dict(event=event, series=series, ticker="T", closes=seen + 40 * 86400)]) | k


def q(after, bid, ask, sid="s", seen=NOW, **k):
    at = seen + 60 * after if after > 0 else seen
    return dict(id=sid, ticker="T", after=after, ts=at + 2, late=False, bid=bid, ask=ask, bid_size=500., ask_size=40., status="active", result=None) | (dict(end=seen - 3600) if after < 0 else {}) | k


def path(*mids, sid="s", seen=NOW):
    return [q(a, round(x - .01, 4), round(x + .01, 4), sid, seen) for a, x in zip((-60, 0, 5, 15, 60, 1440), mids)]


AT = NOW + 15 * 60 + 2


def test_the_rule_follows_a_move_and_pays_offer_bid_and_both_fees():
    rows = path(.40, .43, .45, .46, .5, .52)
    t = w.decide(story(), rows, AT)
    assert (t["side"], t["price"], t["qty"]) == ("yes", .47, 40)  # only 40 were on offer
    assert w.finish(t, rows)[0] == pytest.approx(40 * (.51 - .47) - w.fee(.47, 40) - w.fee(.51, 40))
    t = w.decide(story(), path(.40, .38, .36, .36, .3, .3), AT)
    assert (t["side"], t["price"], t["qty"]) == ("no", .65, 100)
    assert w.finish(t, path(.40, .38, .36, .36, .3, .3))[0] == pytest.approx(100 * (.69 - .65) - w.fee(.65, 100) - w.fee(.69, 100))


def test_settlement_counts_when_it_comes_first_and_an_open_trade_has_no_profit():
    rows = path(.40, .43, .45, .46, .5)
    t = w.decide(story(), rows, AT)
    assert w.finish(t, rows) == (None, None)
    assert w.finish(t, rows + [q(1440, 0, 1, status="finalized", result="no")])[0] == pytest.approx(-40 * .47 - t["fee"])
    assert w.finish(t, rows + [q(1440, 0, 1, status="finalized", result="scalar", settled=.6)])[0] == pytest.approx(40 * (.6 - .47) - t["fee"])


def test_the_series_own_fee_is_used():
    rows, a = path(.40, .43, .45, .46, .5, .52), story()
    a["links"][0]["mult"] = 0.
    t = w.decide(a, rows, AT)
    assert t["fee"] == 0 and w.finish(t, rows)[0] == pytest.approx(40 * .04)


@pytest.mark.parametrize("change", [
    dict(live=False), dict(same="other"), dict(links=[]), dict(links=[dict(event="E", series="S", ticker="T", closes=NOW + 3600)])])
def test_stories_the_rule_leaves_alone(change):
    assert w.decide(story(**change), path(.40, .43, .45, .46), AT) is None


def test_prices_the_rule_leaves_alone():
    good = path(.40, .43, .45, .46)
    assert w.decide(story(), good, AT)
    assert w.decide(story(), path(.40, .43, .42, .46), AT) is None  # the 15-minute quote never decides
    for i, k in [(3, dict(ask=.60)), (3, dict(late=True)), (3, dict(status="closed")), (3, dict(ask_size=0)), (3, dict(bid=None)), (2, dict(late=True)), (0, dict(bid=None)), (0, dict(end=NOW - 60))]:
        assert w.decide(story(), [r | k if j == i else r for j, r in enumerate(good)], AT) is None, (i, k)


def noise(seed):
    r, rows, stories = random.Random(seed), [], []
    for i in range(60):
        seen, sid = NOW + i * 5000, f"s{i}"
        stories.append(story(sid, f"E{i % 25}", f"S{i % 9}", seen))
        x, mids = r.uniform(.2, .8), []
        for _ in range(6):
            x = min(.93, max(.07, x + r.gauss(0, .03)))
            mids.append(round(x, 2))
        rows += path(*mids, sid=sid, seen=seen)
    return stories, rows


def look_ahead_changes(decide):
    """How many decisions change when every story and price after the decision time is replaced with nonsense."""
    changed = 0
    for seed in range(5):
        stories, rows = noise(seed)
        for a in stories:
            at = a["seen"] + 15 * 60 + 2
            spoiled = [x if x["ts"] <= at else x | dict(bid=.01, ask=.99, status="closed", result="no") for x in rows]
            changed += decide(a, rows, at) != decide(a, spoiled, at)
            assert w.decide(a, rows, a["seen"] + 14 * 60) is None  # not decided before its last quote
            assert w.decide(a, rows, a["seen"] - 1) is None
    return changed


def test_no_story_or_price_from_after_the_decision_is_used():
    assert sum(w.decide(a, rows, a["seen"] + 902) is not None for s in range(5) for stories, rows in [noise(s)] for a in stories) > 50
    assert look_ahead_changes(w.decide) == 0


def test_that_check_catches_a_planted_leak():
    def leaky(a, rows, at):
        t = w.decide(a, rows, at)
        later = [x for x in rows if x["id"] == a["id"] and x["after"] == 60]
        return t if t and later and later[0]["bid"] > .3 else None
    assert look_ahead_changes(leaky) > 0


def test_later_stories_never_change_an_earlier_trade():
    stories, rows = noise(3)
    whole = w.trades(stories, rows)
    cut = NOW + 30 * 5000
    part = w.trades([a for a in stories if a["seen"] < cut], [x for x in rows if x["ts"] < cut])
    key = lambda ts: [(t["id"], t["side"], t["price"], t["qty"]) for t in ts if t["ts"] < cut]
    assert key(part) == key(whole) and len(key(part)) > 3


def test_one_trade_per_event_in_seven_days():
    out, rows = [], []
    for i, d in enumerate((0, 1, 6, 8)):
        out.append(story(f"s{i}", seen=NOW + d * 86400))
        rows += path(.40, .43, .45, .46, .5, .5, sid=f"s{i}", seen=NOW + d * 86400)
    assert [t["id"] for t in w.trades(out, rows)] == ["s0", "s3"]


LATER = NOW + 3 * 86400


def results(n, series, profit):
    return [dict(series=f"S{i % series}", profit=profit(i), qty=100, price=.5, fee=1.75, ts=NOW, closed=NOW + 86400 + i) for i in range(n)]


def test_the_result_is_not_shown_before_its_time():
    early = w.judge(results(199, 60, lambda i: 9.), LATER)
    assert early["ready"] is False and not {"roi", "low", "passed"} & set(early)
    assert w.judge(results(500, 39, lambda i: 9.), LATER)["ready"] is False
    assert w.judge(results(99, 60, lambda i: 9.), w.END)["passed"] is False


def test_the_single_look():
    r = random.Random(1)
    assert w.judge(results(200, 50, lambda i: 5 + r.gauss(0, 5)), LATER, 2000)["passed"] is True
    assert w.judge(results(200, 50, lambda i: r.gauss(0, 15)), LATER, 2000)["passed"] is False
    # one lucky series cannot carry it, and a trade that never got an exit is a loss
    assert w.judge(results(200, 50, lambda i: 400. if i % 50 == 0 else -1.), LATER, 2000)["passed"] is False
    stuck = results(200, 50, lambda i: 1.) + [dict(series="S1", profit=None, qty=100, price=.5, fee=1.75, ts=NOW - 5 * 86400, closed=None)] * 50
    assert w.judge(stuck, LATER, 2000)["roi"] < 0


def test_running_it_late_or_twice_gives_the_same_answer(tmp_path, monkeypatch):
    r = random.Random(2)
    first = results(200, 50, lambda i: r.gauss(1, 5))
    more = [x | dict(profit=40., ts=x["ts"] + 9 * 86400, closed=x["closed"] + 9 * 86400) for x in results(300, 50, lambda i: 0)]
    assert w.judge(first, LATER, 500) == w.judge(first + more, w.END + 86400, 500)
    after_end = [x | dict(ts=w.END + 60, closed=w.END + 90000) for x in results(300, 50, lambda i: 9.)]
    assert w.judge(after_end, w.END + 10 * 86400)["finished"] == 0
    for n in ("STORIES", "QUOTES", "RESULT"):
        monkeypatch.setattr(w, n, tmp_path / n)
    assert w.look()["ready"] is False and not w.RESULT.exists()
    monkeypatch.setattr(w, "trades", lambda *a: first)
    monkeypatch.setattr(w.time, "time", lambda: LATER)
    a = w.look()
    monkeypatch.setattr(w, "trades", lambda *a: first + more)
    assert a["ready"] and w.look() == a
    w.RESULT.unlink()
    w.STORIES.write_text("".join(json.dumps(dict(priced=True, seen=NOW, code=c)) + "\n" for c in "xy"))
    monkeypatch.setattr(w, "trades", lambda *a: results(200, 50, lambda i: 5.))
    assert w.look()["low"] > 0 and w.look()["passed"] is False  # the rules changed on the way


# ---------- the price log ----------
class Api:
    def __init__(self, **k):
        self.calls, self.k = [], dict(status="active", result="") | k

    def get(self, path, **p):
        self.calls.append((path, p))
        if "candle" in path:
            return dict(markets=[dict(market_ticker=t, candlesticks=[dict(end_period_ts=p["end_ts"] + d, yes_bid=dict(close_dollars=b), yes_ask=dict(close_dollars="0.9000")) for d, b in ((-600, "0.3000"), (0, "0.4000"), (60, "0.8000"))])
                                 for t in p["market_tickers"].split(",")])
        return dict(markets=[dict(ticker=t, yes_bid_dollars="0.4", yes_ask_dollars="0.5", yes_bid_size_fp="7.00", yes_ask_size_fp="9.00") | self.k for t in p["tickers"].split(",")])


@pytest.fixture
def prices(tmp_path, monkeypatch):
    for n in ("STORIES", "QUOTES", "SOURCE_STATE"):
        monkeypatch.setattr(w, n, tmp_path / n.lower())
    monkeypatch.setattr(w, "VIEW", tmp_path / "view.json")
    p = w.Prices()
    p.api = Api()
    return p


def test_quotes_are_logged_on_time_and_the_hour_before_comes_from_finished_candles(prices, monkeypatch):
    now = [NOW]
    monkeypatch.setattr(w.time, "time", lambda: now[0])
    prices.add("s", NOW, ["A", "B"])
    for m in w.AFTER:
        now[0] = NOW + 60 * m - 1
        prices.step(now[0]) if m else None
        now[0] = NOW + 60 * m + (200 if m == 60 else 1)
        prices.step(now[0])
    rows = list(news.read_lines(w.QUOTES))
    assert [(r["after"], r["late"]) for r in rows if r["ticker"] == "A" and r["after"] >= 0] == [(0, False), (5, False), (15, False), (60, True), (1440, False)]
    before = [r for r in rows if r["after"] == w.BEFORE]
    assert len(before) == 2 and all(r["bid"] == .4 and r["end"] == NOW - 3600 for r in before)
    assert (rows[0]["bid_size"], rows[0]["ask_size"]) == (7, 9) and not prices.jobs


def test_an_old_or_failing_story_does_not_block_the_others(prices, monkeypatch):
    monkeypatch.setattr(w.time, "time", lambda: NOW)
    prices.jobs = [dict(id=i, seen=NOW - ago, tickers=[i.upper()], h=1, before=False) for i, ago in (("old", 72000), ("bad", 60), ("new", 30))]
    get = prices.api.get

    def limited(path, **p):
        if "candle" in path and ("BAD" in p["market_tickers"] or p["end_ts"] - p["start_ts"] > 21600):
            raise RuntimeError("HTTP 400")
        return get(path, **p)
    prices.api.get = limited
    for _ in range(2):
        prices.step(NOW)  # the old story's overdue quotes go first
    with pytest.raises(RuntimeError):
        prices.step(NOW)
    assert {r["id"] for r in news.read_lines(w.QUOTES) if r["after"] == w.BEFORE} == {"new"}
    assert {j["id"]: j["before"] for j in prices.jobs} == {"old": True, "bad": False, "new": True}


def test_a_due_quote_goes_before_more_candles(prices, monkeypatch):
    now = [NOW]
    monkeypatch.setattr(w.time, "time", lambda: now[0])
    prices.jobs = [dict(id="wait", seen=NOW - 295, tickers=["A"], h=1, before=True)] + [dict(id=f"n{i}", seen=NOW, tickers=["A"], h=1, before=False) for i in range(60)]
    get = prices.api.get

    def slow(path, **p):
        now[0] += 3.4
        return get(path, **p)
    prices.api.get = slow
    for _ in range(3):
        prices.step(now[0])
    row = next(r for r in news.read_lines(w.QUOTES) if r["id"] == "wait")
    assert not row["late"] and row["ts"] - row["due"] < 10


def test_a_failed_minute_keeps_what_was_found(reader, monkeypatch):
    import gzip
    line = json.dumps(dict(title="Rep. Green files articles to impeach Trump over Cuba strikes", url="https://example.com/a", lang="en", date="")).encode()
    replies = [(200, {}, gzip.compress(line)), (200, {}, b"damaged"), (503, {}, b"")]
    monkeypatch.setattr(news, "fetch", lambda *a, **k: replies.pop(0))
    reader.refresh()
    now = time.time()
    s = dict(minute=int(now // 60) - 8)
    assert len(reader.web(now)(s)) == 1 and s["minute"] == int(now // 60) - 6


def test_a_closed_contract_is_asked_again_until_it_has_a_result(prices, monkeypatch):
    now = [NOW + 86400 + 5]
    monkeypatch.setattr(w.time, "time", lambda: now[0])
    prices.jobs = [dict(id="s", seen=NOW, tickers=["A"], h=len(w.AFTER) - 1, before=True)]
    prices.api = Api(status="closed")
    prices.step(now[0])
    assert prices.jobs and not w.QUOTES.read_text()
    now[0] += 60
    prices.step(now[0])
    assert len(prices.api.calls) == 1  # once an hour
    now[0] += 3600
    prices.api = Api(status="finalized", result="yes")
    prices.step(now[0])
    assert not prices.jobs and json.loads(w.QUOTES.read_text())["result"] == "yes"


def test_a_restart_carries_on_where_the_log_stopped():
    a = dict(id="s", seen=NOW, priced=True, links=[dict(ticker="A"), dict(ticker="B")])
    rows = [dict(id="s", ticker=t, after=h) for h in (-60, 0, 5) for t in "AB"]
    j = w.unfinished([a, a | dict(id="old", seen=NOW - 90 * 86400), a | dict(id="no", priced=False)], rows, NOW + 700)
    assert j == [dict(id="s", seen=NOW, tickers=["A", "B"], h=2, before=True)]


def test_kalshi_is_asked_at_most_three_times_in_ten_seconds():
    lim = w.Prices().kalshi().lim
    assert lim.hi <= .3 and lim.rate <= .3
    for _ in range(50):
        lim.ok()
    assert lim.rate <= .3


# ---------- the reader ----------
@pytest.fixture
def reader(prices, monkeypatch):
    monkeypatch.setattr(w.markets, "universe", lambda *a, **k: dict(ts=NOW, events=EVENTS))
    monkeypatch.setattr(w, "feeds", lambda: ([], None, ["The feed list could not be loaded (ImportError)."]))
    monkeypatch.setattr(w, "Matcher", lambda events, now, M=w.Matcher: M(events, NOW))
    r = w.Reader()
    r.prices.api = Api()
    return r


def post(t, i, ago=30):
    return dict(title=t, link=f"https://example.com/{i}", summary="", date=iso(time.time() - ago), source="Some Agency", about="Politics")


def test_posts_become_linked_stories_once_and_only_fresh_ones_are_priced(reader, monkeypatch):
    monkeypatch.setattr(reader, "web", lambda now: lambda s: [])
    a, b = "Rep. Green files articles to impeach Trump over Cuba strikes", "Dollar slips in thin trading as Fed minutes loom"
    batches = [[post("Quiet day, nothing at all to report here", 0)], [post(a, 1), post(a, 2), post(b, 3, 9 * 3600), post("Lunch was very good today, thank you all", 4)], [post(a, 1)]]
    reader.posts = lambda state, now, http: batches.pop(0)
    reader.cycle(force=True)
    new = reader.cycle(force=True)
    assert [(x["priced"], x.get("same") == new[0]["id"]) for x in new] == [(True, False), (False, True), (False, False)]
    assert reader.cycle(force=True) == [] and len(list(news.read_lines(w.STORIES))) == 3
    v = json.loads(w.VIEW.read_text())
    assert v["by_category"] == {"Politics": 1, "Economics": 1} and v["test"]["logged"] == 1 and v["notes"]
    assert not {"bid", "ask", "profit", "move"} & set(json.dumps(v).replace('"', " ").split())  # no prices on the page


def test_the_first_read_of_a_source_is_not_live(reader, monkeypatch):
    monkeypatch.setattr(reader, "web", lambda now: lambda s: [])
    reader.posts = lambda state, now, http: [post("Rep. Green files articles to impeach Trump over Cuba strikes", 1)]
    assert [x["priced"] for x in reader.cycle(force=True)] == [False]


def test_a_broken_posts_reader_or_feed_list_does_not_stop_the_rest(reader, monkeypatch):
    def bad(*a):
        raise RuntimeError("boom")
    reader.posts = bad
    monkeypatch.setattr(reader, "web", lambda now: lambda s: [])
    assert reader.cycle(force=True) == []
    v = json.loads(w.VIEW.read_text())
    assert [s["ok"] for s in v["sources"]] == [False, True] and "Posts" in v["notes"][-1]


def test_missing_modules_are_reported_not_fatal(monkeypatch):
    import sys
    for n in ("news_sources", "news_posts"):
        monkeypatch.setitem(sys.modules, f"kalshiquant.{n}", None)
    sources, posts, notes = w.feeds()
    assert sources == [] and posts is None and len(notes) == 2


def test_the_disk_limit(prices, monkeypatch, tmp_path):
    monkeypatch.setattr(w, "DIR", tmp_path)
    monkeypatch.setattr(w, "DATA", tmp_path)
    monkeypatch.setattr(w, "MIN_FREE", 0)
    assert not w.full()
    (tmp_path / "x.jsonl").write_text("x" * 100)
    monkeypatch.setattr(w, "MAX_LOGS", 50)
    assert w.full()


def test_its_files_are_its_own_and_nothing_else_reads_them():
    assert w.DIR != news.DIR and w.VIEW != news.VIEW and w.PID != news.PID
    root = news.ROOT / "kalshiquant"
    for f in ("verdict.py", "desks.py", "scan.py", "sim.py", "crypto_live.py", "news.py"):
        if (root / f).exists():
            assert "news_wide" not in (root / f).read_text(), f
