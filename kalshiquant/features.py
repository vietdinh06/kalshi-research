"""Point-in-time player-game features. Every rolling value uses earlier games only (shift before ewm)."""
import re, unicodedata
import numpy as np
import pandas as pd
from .config import RAW

SEASONS = range(2019, 2027)
STATS = {"rec": "receptions", "recyds": "receiving_yards", "rshyds": "rushing_yards", "passyds": "passing_yards"}
USE = ["receptions", "receiving_yards", "targets", "receiving_air_yards", "carries", "rushing_yards",
       "attempts", "completions", "passing_yards"]


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s.replace("-", " "))
    return re.sub(r"\s+(jr|sr|ii|iii|iv|v)$", "", s.strip()).replace(" ", "")


def games():
    g = pd.read_csv(RAW / "games.csv", low_memory=False)
    g = g[g.season.isin(SEASONS)].copy()
    g["kick"] = (pd.to_datetime(g.gameday + " " + g.gametime.fillna("13:00"))
                 .dt.tz_localize("America/New_York").dt.tz_convert("UTC").dt.tz_localize(None))
    g["kick_ts"] = (g.kick - pd.Timestamp(0)) // pd.Timedelta(seconds=1)
    return g


def _ewm(df, keys, cols, hl):
    g = df.groupby(keys, sort=False)[cols]
    return g.transform(lambda x: x.shift(1).ewm(halflife=hl, ignore_na=True).mean())


def build(upcoming=None):
    """One row per player-game with an offensive snap. `upcoming`: optional rows to score
    (gsis_id, name, position, team, opponent, game_id, season, week); their stats stay NaN."""
    g = games()
    ids = pd.read_parquet(RAW / "players.parquet")[["gsis_id", "pfr_id"]].dropna().drop_duplicates("pfr_id")
    sn = pd.concat([pd.read_parquet(RAW / f"snaps_{y}.parquet") for y in SEASONS])
    sn = sn[(sn.offense_snaps > 0) & sn.position.isin(["QB", "RB", "FB", "WR", "TE", "HB"])]
    sn = sn.merge(ids, left_on="pfr_player_id", right_on="pfr_id")
    st = pd.concat([pd.read_parquet(RAW / f"player_week_{y}.parquet") for y in SEASONS])
    base = sn[["game_id", "season", "week", "gsis_id", "player", "position", "team", "opponent", "offense_pct"]]
    d = base.merge(st[["game_id", "player_id"] + USE], left_on=["game_id", "gsis_id"],
                   right_on=["game_id", "player_id"], how="left").drop(columns="player_id")
    d[USE] = d[USE].fillna(0)
    d["future"] = False
    if upcoming is not None and len(upcoming):
        d = pd.concat([d, upcoming.assign(future=True)], ignore_index=True)
    d = d.merge(g[["game_id", "kick_ts", "home_team", "spread_line", "total_line"]], on="game_id")
    d = d.drop_duplicates(["game_id", "gsis_id"]).sort_values(["kick_ts", "game_id"]).reset_index(drop=True)
    d["home"] = (d.team == d.home_team).astype(int)
    d["pos"] = d.position.replace({"FB": "RB", "HB": "RB"})
    # spread_line is home margin expected by the sportsbook; flip to the player's side
    d["line"] = np.where(d.home == 1, d.spread_line, -d.spread_line)
    team = d.groupby(["team", "game_id"], as_index=False).agg(
        kick_ts=("kick_ts", "first"), t_tgt=("targets", "sum"), t_car=("carries", "sum"), t_att=("attempts", "sum"),
        fut=("future", "max")).sort_values("kick_ts")
    team.loc[team.fut, ["t_tgt", "t_car", "t_att"]] = np.nan
    team[["e_t_tgt", "e_t_car", "e_t_att"]] = _ewm(team, "team", ["t_tgt", "t_car", "t_att"], 6)
    d = d.merge(team[["team", "game_id", "t_tgt", "t_car", "e_t_tgt", "e_t_car", "e_t_att"]], on=["team", "game_id"])
    d["tgt_sh"] = d.targets / d.t_tgt.clip(lower=1)
    d["car_sh"] = d.carries / d.t_car.clip(lower=1)
    d = d.sort_values(["kick_ts", "game_id"]).reset_index(drop=True)
    cols = USE + ["tgt_sh", "car_sh", "offense_pct"]
    for hl, tag in ((3, "s"), (10, "l")):
        d[[f"{c}_{tag}" for c in cols]] = _ewm(d, "gsis_id", cols, hl)
    d["n_prev"] = d.groupby("gsis_id").cumcount()
    d["gap_days"] = d.groupby("gsis_id").kick_ts.diff() / 86400
    d["new_team"] = (d.team != d.groupby("gsis_id").team.shift(1)).astype(int)
    # what the opponent has allowed to this position, earlier games only
    al = d.groupby(["opponent", "pos", "game_id"], as_index=False).agg(
        kick_ts=("kick_ts", "first"), fut=("future", "max"), **{f"al_{k}": (v, "sum") for k, v in STATS.items()}).sort_values("kick_ts")
    ac = [f"al_{k}" for k in STATS]
    al.loc[al.fut, ac] = np.nan
    al[ac] = _ewm(al, ["opponent", "pos"], ac, 8)
    d = d.merge(al[["opponent", "pos", "game_id"] + ac], on=["opponent", "pos", "game_id"])
    # share of usual targets and carries belonging to teammates ruled out on the final injury report
    inj = pd.concat([pd.read_parquet(RAW / f"injuries_{y}.parquet") for y in SEASONS])
    out = inj[inj.report_status.isin(["Out", "Doubtful"])][["season", "week", "team", "gsis_id"]].drop_duplicates()
    hist = d[["gsis_id", "kick_ts", "tgt_sh_s", "car_sh_s"]].dropna().sort_values("kick_ts")
    wk = d.groupby(["season", "week", "team"], as_index=False).kick_ts.first()
    out = out.merge(wk, on=["season", "week", "team"]).sort_values("kick_ts")
    out = pd.merge_asof(out, hist, on="kick_ts", by="gsis_id", tolerance=120 * 86400, allow_exact_matches=False)
    vac = out.groupby(["season", "week", "team"], as_index=False).agg(vac_tgt=("tgt_sh_s", "sum"), vac_car=("car_sh_s", "sum"))
    d = d.merge(vac, on=["season", "week", "team"], how="left").fillna({"vac_tgt": 0, "vac_car": 0})
    q = inj[inj.report_status == "Questionable"][["season", "week", "gsis_id"]].drop_duplicates().assign(quest=1)
    d = d.merge(q, on=["season", "week", "gsis_id"], how="left").fillna({"quest": 0})
    d["posn"] = d.pos.map({"QB": 0, "RB": 1, "WR": 2, "TE": 3})
    d["key"] = d.player.map(norm)
    return d.sort_values(["kick_ts", "game_id"]).reset_index(drop=True)


FEATS = ([f"{c}_{t}" for c in USE + ["tgt_sh", "car_sh", "offense_pct"] for t in "sl"]
         + ["e_t_tgt", "e_t_car", "e_t_att", "n_prev", "gap_days", "new_team", "home", "week", "posn",
            "vac_tgt", "vac_car", "quest", "line", "total_line"])
