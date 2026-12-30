"""Reproducible accuracy metrics on out-of-sample forecasts: python -m kalshiquant.metrics
Every model figure sits next to a simple baseline and, where one exists, the market. Describes models; changes and selects nothing."""
import json, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score
from .config import DATA, ROOT
from .features import STATS

NAMES = dict(rec="Receptions", recyds="Receiving yards", rshyds="Rushing yards", passyds="Passing yards")
SINCE, LAST, V2_SINCE = 2023, 202609, 202501  # seasons 2023 to 2026 week 9; later NFL weeks stay reserved


def ratio_ci(a, b, group, n=2000):
    """1 - sum(a)/sum(b) with a 95% range, resampling whole groups."""
    g = pd.DataFrame(dict(a=np.asarray(a, float), b=np.asarray(b, float), g=np.asarray(group))).groupby("g").sum().values
    i = np.random.default_rng(7).integers(0, len(g), (n, len(g)))
    s = g[i].sum(1)
    return [float(x) for x in (1 - g[:, 0].sum() / g[:, 1].sum(), *np.percentile(1 - s[:, 0] / s[:, 1], [2.5, 97.5]))]


def ece(p, y, bins=10):
    """Average gap between forecast chance and how often it happened."""
    b = np.minimum((np.asarray(p) * bins).astype(int), bins - 1)
    d = pd.DataFrame(dict(b=b, p=p, y=y)).groupby("b").agg(n=("y", "size"), p=("p", "mean"), y=("y", "mean"))
    return float((d.n * (d.p - d.y).abs()).sum() / d.n.sum())


def props(stat):
    e = pd.read_parquet(DATA / f"wf_{stat}.parquet")
    wk = e.season * 100 + e.week
    e, wk = e[(e.season >= SINCE) & (wk <= LAST)], wk[(e.season >= SINCE) & (wk <= LAST)]
    y, base = e[STATS[stat]], e[f"{STATS[stat]}_l"].fillna(0)
    m, b = (y - e.mu).abs(), (y - base).abs()
    return dict(n=len(e), weeks=int(wk.nunique()), mae=float(m.mean()), baseline_mae=float(b.mean()), better=ratio_ci(m, b, wk),
                mse_better=ratio_ci((y - e.mu) ** 2, (y - base) ** 2, wk), corr=float(np.corrcoef(e.mu, y)[0, 1]))


def props_v2(stat, starters=False):
    """Version 2 beside the old model and the baseline, on the same player-games: 2025 to 2026 week 9, which no version 2 choice used."""
    e = pd.read_parquet(DATA / f"wf_{stat}.parquet")
    e = e.assign(base=e[f"{STATS[stat]}_l"].fillna(0), wk=e.season * 100 + e.week)[["game_id", "gsis_id", "wk", "mu", "base"]]
    v = pd.read_parquet(DATA / "nfl_v2" / "past.parquet").query("stat == @stat")
    d = v.merge(e, on=["game_id", "gsis_id"], suffixes=("_v2", "_old"), validate="one_to_one")
    d = d[(d.wk >= V2_SINCE) & (d.wk <= LAST)]
    if stat == "passyds" and starters:  # version 2 knows who starts, the baseline does not, so backups flatter it
        d = d[d.starter == 1]
    m, o, b = ((d.y - d[k]).abs() for k in ("mu_v2", "mu_old", "base"))
    return dict(n=len(d), weeks=int(d.wk.nunique()), mae=float(m.mean()), old_mae=float(o.mean()), baseline_mae=float(b.mean()), better=ratio_ci(m, b, d.wk), over_old=ratio_ci(m, o, d.wk))


def winners_v2():
    from .teams import ratings
    d = pd.read_parquet(DATA / "nfl_v2" / "confirm.parquet").query("type == 'Game winner'")
    line = ratings().drop_duplicates("game_id").set_index("game_id").spread_line
    d = d[(d.wk >= V2_SINCE) & (d.wk <= LAST)].assign(line=lambda x: x.id.map(line))
    d = d[d.line.notna()]
    hit = lambda p: float(((p > 0) == (d.y == 1)).mean())
    return dict(n=len(d), accuracy=hit(d.new - .5), old=hit(d.old - .5), home_team=float(d.y.mean()), closing_line=hit(d.line))


def chances_v2():
    """Brier error of version 2, the old model and Kalshi's midpoint an hour before kickoff, on the same contracts."""
    d = pd.read_parquet(DATA / "nfl_v2" / "kalshi.parquet")
    d = d[(d.wk >= V2_SINCE) & (d.wk <= LAST)]
    out = {}
    for s, x in [("All", d), *d.groupby("series")]:
        v, o, k = ((x[c] - x.y) ** 2 for c in ("new", "model", "mid"))
        out[s] = dict(n=len(x), games=int(x.game_id.nunique()), brier=float(v.mean()), old_brier=float(o.mean()), kalshi_brier=float(k.mean()), auc=float(roc_auc_score(x.y, x.new)),
                      kalshi_auc=float(roc_auc_score(x.y, x.mid)), ece=ece(x.new, x.y), over_old=ratio_ci(v, o, x.game_id), vs_kalshi=ratio_ci(v, k, x.game_id))
    return out


def crypto_v2():
    """The retuned formula and the old one on December 6 to 15, fitted only on earlier days. Nothing from December 16 on is read."""
    from . import crypto_v2 as C
    tab, x = C.load()
    te = x[x.open >= C.CONF]
    p = {n: np.asarray(C.predict(te, C.SPECS[s], C.fit(tab, x, C.SPECS[s], C.CONF)), float) for n, s in (("new", C.CHOICE), ("old", C.OLD))}
    out = {}
    for c in C.COINS:
        i = (te.coin == c).values
        y = te.y.values[i]
        b = {n: (v[i] - y) ** 2 for n, v in p.items()}
        out[c] = dict(n=int(i.sum()), windows=int(te.ticker[i].nunique()), auc=float(roc_auc_score(y, p["new"][i])), old_auc=float(roc_auc_score(y, p["old"][i])), ece=ece(p["new"][i], y),
                      accuracy=float(((p["new"][i] > .5) == (y == 1)).mean()), over_old=ratio_ci(b["new"], b["old"], te.ts.values[i] // 21600))
    return out


def winners():
    from .teams import ratings
    g = ratings()
    g = g[(g.season >= SINCE) & (g.season * 100 + g.week <= LAST) & g.rm.notna() & g.margin.notna() & (g.margin != 0) & g.spread_line.notna()]
    hit = lambda p: float(((p > 0) == (g.margin > 0)).mean())
    return dict(n=len(g), accuracy=hit(g.rm), home_team=float((g.margin > 0).mean()), closing_line=hit(g.spread_line),
                margin_mae=float((g.margin - g.rm).abs().mean()), closing_mae=float((g.margin - g.spread_line).abs().mean()))


def crypto(coin):
    """The formula exactly as fixed before its final test, on that test's windows."""
    from .crypto import END, FINAL, forecast, panel
    x = panel(coin, END)
    tr, te = x[x.close <= FINAL], x[x.close > FINAL].copy()
    te["p"] = forecast(tr, te, "formula alone")
    y, blk = te.y, te.close // 21600
    prior = tr.groupby("k").y.mean()
    side = te.px / te.strike > 1
    rate = tr.assign(s=tr.px / tr.strike > 1).groupby(["k", "s"]).y.mean()
    simple = np.array([rate[(k, s)] for k, s in zip(te.k, side)])  # which side of the target the price is on now
    b = lambda p: (np.asarray(p) - y.values) ** 2
    return dict(n=len(te), windows=int(te.ticker.nunique()), accuracy=float(((te.p > .5) == (y == 1)).mean()), simple_accuracy=float(((simple > .5) == (y == 1)).mean()),
                kalshi_accuracy=float(((te.mid > .5) == (y == 1)).mean()), auc=float(roc_auc_score(y, te.p)), kalshi_auc=float(roc_auc_score(y, te.mid)), ece=ece(te.p, y), kalshi_ece=ece(te.mid, y),
                brier=float(b(te.p).mean()), kalshi_brier=float(b(te.mid).mean()), simple_brier=float(b(simple).mean()),
                vs_coin_flip=ratio_ci(b(te.p), b(te.k.map(prior)), blk), vs_simple=ratio_ci(b(te.p), b(simple), blk), vs_kalshi=ratio_ci(b(te.p), b(te.mid), blk))


def scale():
    n = lambda f: len(pd.read_parquet(f))
    c = [n(f) for f in (DATA / "kalshi" / "candles").glob("*.parquet")]
    return dict(nfl_contracts_listed=n(DATA / "kalshi" / "markets.parquet"), nfl_contracts_priced=int(pd.concat([pd.read_parquet(f, columns=["ticker"]) for f in (DATA / "kalshi" / "candles").glob("*.parquet")]).ticker.nunique()), nfl_candles=sum(c), crypto_windows=n(DATA / "crypto" / "windows.parquet"), crypto_quotes=n(DATA / "crypto" / "quotes.parquet"),
                nfl_final_bets=json.loads((ROOT / "reports" / "results.json").read_text())["pooled"]["n"])


def main():
    with ProcessPoolExecutor(4) as ex:
        p = {k: ex.submit(props, k) for k in NAMES}
        w, c, s = ex.submit(winners), {k: ex.submit(crypto, k) for k in ("BTC", "ETH")}, ex.submit(scale)
        v2 = {k: ex.submit(props_v2, k) for k in NAMES}
        q2, w2, k2, c2 = ex.submit(props_v2, "passyds", True), ex.submit(winners_v2), ex.submit(chances_v2), ex.submit(crypto_v2)
        out = dict(ts=time.time(), props={NAMES[k]: v.result() for k, v in p.items()}, winners=w.result(), crypto={k: v.result() for k, v in c.items()}, scale=s.result(),
                   v2=dict(props={NAMES[k]: v.result() for k, v in v2.items()}, starting_quarterbacks=q2.result(), winners=w2.result(), chances=k2.result(), crypto=c2.result()))
    (ROOT / "reports" / "metrics.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
