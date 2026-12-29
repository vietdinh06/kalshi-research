"""Walk-forward forecasts for one stat -> data/wf_<stat>.parquet, scored against a naive average."""
import sys, warnings
import numpy as np, pandas as pd
from .config import DATA
from .features import STATS
from .props import walk_forward
warnings.filterwarnings("ignore")

def main(stat):
    d = pd.read_parquet(DATA / "features.parquet")
    e = walk_forward(d, stat)
    e.to_parquet(DATA / f"wf_{stat}.parquet")
    y, base = e[STATS[stat]], e[f"{STATS[stat]}_l"].fillna(0)
    s = e[(e.season >= 2024) & (e.mu > e.mu.quantile(.5))]
    ys = s[STATS[stat]]
    for n, p in (("model", s.mu), ("ewm average", s[f"{STATS[stat]}_l"].fillna(0))):
        print(stat, n, "n", len(s), "MAE", round(float((ys - p).abs().mean()), 3), "RMSE", round(float(np.sqrt(((ys - p) ** 2).mean())), 3), "bias", round(float((p - ys).mean()), 3))

main(sys.argv[1])
