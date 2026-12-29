"""Player-prop distributions: LightGBM mean, then the empirical outcomes of past out-of-sample
forecasts with a similar mean. No parametric shape is assumed."""
import lightgbm as lgb
import numpy as np
from .features import FEATS, STATS

ELIG = {"rec": lambda d: d.posn.isin([1, 2, 3]), "recyds": lambda d: d.posn.isin([1, 2, 3]),
        "rshyds": lambda d: d.posn.isin([0, 1, 2]), "passyds": lambda d: d.posn == 0}
P = dict(objective="tweedie", tweedie_variance_power=1.3, n_estimators=300, learning_rate=0.03, num_leaves=15,
         min_child_samples=60, subsample=0.8, subsample_freq=1, colsample_bytree=0.6, reg_lambda=5.0,
         verbose=-1, n_jobs=3, random_state=7)


def walk_forward(d, stat, start=2021, block=4):
    """Mean forecasts where each block of weeks is predicted by a model fitted on earlier games only."""
    y, X = STATS[stat], FEATS + [f"al_{stat}"]
    e = d[ELIG[stat](d) & (d.n_prev >= 1)].copy()
    e["mu"] = np.nan
    e["blk"] = e.season * 100 + (e.week - 1) // block
    for b in sorted(e.blk[e.season >= start].unique()):
        te = e.blk == b
        tr = (e.kick_ts < e.kick_ts[te].min() - 86400) & ~e.future
        m = lgb.LGBMRegressor(**P).fit(e.loc[tr, X], e.loc[tr, y].clip(lower=0))
        e.loc[te, "mu"] = m.predict(e.loc[te, X])
    return e[e.mu.notna()]


class Tail:
    """P(stat >= k | mean) from past forecasts nearest in log mean, kernel weighted."""
    def __init__(self, mu, y, k=500):
        o = np.argsort(mu)
        self.lm, self.y, self.k = np.log(np.maximum(mu[o], .05)), y[o], min(k, len(mu))

    def prob(self, mu, thr):
        x = np.log(max(mu, .05))
        i = np.searchsorted(self.lm, x)
        a = max(0, min(i - self.k // 2, len(self.lm) - self.k))
        s = slice(a, a + self.k)
        dist = np.abs(self.lm[s] - x)
        w = 1 - (dist / (dist.max() + 1e-9)) ** 2 + 1e-3
        # outcomes are rescaled to this mean, so neighbours above and below stay comparable
        hit = self.y[s] * np.exp(x - self.lm[s]) >= thr - 0.5
        return float((w @ hit + 0.5) / (w.sum() + 1))
