"""Reproducible accuracy metrics on out-of-sample forecasts: python -m kalshiquant.metrics
Every model figure sits next to a simple baseline and, where one exists, the market. Describes models; changes and selects nothing."""
import json, time
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
from sklearn.metrics import roc_auc_score
from .config import DATA, ROOT
from .features import STATS

NAMES = dict(rec="Receptions", recyds="Receiving yards", rshyds="Rushing yards", passyds="Passing yards")
SINCE, LAST = 2023, 202609  # seasons 2023 to 2026 week 9; later NFL weeks stay reserved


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
        out = dict(ts=time.time(), props={NAMES[k]: v.result() for k, v in p.items()}, winners=w.result(), crypto={k: v.result() for k, v in c.items()}, scale=s.result())
    (ROOT / "reports" / "metrics.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
