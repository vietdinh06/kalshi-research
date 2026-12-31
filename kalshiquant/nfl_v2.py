"""NFL forecasts, version 2. Runs beside the old model and never replaces it. Plan and results: docs/experiments/nfl_v2.md.

chances(q) adds the frozen version's chance that YES wins to rows like those scan.py prices.
python -m kalshiquant.nfl_v2 confirm   one-time score on 2025 and 2026 weeks 1 to 9 (refuses to run twice)
python -m kalshiquant.nfl_v2 freeze    store the training rows and past forecasts the frozen version needs, with fingerprints (refuses to run twice)

The sportsbook line is never an input. Everything learned (weights, trees, sizes of past misses) uses games before CUT only.
The trees are fitted on saved rows, because the provider revises old statistics and tiny revisions move the trees.
Later results still update what a team or player has done so far, as they did in testing."""
import hashlib, json, sys, warnings
import lightgbm as lgb
import numpy as np, pandas as pd
from .config import DATA, RAW, ROOT
from .features import FEATS, STATS, USE
from .names import TEAM
from .props import ELIG, P
warnings.filterwarnings("ignore")
HOME, REPORT, DAY = DATA / "nfl_v2", ROOT / "reports" / "nfl_v2.json", 86400
TRAIN, SPARE = HOME / "train.parquet", DATA / "nfl_v2_backup" / "train.parquet"  # exact training rows and a second copy; neither is ever rebuilt
CUT = (2026, 10)  # season and week. Outcomes from here on may not guide anything
PROP = {"KXNFLREC": "rec", "KXNFLRECYDS": "recyds", "KXNFLRSHYDS": "rshyds", "KXNFLPASSYDS": "passyds"}
MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
SET = dict(half_life=200, shrink=8.0, shrink_qb=5.0, box=.5, near=.4, smooth=1.5, stack_shrink=30.0, stack_years=8)

# ---------- teams


def load_games(reserved=False):
    """All games since 1999. Reserved weeks are dropped unless asked for (live use only)."""
    g = pd.read_csv(RAW / "games.csv", low_memory=False)
    if not reserved:
        g = g[before_cut(g)]
    g = g.copy()
    g["kick_ts"] = ((pd.to_datetime(g.gameday + " " + g.gametime.fillna("13:00")).dt.tz_localize("America/New_York").dt.tz_convert("UTC").dt.tz_localize(None))
                    - pd.Timestamp(0)) // pd.Timedelta(seconds=1)
    g[["home_team", "away_team"]] = g[["home_team", "away_team"]].replace(MOVED)
    g["margin"], g["points"], g["wk"] = g.home_score - g.away_score, g.home_score + g.away_score, g.season * 100 + g.week
    return g.sort_values(["kick_ts", "game_id"], kind="stable").reset_index(drop=True)


def before_cut(d):
    return (d.season < CUT[0]) | ((d.season == CUT[0]) & (d.week < CUT[1]))


def fill_starters(g):
    """Expected starter where the schedule has none yet: the team's latest starter who is not ruled out."""
    g, hurt = g.copy(), set()
    if len(f := g[g.home_qb_id.isna() | g.away_qb_id.isna()]):
        for y in f.season.unique():
            if (p := RAW / f"injuries_{y}.parquet").exists():
                i = pd.read_parquet(p)
                hurt |= set(map(tuple, i[i.report_status.isin(["Out", "Doubtful"])][["season", "week", "gsis_id"]].values))
    seen = {}
    for r in g.itertuples():
        for s in ("home", "away"):
            q, h = getattr(r, s + "_qb_id"), seen.setdefault(getattr(r, s + "_team"), [])
            if isinstance(q, str):
                h.append(q)
            else:
                g.loc[r.Index, s + "_qb_id"] = next((x for x in reversed(h[-20:]) if (r.season, r.week, x) not in hurt), None)
    return g


def ridge(g, yh, ya, start=2005, span=6):
    """Weekly attack, defence and starting-quarterback ratings from earlier games. Returns expected home and away points."""
    T = {t: i for i, t in enumerate(sorted(set(g.home_team) | set(g.away_team)))}
    n, k, wk = len(T), g.kick_ts.values, g.wk.values
    hi, ai, edge = g.home_team.map(T).values, g.away_team.map(T).values, np.where(g.location == "Neutral", 0, .5)
    Q = {x: i for i, x in enumerate(pd.unique(pd.concat([g.home_qb_id, g.away_qb_id]).dropna()))}
    hq, aq = (g[c].map(Q).fillna(len(Q)).astype(int).values for c in ("home_qb_id", "away_qb_id"))
    H, A, q = np.full(len(g), np.nan), np.full(len(g), np.nan), 2 + 2 * n
    for w in np.unique(wk[g.season.values >= start]):
        te = np.where(wk == w)[0]
        t0 = k[te].min()
        tr = np.where((k < t0) & (k > t0 - span * 365 * DAY) & ~np.isnan(yh))[0]
        m, r = len(tr), np.arange(len(tr))
        us = np.unique(np.r_[hq[tr], aq[tr]])
        us = us[us < len(Q)]
        loc = np.full(len(Q) + 1, -1)
        loc[us] = np.arange(len(us))
        X = np.zeros((2 * m, q + len(us) + 1))  # last column: quarterback never seen, always rated zero
        X[:, 0] = 1
        X[r, 1], X[r + m, 1] = edge[tr], -edge[tr]
        X[r, 2 + hi[tr]] = X[r + m, 2 + ai[tr]] = 1
        X[r, 2 + n + ai[tr]] = X[r + m, 2 + n + hi[tr]] = -1
        X[r, q + loc[hq[tr]]] = X[r + m, q + loc[aq[tr]]] = 1  # -1 cannot occur here: past starters are known
        L = np.r_[[1e-3] * 2, [SET["shrink"]] * 2 * n, [SET["shrink_qb"]] * (len(us) + 1)]
        sw = np.tile(.5 ** ((t0 - k[tr]) / DAY / SET["half_life"]), 2)
        b = np.linalg.solve((X.T * sw) @ X + np.diag(L), X.T @ (np.r_[yh[tr], ya[tr]] * sw))
        o, d, bq, he = b[2:2 + n], b[2 + n:q], b[q:], b[1] * edge[te]
        H[te] = b[0] + he + o[hi[te]] - d[ai[te]] + bq[loc[hq[te]]]
        A[te] = b[0] - he + o[ai[te]] - d[hi[te]] + bq[loc[aq[te]]]
    return H, A


def box_points(g):
    """Points, half replaced by what yards, first downs and expected points added usually bring (2019 on). Takes out some scoring luck."""
    c = ["epa", "yds", "fd"]
    st = pd.concat([pd.read_parquet(RAW / f"player_week_{y}.parquet") for y in range(2019, int(g.season.max()) + 1)]).fillna(
        {x: 0 for x in ("passing_epa", "rushing_epa", "passing_yards", "rushing_yards", "sack_yards_lost", "passing_first_downs", "rushing_first_downs")})
    st = st[st.game_id.isin(g.game_id)]
    t = st.assign(epa=st.passing_epa + st.rushing_epa, yds=st.passing_yards + st.rushing_yards - st.sack_yards_lost.abs(),
                  fd=st.passing_first_downs + st.rushing_first_downs, team=st.team.replace(MOVED)).groupby(["game_id", "team"])[c].sum()
    z = pd.concat([g[["season", "week", "game_id", f"{s}_team", f"{s}_score"]].set_axis(["season", "week", "game_id", "team", "pts"], axis=1) for s in ("home", "away")])
    z = z.join(t, on=["game_id", "team"]).reset_index(drop=True)
    ok, X, x = z.epa.notna() & z.pts.notna(), np.c_[np.ones(len(z)), z[c].fillna(0)], z.pts.values.astype(float).copy()
    for s in sorted(z.season[ok].unique()):
        tr = ok & (z.season < max(s, 2020)) & before_cut(z)
        m = (ok & (z.season == s)).values
        x[m] = SET["box"] * x[m] + (1 - SET["box"]) * X[m] @ np.linalg.lstsq(X[tr], z.pts[tr], rcond=None)[0]
    return x[:len(g)], x[len(g):]


def situation(g):
    """Known before kickoff: how new each starter is, indoor stadium, time of season, division game."""
    n, a = {}, []
    for r in g.itertuples():
        qs = (r.home_qb_id, r.away_qb_id)
        a.append([1 / (1 + n.get(q, 0) / 3) for q in qs])
        if r.home_score == r.home_score:
            for q in qs:
                n[q] = n.get(q, 0) + 1
    a = np.array(a)
    return pd.DataFrame(dict(new_d=a[:, 1] - a[:, 0], new_s=a.sum(1), indoor=g.roof.isin(["dome", "closed"]).astype(float), late=(g.week.clip(1, 18) - 9) / 9,
                             div=g.div_game * (g.location != "Neutral")))


def adjust(g, rm, rt, f):
    """Stretch the ratings by the slope they needed in earlier games, then add the situation. Learns from games before both the week and CUT."""
    k, wk, M, T = g.kick_ts.values, g.wk.values, g.margin.values, g.points.values
    ok = ~np.isnan(rm) & ~np.isnan(M) & (g.season.values >= 2006) & before_cut(g).values
    a, b = rm.copy(), rt.copy()
    weeks = [(wk == w, k[wk == w].min()) for w in np.unique(wk[~np.isnan(rm)])]
    for te, t0 in weeks:
        p = ok & (k < t0)
        if p.sum() < 250:
            continue
        a[te] = (rm[p] @ M[p]) / (rm[p] @ rm[p]) * rm[te]
        x, mu = rt[p] - rt[p].mean(), rt[p & (k > t0 - 3 * 365 * DAY)].mean()
        b[te] = mu + (x @ (T[p] - rt[p].mean())) / (x @ x) * (rt[te] - mu)
    ra, rb = a.copy(), b.copy()
    for te, t0 in weeks:
        p = ok & (k < t0) & (k > t0 - SET["stack_years"] * 365 * DAY)
        if p.sum() < 250:
            continue
        for cols, y, c, out in ((["new_d"], M, ra, a), (["new_s", "indoor", "late", "div"], T, rb, b)):
            X = f[cols].values.astype(float)
            Z = X - (0 if y is M else X[p].mean(0))
            out[te] = c[te] + Z[te] @ np.linalg.solve(Z[p].T @ Z[p] + SET["stack_shrink"] * np.eye(len(cols)), Z[p].T @ (y - c)[p])
    return a, b


def teams(g):
    """Adds rm (expected home margin) and rt (expected total). Each week uses earlier games only."""
    g = fill_starters(g)
    f, out = situation(g), []
    for yh, ya in ((g.home_score.values.astype(float), g.away_score.values.astype(float)), box_points(g)):
        h, a = ridge(g, yh, ya)
        out.append(adjust(g, h - a, h + a, f))
    g["rm"], g["rt"] = np.mean(out, 0)
    return g


def over(err, centre, k):
    return float(np.clip((1 / (1 + np.exp(-1.7 * (centre + err - k) / SET["smooth"]))).mean(), .002, .998))


class Misses:
    """Sizes of past misses before a time. Margins use the most similar past forecasts, seen from both sides."""
    def __init__(s, g, t0):
        p = g[g.rm.notna() & g.margin.notna() & (g.season >= 2006) & (g.kick_ts < t0 - DAY) & before_cut(g)]
        s.c, s.em, s.et = np.r_[p.rm, -p.rm], np.r_[p.margin - p.rm, p.rm - p.margin], (p.points - p.rt).values
        s.n = int(len(s.c) * SET["near"])

    def margin(s, m, k):
        return over(s.em[np.argpartition(abs(s.c - m), s.n)[:s.n]], m, k)

    def total(s, t, k):
        return over(s.et, t, k)

# ---------- players


BASE = [c for c in FEATS if c not in ("line", "total_line")]  # the sportsbook line is left out
QB = ["xmargin", "rt", "starter", "q_ypa", "q_cmp", "qstarts", "qb_same", "st_attempts", "st_passing_yards", "st_carries", "st_rushing_yards", "e_py"]
SHARE = [c + t for c in ("offense_pct", "tgt_sh", "car_sh") for t in ("_1", "_f", "_tr")] + ["ypt", "ypc"]
MATES = ["tgt_rk", "car_rk", "tgt_tot", "car_tot", "tgt_top", "car_top"]
COLS = {s: BASE + QB + ([] if s == "passyds" else SHARE + MATES) + [f"al_{s}"] for s in STATS}
PARAMS = {s: dict(P, n_jobs=1) for s in STATS}
PARAMS["passyds"].update(learning_rate=.015, n_estimators=500, num_leaves=8, min_child_samples=100, colsample_bytree=.4)
RECENT = {"recyds": 700}  # half-life in days of the training weights


def ewm(d, key, col, hl):
    return d.groupby(key, sort=False)[col].transform(lambda x: x.shift(1).ewm(halflife=hl, ignore_na=True).mean())


def players(d, g, injuries=None):
    """Adds the version 2 inputs to a features.build() frame. g comes from teams()."""
    inf = g[["game_id", "rm", "rt", "home_qb_id", "away_qb_id"]]
    d = d.merge(inf, on="game_id").sort_values(["kick_ts", "game_id", "gsis_id"]).reset_index(drop=True)
    d["future"] = d.future.astype(bool)
    d["xmargin"], d["qb"] = np.where(d.home == 1, d.rm, -d.rm), np.where(d.home == 1, d.home_qb_id, d.away_qb_id)
    d["starter"] = (d.gsis_id == d.qb).astype(int)
    q = d[d.posn == 0][["gsis_id", "game_id", "attempts", "completions", "passing_yards", "starter"]].copy()
    for c, n in (("attempts", "qa"), ("completions", "qc"), ("passing_yards", "qy")):
        q[n] = q[c].where(q.attempts >= 10)
        q[n] = ewm(q, "gsis_id", n, 10)
    q["qstarts"] = q.groupby("gsis_id").starter.transform(lambda x: x.shift(1).cumsum()).fillna(0)
    n = q.qa.fillna(0) * np.minimum(q.groupby("gsis_id").cumcount(), 14)  # rough past attempts, against 100 at the league average
    for c, y, avg, new in (("q_ypa", "qy", 6.8, 6.4), ("q_cmp", "qc", .64, .62)):
        q[c] = ((q[y].fillna(0) / q.qa.clip(lower=1) * n + avg * 100) / (n + 100)).where(q.qa.notna(), new)
    d = d.merge(q[["game_id", "gsis_id", "q_ypa", "q_cmp", "qstarts"]].rename(columns={"gsis_id": "qb"}), on=["game_id", "qb"], how="left")
    d = d.fillna({"q_ypa": 6.4, "q_cmp": .62, "qstarts": 0})
    t = d.groupby(["team", "game_id"], as_index=False).agg(kick_ts=("kick_ts", "first"), qb=("qb", "first"), e_py=("passing_yards", "sum"), fut=("future", "max")).sort_values("kick_ts", kind="stable")
    t.loc[t.fut, "e_py"] = np.nan
    t["e_py"], share, seen = ewm(t, "team", "e_py", 6), [], {}
    for r in t.itertuples():
        z = seen.setdefault(r.team, [])
        share.append(np.mean([x == r.qb for x in z[-6:]]) if z else 1.0)
        z.append(r.qb)
    d = d.merge(t.assign(qb_same=share)[["team", "game_id", "e_py", "qb_same"]], on=["team", "game_id"])
    for c in ("attempts", "passing_yards", "carries", "rushing_yards"):
        d["st_" + c] = d[c].where(d.starter == 1)
        d["st_" + c] = ewm(d, "gsis_id", "st_" + c, 6)
    for c in ("offense_pct", "tgt_sh", "car_sh"):
        d[c + "_1"], d[c + "_f"] = d.groupby("gsis_id", sort=False)[c].shift(1), ewm(d, "gsis_id", c, 1.2)
        d[c + "_tr"] = d[c + "_f"] - d[c + "_l"]
    d["ypt"] = (d.receiving_yards_l.fillna(0) * 8 + 60) / (d.targets_l.fillna(0) * 8 + 8)
    d["ypc"] = (d.rushing_yards_l.fillna(0) * 8 + 86) / (d.carries_l.fillna(0) * 8 + 20)
    return mates(d, pd.concat([pd.read_parquet(RAW / f"injuries_{y}.parquet") for y in sorted(d.season.unique())]) if injuries is None else injuries)


def mates(d, inj):
    """Rank and total of usual shares among team mates expected to play: a snap in the team's last three games and not listed as out.
    Who really played is never used; it gives away injuries and blowouts."""
    post = np.stack([d.groupby("gsis_id", sort=False)[c].transform(lambda x: x.ewm(halflife=3, ignore_na=True).mean()).fillna(0) for c in ("tgt_sh", "car_sh")], 1)
    out = set(map(tuple, inj[inj.report_status.isin(["Out", "Doubtful"])][["season", "week", "gsis_id"]].values))
    R, own = np.zeros((len(d), 6)), d[["tgt_sh_s", "car_sh_s"]].fillna(0).values
    gid, pid, pos, week = d.game_id.values, d.gsis_id.values, d.pos.values, d.week.values
    for (_, s), x in d.groupby(["team", "season"], sort=False):
        ix = x.index.values
        order = list(dict.fromkeys(gid[ix]))
        by = {z: ix[gid[ix] == z] for z in order}
        for n, z in enumerate(order):
            last = {pid[i]: i for h in order[max(0, n - 3):n] for i in by[h]}
            r = np.array([i for q, i in last.items() if (s, week[by[z][0]], q) not in out], int)
            for i in by[z]:
                o = r[pid[r] != pid[i]]
                v, same, every = own[i], post[o[pos[o] == pos[i]]], post[o]
                R[i] = np.r_[1 + (same > v).sum(0), v + every.sum(0), same.max(0) if len(same) else [0, 0]]
    d[MATES] = R
    return d


def eligible(d, s):
    return d[ELIG[s](d) & (d.n_prev >= 1)].copy()


def fit(e, s, t0):
    w = .5 ** ((t0 - e.kick_ts) / DAY / RECENT[s]) if s in RECENT else None
    return lgb.LGBMRegressor(**PARAMS[s]).fit(e[COLS[s]], e[STATS[s]].clip(lower=0), sample_weight=w)


def walk(d, s, start=2021, block=4):
    """Expected stat lines, each block of four weeks forecast by a model fitted on earlier games."""
    e = eligible(d, s)
    e["mu"], blk = np.nan, e.season * 100 + (e.week - 1) // block
    for b in sorted(blk[e.season >= start].unique()):
        t0 = e.kick_ts[blk == b].min() - DAY
        e.loc[blk == b, "mu"] = fit(e[(e.kick_ts < t0) & ~e.future], s, t0).predict(e.loc[blk == b, COLS[s]])
    return e[e.mu.notna()]


def nearest(mu, y, x, T, k):
    """P(stat >= T) from the k past forecasts nearest in log mean. Same method as props.Tail, for many rows at once."""
    o = np.argsort(np.maximum(mu, .05), kind="stable")
    lm, y, x, k = np.log(np.maximum(mu, .05))[o], y[o], np.log(np.maximum(x, .05)), min(k, len(mu))
    a = np.clip(np.minimum(np.searchsorted(lm, x) - k // 2, len(lm) - k), 0, None)
    J = a[:, None] + np.arange(k)
    dist = abs(lm[J] - x[:, None])
    w = 1 - (dist / (dist.max(1, keepdims=True) + 1e-9)) ** 2 + 1e-3
    return ((w * (y[J] * np.exp(x[:, None] - lm[J]) >= np.asarray(T)[:, None] - .5)).sum(1) + .5) / (w.sum(1) + 1)


def tail(past, s, mu, pos, T):
    """past: earlier out-of-sample forecasts (mu, y, pos, starter). Returns P(stat >= T) for each row."""
    mu, pos, T = np.asarray(mu, float), np.asarray(pos), np.asarray(T, float)
    if s == "passyds":
        past = past[past.starter == 1]
        return nearest(past.mu.values, past.y.values, mu, T, 500)
    if s == "rec":
        return nearest(past.mu.values, past.y.values, mu, T, 1500)
    p = nearest(past.mu.values, past.y.values, mu, T, 1000)
    for z in np.unique(pos):
        a, m = past[past.pos == z], pos == z
        a = a if len(a) >= 300 else past
        p[m] = (p[m] + nearest(a.mu.values, a.y.values, mu[m], T[m], 500)) / 2
    return p

# ---------- frozen version


def cut_ts(g):
    return int(g.kick_ts[(g.season == CUT[0]) & (g.week == CUT[1])].min()) - DAY


def digest(past):
    return hashlib.sha256(past.round(4).to_csv(index=False).encode()).hexdigest()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_train(d):
    """Write the training rows once, in order, with a second copy. Returns the fingerprint."""
    if TRAIN.exists() or SPARE.exists():
        raise RuntimeError("the frozen training rows already exist and are never replaced")
    cols = list(dict.fromkeys(["game_id", "gsis_id", "season", "week", "kick_ts", "pos", "posn", "n_prev", "starter", *(c for s in STATS for c in COLS[s]), *STATS.values()]))
    TRAIN.parent.mkdir(parents=True, exist_ok=True)
    SPARE.parent.mkdir(parents=True, exist_ok=True)
    d.loc[before_cut(d) & ~d.future, cols].reset_index(drop=True).to_parquet(TRAIN)
    SPARE.write_bytes(TRAIN.read_bytes())
    return file_digest(TRAIN)


def frozen_train():
    """The saved training rows. Missing or changed rows stop the program: rebuilding them would quietly give a different model."""
    if not TRAIN.exists():
        raise RuntimeError(f"{TRAIN} is missing. Copy it back from {SPARE}. It must not be rebuilt.")
    if file_digest(TRAIN) != json.loads(REPORT.read_text())["frozen"]["train"]:
        raise RuntimeError(f"{TRAIN} is not the frozen file. Copy it back from {SPARE}.")
    return pd.read_parquet(TRAIN)


def frozen_means(s, rows, train=None):
    """Trees refitted from the saved rows every time: same data, same seed, same trees. No model file is ever loaded."""
    e = eligible(frozen_train() if train is None else train, s)
    return fit(e, s, e.kick_ts.max() + DAY).predict(rows[COLS[s]])


def expected(d, g, gids):
    """scan.py's likely players plus the expected starting quarterbacks it can miss."""
    from .scan import upcoming
    rows = upcoming(d, g, gids)
    have, add = set(zip(rows.game_id, rows.gsis_id)), []
    known = d[d.posn == 0].drop_duplicates("gsis_id", keep="last").set_index("gsis_id")
    for r in g[g.game_id.isin(gids)].itertuples():
        for t, o, q in ((r.home_team, r.away_team, r.home_qb_id), (r.away_team, r.home_team, r.away_qb_id)):
            if q in known.index and (r.game_id, q) not in have:
                add.append(dict(game_id=r.game_id, season=r.season, week=r.week, gsis_id=q, player=known.player[q], position="QB", team=t, opponent=o))
    return pd.concat([rows, pd.DataFrame(add)], ignore_index=True)


def chances(q):
    """q: rows with series, game_id, yes_sub_title and floor_strike, for games not yet played. Returns a copy with v2 (chance YES wins)
    and v2_why. v2 is empty when version 2 has no tested forecast, for example passing yards of a quarterback not expected to start."""
    from .features import build
    q = q.copy()
    q["v2"], q["v2_why"], train = np.nan, "", frozen_train()  # refuses here, before any forecast
    g = teams(load_games(reserved=True))
    left = g[g.game_id.isin(q.game_id) & g.margin.isna()].set_index("game_id")
    miss = Misses(g, np.inf)
    for i, r in q[~q.series.isin(list(PROP)) & q.game_id.isin(left.index)].iterrows():
        m = left.loc[r.game_id]
        if r.series == "KXNFLTOTAL":
            q.loc[i, ["v2", "v2_why"]] = miss.total(m.rt, r.floor_strike), f"Version 2 expects {m.rt:.0f} total points"
        elif r.series in ("KXNFLGAME", "KXNFLSPREAD") and (t := TEAM.get(r.yes_sub_title.split(" wins")[0].strip())) in (m.home_team, m.away_team):
            x = m.rm if t == m.home_team else -m.rm
            q.loc[i, ["v2", "v2_why"]] = miss.margin(x, 0 if r.series == "KXNFLGAME" else r.floor_strike), f"Version 2 expects {t} by {x:+.1f}"
    p = q[q.series.isin(list(PROP)) & q.game_id.isin(left.index)]
    if len(p):
        from .features import norm
        d = players(build(expected(build(), g, list(p.game_id.unique()))), g)
        past = pd.read_parquet(HOME / "past.parquet")
        if digest(past) != json.loads(REPORT.read_text())["frozen"]["past"]:
            raise RuntimeError("data/nfl_v2/past.parquet is not the frozen file")
        for series, x in p.groupby("series"):
            s = PROP[series]
            te = eligible(d[d.future & d.game_id.isin(x.game_id)], s)
            te = te[(te.posn != 0) | (te.starter == 1)]
            look = dict(zip(zip(te.game_id, te.key), zip(frozen_means(s, te, train), te.pos))) if len(te) else {}
            x = x.assign(hit=[look.get((a, norm(b.split(":")[0]))) for a, b in zip(x.game_id, x.yes_sub_title)])
            x = x[x.hit.notna()]
            if len(x):
                mu, pos = map(np.array, zip(*x.hit))
                q.loc[x.index, "v2"] = tail(past[past.stat == s], s, mu, pos, x.floor_strike + .5)
                q.loc[x.index, "v2_why"] = [f"Version 2 expects {m:.1f} {STATS[s].replace('_', ' ')}" for m in mu]
    return q

# ---------- scoring

MARGINS, TOTALS = [-16.5, -13.5, -9.5, -6.5, -3.5, -2.5, 2.5, 3.5, 6.5, 9.5, 13.5, 16.5], [33.5, 37.5, 41.5, 44.5, 47.5, 51.5, 55.5]
LINES = {"rec": [2, 3, 4, 5, 6, 7, 8], "recyds": [15, 25, 40, 50, 60, 70, 80, 100], "rshyds": [10, 25, 40, 50, 60, 70, 80, 100],
         "passyds": [150, 175, 200, 225, 250, 275, 300, 325]}
LEAST = {"rec": 1, "recyds": 8, "rshyds": 4, "passyds": 0}  # trailing average of players like those Kalshi lists


def gain(d, n=2000):
    """Share by which `new` cuts the Brier score of `old`, with a 95% range from resampling whole weeks."""
    a, b = (d.old - d.y) ** 2, (d.new - d.y) ** 2
    w = pd.DataFrame(dict(d=a - b, a=a, wk=d.wk)).groupby("wk").sum().values
    z = w[np.random.default_rng(11).integers(0, len(w), (n, len(w)))].sum(1)
    lo, hi = np.percentile(z[:, 0] / z[:, 1], [2.5, 97.5])
    return dict(gain=float(w[:, 0].sum() / w[:, 1].sum()), lo=float(lo), hi=float(hi), better=float((z[:, 0] > 0).mean()))


def quality(p, y):
    """Brier score, log loss, and the calibration line: slope above 1 is underconfident, intercept above 0 is too low."""
    p = np.clip(np.asarray(p, float), .002, .998)
    x, b = np.c_[np.ones(len(p)), np.log(p / (1 - p))], np.array([0., 1.])
    y = np.asarray(y, float)
    for _ in range(30):
        m = 1 / (1 + np.exp(-x @ b))
        b = b + np.linalg.solve((x.T * (m * (1 - m))) @ x + 1e-9 * np.eye(2), x.T @ (y - m))
    return dict(brier=float(((p - y) ** 2).mean()), log_loss=float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean()), slope=float(b[1]), intercept=float(b[0]))


def report(d):
    return dict(n=len(d), weeks=int(d.wk.nunique()), old=quality(d.old, d.y), new=quality(d.new, d.y), **gain(d))


def team_contracts(g, h, start):
    """Every scored team contract from `start` on: g is version 2, h the old ratings on the same games."""
    from .teams import over as old_over
    rows, h = [], h.set_index("game_id")
    past = h[h.margin.notna() & h.rm.notna()]
    for w, x in g[(g.season >= start) & g.margin.notna()].groupby("wk"):
        miss, p = Misses(g, x.kick_ts.min()), past[past.kick_ts < x.kick_ts.min() - DAY]
        em, et = (p.margin - p.rm).values, (p.points - p.rt).values
        for r in x.itertuples():
            o = h.loc[r.game_id]
            if r.margin != 0:
                rows.append((w, r.game_id, "Game winner", 0, old_over(em, o.rm, 0), miss.margin(r.rm, 0), r.margin > 0))
            rows += [(w, r.game_id, "Spread", k, old_over(em, o.rm, k), miss.margin(r.rm, k), r.margin > k) for k in MARGINS]
            rows += [(w, r.game_id, "Total points", k, old_over(et, o.rt, k), miss.total(r.rt, k), r.points > k) for k in TOTALS]
    return pd.DataFrame(rows, columns=["wk", "id", "type", "k", "old", "new", "y"]).astype({"y": float})


def player_contracts(e, was, s, start):
    """e: version 2 forecasts. was: the old out-of-sample forecasts (data/wf_*.parquet)."""
    y, out = STATS[s], []
    e = e.assign(y=e[y], wk=e.season * 100 + e.week).merge(was[["game_id", "gsis_id", "mu"]].rename(columns={"mu": "mu0"}), on=["game_id", "gsis_id"])
    e = e[before_cut(e)]
    e["mu0"] = e.mu0.clip(lower=.05)
    for w, x in e[e.season >= start].groupby("wk"):
        p = e[e.kick_ts < x.kick_ts.min() - DAY]
        a = x[f"{y}_s"]
        x = x[(a >= LEAST[s]) & ((x.starter == 1) | (s != "passyds"))]
        for k in LINES[s]:
            z = x[(k / x[f"{y}_s"].clip(lower=.01)).between(.4, 2.5)]
            if len(z):
                t = np.full(len(z), float(k))
                out.append(pd.DataFrame(dict(wk=w, id=z.game_id + z.gsis_id, type=s, k=k, old=nearest(p.mu0.values, p.y.values, z.mu0.values, t, 500), new=tail(p, s, z.mu, z.pos, t), y=(z.y >= k).astype(float))))
    return pd.concat(out)


def old_ratings():
    """The old team ratings, unchanged, with the reserved weeks removed before they run."""
    from . import teams as T
    real = T.games
    T.games = lambda: (lambda x: x[before_cut(x)])(real())
    try:
        return T.ratings()
    finally:
        T.games = real


def everything():
    g, d = teams(load_games()), pd.read_parquet(DATA / "features.parquet")
    d = players(d[before_cut(d)], g)
    return g, d, {s: walk(d, s) for s in STATS}


def kalshi(g, ws):
    """Old, new and Kalshi's midpoint on the project's existing quotes one hour before kickoff, 2025 and 2026 weeks 1 to 9."""
    from .evaluate import NAMES, load
    from .features import norm
    q = load()
    q = q[before_cut(q) & q.y.isin([0, 1])].copy()
    q["new"], q["wk"], gi = np.nan, q.season * 100 + q.week, g.set_index("game_id")
    for w, x in q.groupby("wk"):
        t0 = gi.kick_ts[(gi.wk == w)].min()
        miss = Misses(g, t0)
        for r in x[~x.series.isin(list(PROP))].itertuples():
            m = gi.loc[r.game_id]
            q.loc[r.Index, "new"] = miss.total(m.rt, r.floor_strike) if r.series == "KXNFLTOTAL" else miss.margin(m.rm if r.who == m.home_team else -m.rm, 0 if r.series == "KXNFLGAME" else r.floor_strike)
        for series, z in x[x.series.isin(list(PROP))].groupby("series"):
            e = ws[PROP[series]]
            p = e[e.kick_ts < t0 - DAY].assign(y=lambda v: v[STATS[PROP[series]]])
            now = e[e.season * 100 + e.week == w].drop_duplicates(["game_id", "key"]).set_index(["game_id", "key"])
            z = z[[k in now.index for k in zip(z.game_id, z.who)]]
            n = now.loc[list(zip(z.game_id, z.who))]
            q.loc[z.index, "new"] = np.where((n.posn == 0) & (n.starter == 0), np.nan, tail(p, PROP[series], n.mu, n.pos, z.floor_strike + .5))
    q = q[q.new.notna() & ((q.series != "KXNFLGAME") | (q.who == q.home_team))]  # both sides of a winner market are one bet
    out = {}
    for s, name in NAMES.items():
        x = q[q.series == s]
        r = dict(n=len(x), games=int(x.game_id.nunique()), old=quality(x.model, x.y), new=quality(x.new, x.y), kalshi=quality(x.mid, x.y))
        r["new_v_old"], r["new_v_kalshi"], r["old_v_kalshi"] = (gain(x.assign(old=x[a], new=x[b])) for a, b in (("model", "new"), ("mid", "new"), ("mid", "model")))
        out[name] = r
    return out, q


def main(what):
    rep = json.loads(REPORT.read_text()) if REPORT.exists() else {}
    HOME.mkdir(exist_ok=True)
    if what == "confirm":
        if "confirm" in rep:
            sys.exit("The confirmation block was already scored. New ideas need new games.")
        g, d, ws = everything()
        c = [team_contracts(g, old_ratings(), 2025)]
        c += [player_contracts(ws[s], pd.read_parquet(DATA / f"wf_{s}.parquet"), s, 2025) for s in STATS]
        c = pd.concat(c)
        rep["confirm"] = {t: report(x) for t, x in c.groupby("type")}
        rep["kalshi"], q = kalshi(g, ws)
        c.to_parquet(HOME / "confirm.parquet")
        q[["ticker", "series", "game_id", "wk", "who", "floor_strike", "bid", "ask", "mid", "model", "new", "y"]].to_parquet(HOME / "kalshi.parquet")
    elif what == "freeze":
        if "frozen" in rep:
            sys.exit("Already frozen. Freezing again would make a different model and restart the live test.")
        g, d, ws = everything()
        past = pd.concat([e.assign(stat=s, y=e[STATS[s]])[["stat", "game_id", "gsis_id", "kick_ts", "pos", "starter", "mu", "y"]] for s, e in ws.items()], ignore_index=True)
        past.to_parquet(HOME / "past.parquet")
        saved = save_train(d)
        t = pd.read_parquet(TRAIN)
        demo = {s: {k: round(float(v), 3) for k, v in zip(e.gsis_id, frozen_means(s, e, t))} for s in STATS for e in [eligible(t[(t.season == 2026) & (t.week == 9)], s).head(8)]}
        gm = g[g.wk == 202609]
        rep["frozen"] = dict(cut=list(CUT), settings=SET, params=PARAMS, recent=RECENT, past=digest(past), train=saved, players=demo,
                             teams={r.game_id: [round(r.rm, 3), round(r.rt, 3)] for r in gm.itertuples()})
    else:
        sys.exit(__doc__)
    REPORT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep.get(what) if what == "confirm" else rep["frozen"]["past"], indent=1))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
