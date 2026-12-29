"""One live scan: refresh stats, price open NFL contracts, settle and update the paper account.
python -m kalshiquant.scan [--no-refresh]"""
import json, re, sys, time, warnings
import httpx, numpy as np, pandas as pd
import lightgbm as lgb
from .config import DATA, RAW, STATE
from .dataset import PROP
from .evaluate import NAMES, design, forecast, load
from .features import FEATS, STATS, build, games, norm
from .fees import ev
from .ingest import kickoffs
from .kalshi import Kalshi
from .names import TEAM
from .paper import Paper
from .props import ELIG, P, Tail
from .teams import over, ratings
warnings.filterwarnings("ignore")
REL = "https://github.com/nflverse/nflverse-data/releases/download"
WINDOW_H = 3.0  # rules were tested one hour before kickoff, so nothing is traded earlier than this


def refresh(y=2026):
    src = {"games.csv": "https://github.com/nflverse/nfldata/raw/master/data/games.csv",
           f"player_week_{y}.parquet": f"{REL}/stats_player/stats_player_week_{y}.parquet",
           f"injuries_{y}.parquet": f"{REL}/injuries/injuries_{y}.parquet", f"snaps_{y}.parquet": f"{REL}/snap_counts/snap_counts_{y}.parquet"}
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        for f, u in src.items():
            r = c.get(u)
            r.raise_for_status()
            tmp = RAW / (f + ".tmp")
            tmp.write_bytes(r.content)
            pd.read_csv(tmp, low_memory=False) if f.endswith("csv") else pd.read_parquet(tmp)  # reject a broken file
            tmp.replace(RAW / f)


def upcoming(d, g, gids):
    """Players who had an offensive snap for the team in its last three games and are not ruled out."""
    rows = []
    inj = pd.read_parquet(RAW / "injuries_2026.parquet")
    for r in g[g.game_id.isin(gids)].itertuples():
        out = set(inj[(inj.week == r.week) & inj.report_status.isin(["Out", "Doubtful"])].gsis_id)
        for t, o in ((r.home_team, r.away_team), (r.away_team, r.home_team)):
            x = d[(d.season == r.season) & (d.team == t) & (d.kick_ts < r.kick_ts)]
            x = x[x.game_id.isin(x.drop_duplicates("game_id").game_id.tail(3))].drop_duplicates("gsis_id", keep="last")
            for p in x[~x.gsis_id.isin(out)].itertuples():
                rows.append(dict(game_id=r.game_id, season=r.season, week=r.week, gsis_id=p.gsis_id, player=p.player, position=p.position, team=t, opponent=o))
    return pd.DataFrame(rows)


def model_probs(q):
    g, d = ratings(), pd.read_parquet(DATA / "features.parquet")
    q = q.join(g.set_index("game_id")[["season", "week", "home_team", "away_team", "rm", "rt"]], on="game_id")
    past = g[g.margin.notna() & g.rm.notna()]
    em, et = (past.margin - past.rm).values, (past.points - past.rt).values
    q["model"], q["who"], q["why"] = np.nan, "", ""
    for i, r in q[~q.series.isin(list(PROP))].iterrows():
        if r.series == "KXNFLTOTAL":
            q.loc[i, ["model", "who", "why"]] = over(et, r.rt, r.floor_strike), "total", f"Ratings expect {r.rt:.0f} total points"
            continue
        t = TEAM.get(r.yes_sub_title.split(" wins")[0].strip())
        if t not in (r.home_team, r.away_team):
            continue
        s = 1 if t == r.home_team else -1
        k = 0 if r.series == "KXNFLGAME" else r.floor_strike
        q.loc[i, ["model", "who", "why"]] = over(s * em, s * r.rm, k), t, f"Ratings expect {t} by {s * r.rm:+.1f}"
    gids = q.game_id.unique()
    f = build(upcoming(d, games(), gids))
    for s, stat in PROP.items():
        x = q[q.series == s]
        if not len(x):
            continue
        cols, e = FEATS + [f"al_{stat}"], f[ELIG[stat](f) & (f.n_prev >= 1)]
        tr, te = e[~e.future.astype(bool)], e[e.future.astype(bool) & e.game_id.isin(gids)]
        mu = lgb.LGBMRegressor(**P).fit(tr[cols], tr[STATS[stat]].clip(lower=0)).predict(te[cols])
        look = {(a, b): max(m, .05) for a, b, m in zip(te.game_id, te.key, mu)}
        w = pd.read_parquet(DATA / f"wf_{stat}.parquet")
        tail = Tail(w.mu.clip(lower=.05).values, w[STATS[stat]].values)
        for i, r in x.iterrows():
            key = norm(r.yes_sub_title.split(":")[0])
            m = look.get((r.game_id, key))
            q.loc[i, "who"] = key
            if m:
                q.loc[i, ["model", "why"]] = tail.prob(m, r.floor_strike + .5), f"Model expects {m:.1f} {STATS[stat].replace('_', ' ')}"
    return q


def main():
    from .verdict import standing  # a pass also needs the independent approval in reports/approved.json
    if "--no-refresh" not in sys.argv:
        refresh()
        build().to_parquet(DATA / "features.parquet")
    api, now = Kalshi(4), time.time()
    k, rows = kickoffs(), []
    for s in NAMES:
        for m in api.pages("/markets", "markets", limit=1000, series_ticker=s, status="open"):
            gid, kt = k.get(m["event_ticker"].split("-")[1], (None, None))
            if gid and now < kt < now + 8 * 86400:
                rows.append(dict(ticker=m["ticker"], series=s, game_id=gid, kick_ts=kt, yes_sub_title=m["yes_sub_title"], floor_strike=float(m.get("floor_strike") or 0),
                                 bid=float(m["yes_bid_dollars"] or 0), ask=float(m["yes_ask_dollars"] or 0), bid_n=float(m.get("yes_bid_size_fp") or 0), ask_n=float(m.get("yes_ask_size_fp") or 0), ts=time.time()))
    acct = Paper()
    marks = {}
    for p in acct.positions():
        if p["value"] is None:
            m = (api.get(f"/markets/{p['ticker']}") or {}).get("market")
            if m and m["status"] == "finalized" and m.get("settlement_value_dollars") not in (None, ""):
                acct.settle(p["ticker"], float(m["settlement_value_dollars"]))
            elif m:
                marks[(p["ticker"], "yes")], marks[(p["ticker"], "no")] = float(m["yes_bid_dollars"]), 1 - float(m["yes_ask_dollars"])
    res = json.loads((STATE / "results.json").read_text())
    chosen = res["chosen"] if res["final"] else {}
    out = []
    if rows:
        q = pd.DataFrame(rows)
        q["mid"], q["spread"] = (q.bid + q.ask) / 2, q.ask - q.bid
        q = model_probs(q[(q.bid > 0) & (q.ask < 1) & (q.spread <= .10 + 1e-9)].reset_index(drop=True))
        hist = load()
        for s, x in q[q.model.notna()].groupby("series"):
            h = hist[(hist.series == s) & hist.y.isin([0, 1])]
            c = chosen.get(s) or {}
            if c.get("passed"):
                fair = forecast(h, x, c["kind"])
                rng, ids = np.random.default_rng(5), h.game_id.unique()
                by = {a: b for a, b in h.groupby("game_id")}
                bs = np.array([forecast(pd.concat([by[z] for z in rng.choice(ids, len(ids))]), x, c["kind"]) for _ in range(20)])
                lo, hi = np.percentile(bs, [5, 95], axis=0)
            else:  # nothing beat the Kalshi price on held-out weeks, so the price itself is the best estimate
                fair, lo, hi = x.mid.values, x.bid.values, x.ask.values
            for r, p, a, b in zip(x.itertuples(), fair, lo, hi):
                ey, en = ev(p, r.ask), ev(1 - p, 1 - r.bid)
                side, e = ("yes", ey) if ey >= en else ("no", en)
                action = "No trade"
                if c.get("passed") and standing(s)["approved"] and e > c["thr"]:
                    if r.kick_ts - now > WINDOW_H * 3600:
                        action = "Watching until 3 hours before kickoff"
                    else:
                        price, n = (r.ask, r.ask_n) if side == "yes" else (1 - r.bid, r.bid_n)
                        got, why = acct.buy(r.ticker, f"{NAMES[s]}: {r.yes_sub_title}", r.game_id, side, p if side == "yes" else 1 - p, price, n, r.ts, marks)
                        action = f"Paper bought {got} {side.upper()}" if got else f"No trade: {why}"
                out.append(dict(ticker=r.ticker, title=f"{r.yes_sub_title} ({r.game_id[8:].replace('_', ' at ')})",
                                series=NAMES[s], bid=r.bid, ask=r.ask, fair=float(p), lo=float(min(a, p)), hi=float(max(b, p)), ev=float(e), side=side, action=action, model=float(r.model), why=r.why, kick_ts=r.kick_ts))
    out.sort(key=lambda x: (not x["action"].startswith("Paper"), x["kick_ts"], x["series"], x["title"]))
    ok = [NAMES[s] for s, v in chosen.items() if v and v.get("passed")]
    note = f"Paper trades allowed in: {', '.join(ok)}." if ok else "No market type has passed the held-out test, so every line says No trade. Best estimate is the Kalshi midpoint, because our model was less accurate than it. Our model is shown for comparison only."
    (STATE / "opportunities.json").write_text(json.dumps(dict(ts=time.time(), rows=out, note=note)))
    a = acct.publish(marks)
    print(len(rows), "open contracts,", len(out), "priced,", sum(x["action"].startswith("Paper") for x in out), "paper trades, equity", round(a["equity"], 2))


if __name__ == "__main__":
    main()
