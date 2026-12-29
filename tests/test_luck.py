import numpy as np, pandas as pd, pytest
from kalshiquant.fees import fee
from kalshiquant.luck import luck, outcomes


def world(r, events=80, per=3, edge=0.0, together=True):
    """Bets at random prices. With no edge each wins with exactly the chance its price says."""
    e = np.repeat(np.arange(events), per)
    p, q = r.uniform(.15, .85, len(e)).round(2), r.integers(10, 60, len(e))
    u = r.random(events)[e] if together else r.random(len(e))
    return pd.DataFrame(dict(price=p, side=r.choice(["yes", "no"], len(e)), qty=q, fee=[fee(a, b) for a, b in zip(p, q)], event=e, win=(u < p + edge) * 1.0))


def share(ps, a=.05):
    return np.mean(np.array(ps) < a)


def test_calibrated_when_there_is_no_edge():
    r = np.random.default_rng(1)
    p = [luck(world(r), n=399, seed=i)["p"] for i in range(1500)]
    assert .035 < share(p) < .065 and .45 < share(p, .5) < .55


def test_calibrated_for_the_best_of_many_tries():
    r, p, raw = np.random.default_rng(2), [], []
    for i in range(600):
        best = max((world(r, 60, 1) for _ in range(12)), key=lambda b: (b.qty * b.win).sum() / (b.qty * b.price + b.fee).sum())
        x = luck(best, tried=12, n=1999, seed=i)
        p.append(x["p"])
        raw.append(x["p_single"])
    assert .025 < share(p) < .08
    assert share(raw) > .3  # forgetting the other tries would find an edge in noise


def test_calibrated_when_every_overlapping_variant_is_given():
    r, p, cautious = np.random.default_rng(3), [], []
    for i in range(800):
        b, score = world(r, 120, 1), r.random(120)
        every = pd.concat([b[score > t].assign(variant=t) for t in (0, .1, .2, .3)])
        p.append(luck(every, n=399, seed=i)["p"])
        cautious.append(luck(every, tried=8, n=399, seed=i)["p"])
    assert .03 < share(p) < .072 and share(cautious) < share(p)


def test_bets_that_win_together_need_a_shared_event():
    r, shared, split = np.random.default_rng(4), [], []
    for i in range(500):
        b = world(r, 30, 6)
        shared.append(luck(b, n=399, seed=i)["p"])
        split.append(luck(b.assign(event=range(len(b))), n=399, seed=i)["p"])
    assert share(shared) < .08 and share(split) > .12


def test_independent_bets_in_one_event_are_judged_cautiously():
    r = np.random.default_rng(5)
    assert share([luck(world(r, 40, 4, together=False), n=399, seed=i)["p"] for i in range(400)]) < .05


def test_a_real_edge_is_found():
    assert luck(world(np.random.default_rng(6), 400, 1, edge=.15), tried=12)["p"] < .01


def test_price_paid_is_more_forgiving_than_the_midpoint():
    b = world(np.random.default_rng(7), 200, 1)
    assert luck(b)["p"] > luck(b.assign(fair=b.price - .03))["p"]


def test_both_sides_of_a_contract_cannot_both_win():
    b = pd.DataFrame(dict(price=[.6, .4], side=["yes", "no"], qty=1, fee=0.0, event="g", ticker="T", win=[1, 0]))
    w = np.concatenate(list(outcomes(b, 2000)))
    assert (w.sum(1) == 1).all() and abs(w[:, 0].mean() - .6) < .04
    x = luck(b)
    assert x["p"] == 1 and abs(x["roi"]) < 1e-9  # a perfect hedge says nothing about skill


def test_exact_answer_for_one_bet():
    b = dict(price=[.2], side=["no"], qty=[5], fee=[.06], event=["g"], win=[1])
    x = luck(b)
    assert abs(x["p"] - .2) < .01 and np.isclose(x["roi"], 5 / 1.06 - 1)
    assert abs(luck(b, tried=3)["p"] - (1 - .8 ** 3)) < .02
    assert luck(b) == x  # same seed, same answer


@pytest.mark.parametrize("bad", [dict(price=[1.2]), dict(price=[np.nan]), dict(qty=[0]), dict(fee=[-1]), dict(side=["maybe"]), dict(win=[2]), dict(fair=[0]), dict(qty=[np.inf])])
def test_bad_input_is_refused(bad):
    with pytest.raises(ValueError):
        luck(dict(price=[.2], side=["no"], qty=[5], fee=[.06], event=["g"], win=[1]) | bad)


def test_missing_columns_and_bad_counts_are_refused():
    ok = dict(price=[.2], side=["no"], qty=[5], fee=[.06], event=["g"], win=[1])
    for f in (lambda: luck(dict(price=[.2])), lambda: luck(ok, tried=0), lambda: luck(ok, tried=1.5), lambda: luck(ok, n=0), lambda: luck(pd.DataFrame(ok).iloc[:0])):
        with pytest.raises(ValueError):
            f()
