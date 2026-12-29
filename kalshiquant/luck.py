"""Could luck alone explain a betting result? For new research only: never use it to reopen a finished test.

luck(bets, tried=12) assumes Kalshi's price is right, draws outcomes many times and counts how often a rule with no skill does at least as well.

`bets` has one row per bet: price (dollars paid per contract for the side bought), side ("yes" or "no"), qty, fee (dollars for the whole bet),
event, and win (1, 0, or the fraction paid). Optional columns:
- fair: Kalshi's chance for that side, normally the midpoint. Without it the price paid is used, which also forgives the spread, so luck looks a little better.
- ticker: needed when both sides of one contract may be bought, so that they cannot both win.
- variant: which version of the rule made the bet. Give every version tried, and the best of them is compared with the best that luck finds.

`tried` counts every version looked at, including those not in `bets`. For the missing ones it assumes independent tries, which is cautious when they overlap.
Bets in one event win or lose together, the worst case for bets that move together. If events also move together, such as cities on one hot day, pass the day as the event."""
import math
import numpy as np, pandas as pd


def luck(bets, tried=1, n=20000, seed=11):
    """dict: p (counts every try), p_single (the bets as given), roi, luck_roi (average with no skill), bets, events, tried."""
    b = check(bets)
    v, names = pd.factorize(b["variant"]) if "variant" in b else (np.zeros(len(b), int), ["all"])
    if int(tried) != tried or tried < 1:
        raise ValueError("tried must be a whole number of at least 1")
    tried = max(int(tried), len(names))
    if int(n) != n or n < 1:
        raise ValueError("n must be a whole number of at least 1")
    pays = np.zeros((len(b), len(names)))
    pays[np.arange(len(b)), v] = b.qty
    cost = pays.T @ b.price.values + np.bincount(v, b.fee, len(names))
    roi = (b.win.values @ pays / cost - 1).max()
    sims = np.concatenate([(w @ pays / cost - 1).max(1) for w in outcomes(b, int(n), seed)])
    p = (1 + int((sims >= roi - 1e-9).sum())) / (n + 1)  # the real result counts as one draw, so p is never zero
    many = -math.expm1(tried / len(names) * math.log1p(-p)) if p < 1 else 1.0
    return dict(p=many, p_single=p, roi=float(roi), luck_roi=float(sims.mean()), bets=len(b), events=int(b.event.nunique()), tried=tried)


def check(bets):
    b = pd.DataFrame(bets).reset_index(drop=True)
    need = ["price", "side", "qty", "fee", "event", "win"]
    if miss := [c for c in need if c not in b]:
        raise ValueError(f"missing columns: {', '.join(miss)}")
    if not len(b):
        raise ValueError("no bets")
    if b[need + [c for c in ("fair", "ticker", "variant") if c in b]].isna().any().any():
        raise ValueError("empty values in the bets")
    num = [c for c in ("price", "qty", "fee", "win", "fair") if c in b]
    b[num] = b[num].astype(float)
    ok = b.price.between(0, 1, "neither") & (b.qty > 0) & np.isfinite(b.qty) & (b.fee >= 0) & np.isfinite(b.fee) & b.win.between(0, 1) & b.side.isin(["yes", "no"])
    if "fair" in b:
        ok &= b.fair.between(0, 1, "neither")
    if not ok.all():
        raise ValueError(f"{int((~ok).sum())} bets have an impossible price, size, fee, side or result")
    return b


def outcomes(b, n, seed=11, step=500):
    """Blocks of simulated wins, one row per draw and one column per bet. Each bet wins with Kalshi's chance."""
    rng, (e, names) = np.random.default_rng(seed), pd.factorize(b.event)
    chance = (b.fair if "fair" in b else b.price).values
    # One draw per event. A bet against the first side taken on the same contract wins at the other end of the draw.
    other = (b.side != b.groupby("ticker").side.transform("first")).values if "ticker" in b else np.zeros(len(b), bool)
    for i in range(0, n, step):
        u = rng.random((min(step, n - i), len(names)))[:, e]
        yield np.where(other, u >= 1 - chance, u < chance).astype(float)
