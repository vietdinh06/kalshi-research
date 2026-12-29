"""Game margin and total forecasts: walk-forward ridge team ratings, and sportsbook lines."""
import numpy as np
import pandas as pd
from .features import games


def ratings(half_life=110, lam=6.0):
    """Predict each week from earlier games only. Adds rm (home margin) and rt (total)."""
    g = games().sort_values("kick_ts").reset_index(drop=True)
    T = {t: i for i, t in enumerate(sorted(set(g.home_team)))}
    n = len(T)
    hi, ai = g.home_team.map(T).values, g.away_team.map(T).values
    neutral = (g.location == "Neutral").values
    g["rm"] = g["rt"] = np.nan
    wk = g.season * 100 + g.week
    for w in sorted(wk[g.season >= 2020].unique()):
        te = np.where(wk == w)[0]
        tr = np.where((g.kick_ts < g.kick_ts.values[te].min()) & g.home_score.notna())[0]
        age = (g.kick_ts.values[te].min() - g.kick_ts.values[tr]) / 86400
        sw = np.sqrt(np.tile(0.5 ** (age / half_life), 2))
        m = len(tr)
        # score = base + home edge + attack(team) - defence(opponent)
        A = np.zeros((2 * m, 2 + 2 * n))
        r = np.arange(m)
        A[:, 0] = 1
        A[r, 1] = np.where(neutral[tr], 0, .5); A[r + m, 1] = np.where(neutral[tr], 0, -.5)
        A[r, 2 + hi[tr]] = 1; A[r, 2 + n + ai[tr]] = -1
        A[r + m, 2 + ai[tr]] = 1; A[r + m, 2 + n + hi[tr]] = -1
        y = np.r_[g.home_score.values[tr], g.away_score.values[tr]]
        L = np.eye(2 + 2 * n) * lam; L[0, 0] = L[1, 1] = 1e-3
        Aw = A * sw[:, None]
        b = np.linalg.solve(Aw.T @ Aw + L, Aw.T @ (y * sw))
        he = np.where(neutral[te], 0, b[1])
        off, de = b[2:2 + n], b[2 + n:]
        hs = b[0] + he / 2 + off[hi[te]] - de[ai[te]]
        as_ = b[0] - he / 2 + off[ai[te]] - de[hi[te]]
        g.loc[te, "rm"], g.loc[te, "rt"] = hs - as_, hs + as_
    g["margin"], g["points"] = g.home_score - g.away_score, g.home_score + g.away_score
    return g


def over(resid, centre, k, h=1.5):
    """P(outcome > k): past forecast errors around this centre, lightly smoothed."""
    z = (centre + resid - k) / h
    return float(np.clip((1 / (1 + np.exp(-1.7 * z))).mean(), .002, .998))
