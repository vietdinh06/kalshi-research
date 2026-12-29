import math, pytest
from kalshiquant.consistency import HI, LO, best_size, cost, cover, evaluate, legs, pack, strip_strike, tier

END = "2027-01-02T00:00:00Z"


def mk(t, yb, ya, r1="", r2="same", size=100, sub="", **k):
    return dict(ticker=t, status="active", yes_bid_dollars=str(yb), yes_ask_dollars=str(ya), yes_bid_size_fp=str(size), yes_ask_size_fp=str(size), rules_primary=r1,
                rules_secondary=r2, close_time=END, latest_expiration_time=END, open_time="2026-12-01T00:00:00Z", yes_sub_title=sub, **k)


def ev(ms, series="KXT", t="E", title="Thing", me=False, src="Src"):
    return dict(event_ticker=t, series_ticker=series, title=title, mutually_exclusive=me, settlement_sources=[dict(name=src)], markets=ms)


def above(t, k, yb, ya, r2="same", **kw):
    return mk(t, yb, ya, f"If the value is above {k} on Jan 2, 2027, then the market resolves to Yes.", r2, strike_type="greater", floor_strike=k, **kw)


def group(events, kind):
    g = {}
    for e in events:
        for k, l in legs(e, {}):
            if k[0] == kind:
                g.setdefault(k, []).append(l)
    return g


def names(r):
    return {(l.ticker, s) for l, s in r[1]}


def test_fee_rounds_up_on_every_leg_and_level():
    assert cost([(.5, 1)], 1, 1) == pytest.approx(.52)
    assert cost([(.5, 1), (.6, 5)], 2, 1) == pytest.approx(.52 + .62)
    assert cost([(.5, 1)], 2, 1) is None
    # three legs at 33c look like a 1c profit; one set loses after three rounded fees
    net, n, c = best_size([[(.33, 1)]] * 3, [1, 1, 1], 1)
    assert n == 1 and net == pytest.approx(1 - 3 * (.33 + .02))
    assert best_size([[(.4, 10)], [(.4, 3.7)]], [0, 0], 1)[1] == 3      # thinnest leg, whole sets
    assert best_size([[(.4, 5), (.9, 50)], [(.4, 50)]], [0, 0], 1) == (1.0, 5, 4.0)   # stops where deeper levels lose


def test_nested_strikes():
    ls, = group([ev([above("a50", 50, .40, .42), above("a60", 60, .50, .52)])], "line").values()
    edge, picks = cover(ls)
    assert names((edge, picks)) == {("a50", "yes"), ("a60", "no")} and tier(picks) == "A"
    assert edge == pytest.approx(1 - .42 - .50 - .07 * .42 * .58 - .07 * .25)
    ls, = group([ev([above("a50", 50, .50, .52), above("a60", 60, .40, .42)])], "line").values()
    assert cover(ls)[0] < 0                                                # correct order: nothing
    books = {"a50": dict(yes_dollars=[["0.40", "30"]], no_dollars=[["0.58", "20"]]), "a60": dict(yes_dollars=[["0.50", "12"]], no_dollars=[])}
    r = evaluate("cover", picks, books)
    assert r["sets"] == 12 and r["net"] == pytest.approx(12 - 12 * .92 - math.ceil(7 * 12 * .42 * .58) / 100 - math.ceil(7 * 12 * .25) / 100)


def test_unequal_rules_are_never_tier_a():
    g = group([ev([above("a", 50, .4, .42)]), ev([above("b", 60, .5, .52, r2="void if injured")], t="F")], "line")
    ls, = g.values()
    assert tier(cover(ls)[1]) == "B"
    ls, = group([ev([above("a", 50, .4, .42)]), ev([above("b", 60, .5, .52)], t="F", src="Other")], "line").values()
    assert tier(cover(ls)[1]) == "B"
    late = above("b", 60, .5, .52)
    late["rules_primary"] = late["rules_primary"].replace("Jan 2", "Jan 3")
    assert len(group([ev([above("a", 50, .4, .42), late])], "line")) == 2    # another day is another quantity


def test_event_that_is_not_exhaustive():
    e = ev([mk("x", .2, .22, "X wins"), mk("y", .3, .32, "Y wins")], me=True)      # both YES cost 54c, but "other" may win
    out = group([e], "me")
    ls, = out.values()
    assert pack(ls) is None or pack(ls)[0] < 0
    assert not group([e], "winner") and not group([e], "line")
    e = ev([mk("x", .6, .62), mk("y", .3, .32), mk("z", .2, .22)], me=True)
    ls, = group([e], "me").values()
    edge, picks = pack(ls)
    assert {s for _, s in picks} == {"no"} and edge == pytest.approx(.1 - .07 * (.24 + .21 + .16))


def test_winner_needs_both_teams_or_the_tie():
    def g(ms, series="KXNBAGAME"):
        return group([ev(ms, series, title="Ayes vs Bees", me=True)], "winner")
    a, b, t = mk("a", .4, .45, sub="Ayes"), mk("b", .4, .45, sub="Bees"), mk("t", .0, .05, sub="Tie")
    ls, = g([a, b]).values()
    assert cover(ls)[0] == pytest.approx(.1 - 2 * .07 * .45 * .55)
    assert not g([a, b], "KXFOOGAME")                       # a tie might be possible
    ls, = g([a, b, t], "KXFOOGAME").values()
    assert len(cover(ls)[1]) == 3
    assert not g([a, dict(b, status="inactive")])


def rng(t, a, b, yb, ya, **k):
    return mk(t, yb, ya, f"If the value is between {a}-{b} on Jan 2, 2027, then the market resolves to Yes.", strike_type="between", floor_strike=a, cap_strike=b, **k)


def test_ranges_against_above():
    d = dict(custom_strike=dict(round_digits="2"))
    ms = [above("a10", 9.99, .60, .62, **d), rng("r", 10, 19.99, .1, .12, **d), above("a20", 19.99, .30, .32, **d)]
    ls, = group([ev(ms)], "line").values()
    assert names(cover(ls)) == {("a10", "no"), ("r", "yes"), ("a20", "yes")}
    for l in ls:
        l.tick = 0.0
    assert cover(ls) is None or ("r", "yes") not in names(cover(ls))        # 19.995 would beat every leg if possible


def test_high_and_low_can_both_happen():
    up = mk("h", .6, .62, "If gold is above 50 at any time in 2027, then Yes.", strike_type="greater", floor_strike=50)
    dn = mk("l", .6, .62, "If gold is below 40 at any time in 2027, then Yes.", strike_type="less", cap_strike=40)
    assert len(group([ev([up, dn])], "line")) == 2


def test_strike_text():
    assert strip_strike("price is between 38000-38499.99 at 5 pm on jan 1", [38000, 38499.99]) == "price @ at 5 pm on jan 1"
    assert strip_strike("records 10+ points on dec 10, 2026", [9.5]) == "records @ points on dec 10, 2026"
    assert strip_strike("no number here", [5]) is None


def test_deadlines_nest():
    ms = [mk("feb", .5, .52, "If it happens before Feb 1, 2027, then Yes."), mk("mar", .4, .42, "If it happens before Mar 1, 2027, then Yes.")]
    ls, = group([ev(ms)], "date").values()
    assert names(cover(ls)) == {("feb", "no"), ("mar", "yes")}


def test_search_matches_brute_force():
    import itertools, random
    rnd = random.Random(1)
    from kalshiquant.consistency import Leg, raw_fee
    for _ in range(200):
        ls = []
        for i in range(5):
            a = rnd.randrange(6)
            span = rnd.choice([(LO, (a, 0)), ((a, 1), HI), ((i, 0), (i, 1))])      # ranges never nest: that case is not searched
            y = rnd.uniform(.05, .9)
            ls.append(Leg(ticker=str(i), span=span, yb=y, ya=y + .05, ybs=9, yas=9, mult=1, tick=0.0, strict=0))
        pts = [(x / 2, 0) for x in range(-1, 12)]

        def pays(l, s, x):
            y = l.span[0] <= (x, .5) < l.span[1]
            return y if s == "yes" else not y
        best = {"cover": -9, "pack": -9}
        opts = [(l, s) for l in ls for s in ("yes", "no")]
        for n in range(1, 6):
            for c in itertools.combinations(opts, n):
                spend = sum((l.ya if s == "yes" else 1 - l.yb) + raw_fee(l.ya if s == "yes" else 1 - l.yb, 1) for l, s in c)
                low = min(sum(pays(l, s, x[0]) for l, s in c) for x in pts)
                if low >= 1:
                    best["cover"] = max(best["cover"], 1 - spend)
                if n > 1 and low >= n - 1:
                    best["pack"] = max(best["pack"], n - 1 - spend)
        both = max(best.values())
        got = max([r[0] for r in (cover(ls), pack(ls)) if r], default=-9)
        assert got <= both + 1e-9                          # never claims more than the truth
        if both > 0:
            assert got == pytest.approx(both)


def test_rule_text_beats_the_strike_field():
    five = mk("5", .9, .95, "If exactly 5 launches reach orbit in 2026, then Yes.", strike_type="greater_or_equal", floor_strike=5)
    six = mk("6", .01, .02, "If exactly 6 launches reach orbit in 2026, then Yes.", strike_type="greater_or_equal", floor_strike=6)
    ls, = group([ev([five, six])], "line").values()
    assert [l.span for l in ls] == [((5, 0), (5, 1)), ((6, 0), (6, 1))] and (cover(ls) is None or cover(ls)[0] < 0)
    wrong = mk("w", .4, .42, "If the value is below 50 on Jan 2, 2027, then Yes.", strike_type="greater", floor_strike=50)
    assert not group([ev([wrong])], "line")


def test_met_once_and_unfilled_names():
    once = "the threshold need only be met once during the period."
    up = mk("h", .1, .12, "If the rating is above 38 in 2027, then Yes.", once, strike_type="greater", floor_strike=38)
    dn = mk("l", .9, .92, "If the rating is below 36 in 2027, then Yes.", once, strike_type="less", cap_strike=36)
    assert len(group([ev([up, dn])], "line")) == 2
    ms = [mk(c, .5, .52, "If || Candidate || is in the top 10 of the list, then Yes.") for c in "ab"]
    assert not group([ev(ms)], "top")
