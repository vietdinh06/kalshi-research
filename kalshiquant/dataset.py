"""Join quotes at a fixed time before kickoff with model probabilities and settlements."""
import re, sys, warnings
import numpy as np, pandas as pd
from .config import DATA, KALSHI
from .features import STATS, norm
from .props import Tail
from .teams import ratings, over
warnings.filterwarnings("ignore")
PROP = {"KXNFLREC": "rec", "KXNFLRECYDS": "recyds", "KXNFLRSHYDS": "rshyds", "KXNFLPASSYDS": "passyds"}


def quotes(m, hours=1.0):
    c = pd.concat([pd.read_parquet(f) for f in (KALSHI / "candles").glob("*.parquet")])
    c = c.merge(m[["ticker", "kick_ts"]], on="ticker")
    cut = c.kick_ts - hours * 3600
    c = c[(c.end_ts <= cut) & (c.end_ts > cut - 86400)].sort_values("end_ts")
    c["vol_seen"] = c.groupby("ticker").volume.cumsum()
    return c.groupby("ticker").tail(1)[["ticker", "end_ts", "bid", "ask", "oi", "vol_seen"]]


def team_codes(title_team, g):
    return title_team


def main(hours=1.0):
    m = pd.read_parquet(KALSHI / "markets.parquet")
    m = m[m.game_id.notna()].copy()
    op = (pd.to_datetime(m.open_time, format="ISO8601").dt.tz_localize(None) - pd.Timestamp(0)) / pd.Timedelta(seconds=1)
    m = m[op < m.kick_ts - hours * 3600]
    q = m.merge(quotes(m, hours), on="ticker")
    g = ratings()
    info = g.set_index("game_id")[["season", "week", "home_team", "away_team", "rm", "rt", "spread_line", "total_line", "margin", "points"]]
    q = q.join(info, on="game_id")
    q["model"] = np.nan
    q["book"] = np.nan
    q["who"] = ""
    past = g[g.margin.notna() & g.rm.notna()]
    res = {}
    for gid, kt in q[["game_id", "kick_ts"]].drop_duplicates().itertuples(index=False):
        p = past[past.kick_ts < kt - 86400]
        res[gid] = ((p.margin - p.rm).values, (p.points - p.rt).values, (p.margin - p.spread_line).dropna().values, (p.points - p.total_line).dropna().values)
    from .names import TEAM  # Kalshi display name -> nflverse code
    for r in q[q.series.isin(["KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL"])].itertuples():
        em, et, bm, bt = res[r.game_id]
        if r.series == "KXNFLTOTAL":
            k = r.floor_strike
            q.loc[r.Index, ["model", "book"]] = over(et, r.rt, k), over(bt, r.total_line, k) if r.total_line == r.total_line else np.nan
            q.loc[r.Index, "who"] = "total"
            continue
        t = TEAM.get(re.split(r" wins", r.yes_sub_title)[0].strip())
        if t not in (r.home_team, r.away_team):
            continue
        sgn = 1 if t == r.home_team else -1
        k = 0 if r.series == "KXNFLGAME" else r.floor_strike
        pm = over(em, r.rm, k) if sgn == 1 else over(-em, -r.rm, k)
        pb = np.nan
        if r.spread_line == r.spread_line:
            pb = over(bm, r.spread_line, k) if sgn == 1 else over(-bm, -r.spread_line, k)
        q.loc[r.Index, ["model", "book"]] = pm, pb
        q.loc[r.Index, "who"] = t
    for s, stat in PROP.items():
        w = pd.read_parquet(DATA / f"wf_{stat}.parquet").sort_values("kick_ts")
        w["mu"] = w.mu.clip(lower=.05)
        x = q[q.series == s]
        key = x.yes_sub_title.str.split(":").str[0].map(norm)
        j = x.assign(key=key).reset_index().merge(w[["game_id", "key", "mu"]].drop_duplicates(["game_id", "key"]), on=["game_id", "key"], how="left")
        q.loc[j["index"], "who"] = j.key.values
        tails = {}
        for r in j[j.mu.notna()].itertuples():
            wk = r.season * 100 + r.week
            if wk not in tails:
                t0 = j[(j.season == r.season) & (j.week == r.week)].kick_ts.min() - 86400
                p = w[(w.kick_ts < t0) & ~w.future]
                tails[wk] = Tail(p.mu.values, p[STATS[stat]].values)
            q.loc[r.index if not callable(r.index) else r[1], "model"] = tails[wk].prob(r.mu, r.floor_strike + .5)
        print(s, "matched to a forecast", round(j.mu.notna().mean(), 3), flush=True)
    q["y"] = q.settlement_value_dollars
    q["mid"], q["spread"] = (q.bid + q.ask) / 2, q.ask - q.bid
    q.to_parquet(DATA / f"dataset_{hours:g}h.parquet")
    print(q.groupby("series").agg(n=("y", "size"), games=("game_id", "nunique"), model=("model", "count"), book=("book", "count"), spread=("spread", "median")))


if __name__ == "__main__":
    main(float(sys.argv[1]) if len(sys.argv) > 1 else 1.0)
