"""Score forecasts and simulated trades under the plan in docs/EXPERIMENT_LOG.md.
python -m kalshiquant.evaluate          validation only
python -m kalshiquant.evaluate --final  also scores the held-out weeks, for the chosen variants only"""
import json, sys, time, warnings
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from .config import DATA, ROOT, STATE
from .fees import fee
warnings.filterwarnings("ignore")
NAMES = {"KXNFLGAME": "Game winner", "KXNFLSPREAD": "Spread", "KXNFLTOTAL": "Total points", "KXNFLREC": "Receptions",
         "KXNFLRECYDS": "Receiving yards", "KXNFLRSHYDS": "Rushing yards", "KXNFLPASSYDS": "Passing yards"}
STAKE, THR, MIN_TRADES = 50.0, (.02, .04, .06), 100
KINDS = ("recalibrated price", "model alone", "price + model")
lg = lambda p: np.log(np.clip(p, .005, .995) / (1 - np.clip(p, .005, .995)))


def load(path=DATA / "dataset_1h.parquet"):
    q = pd.read_parquet(path)
    q = q[(q.bid > 0) & (q.ask < 1) & (q.ask > q.bid) & (q.spread <= .10 + 1e-9) & q.model.notna() & q.y.notna()].copy()
    q["period"] = np.where(q.season == 2025, "fit", np.where(q.week <= 9, "validation", "final"))
    return q


def design(q, kind):
    a = lg(q.mid.values)
    return a[:, None] if kind == "recalibrated price" else np.c_[a, lg(q.model.values) - a]


def forecast(tr, te, kind):
    if kind == "model alone":
        return te.model.values
    b = tr[tr.y.isin([0, 1])]
    return LogisticRegression(C=1.0).fit(design(b, kind), b.y).predict_proba(design(te, kind))[:, 1]


def trades(te, p, thr):
    """Taker orders only: YES at the ask, NO at one minus the bid. One per player-stat or game-market."""
    t = te.assign(p=p)
    out = []
    for side, price, prob, win in (("yes", t.ask, t.p, t.y), ("no", 1 - t.bid, 1 - t.p, 1 - t.y)):
        out.append(pd.DataFrame({"ticker": t.ticker, "game_id": t.game_id, "who": t.who, "series": t.series, "kick_ts": t.kick_ts,
                                 "side": side, "price": price, "prob": prob, "win": win}))
    o = pd.concat(out)
    o["ev"] = o.prob - o.price - .07 * o.price * (1 - o.price)
    o = o[(o.ev > thr) & o.price.between(.03, .97)].sort_values("ev", ascending=False)
    grp = np.where(o.series.isin(["KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL"]), "", o.who)
    o = o.assign(grp=grp).drop_duplicates(["game_id", "series", "grp"])
    o["qty"] = np.floor(STAKE / o.price)
    o["cost"] = o.qty * o.price + [fee(a, b) for a, b in zip(o.price, o.qty)]
    o["pnl"] = o.qty * o.win - o.cost
    return o


def boot(num, den, game, n=2000):
    """95% interval of sum(num)/sum(den), resampling whole games."""
    d = pd.DataFrame({"a": np.asarray(num, float), "b": np.asarray(den, float), "g": np.asarray(game)}).groupby("g").sum()
    if len(d) < 5:
        return float("nan"), float("nan")
    i = np.random.default_rng(11).integers(0, len(d), (n, len(d)))
    r = d.a.values[i].sum(1) / d.b.values[i].sum(1)
    return tuple(float(x) for x in np.percentile(r, [2.5, 97.5]))


def score(te, p):
    t = te.assign(p=p)
    t = t[t.y.isin([0, 1])]
    if t.series.iloc[0] == "KXNFLGAME":
        t = t[t.who == t.home_team]  # the two sides of one game are the same bet
    bm, bp, bo = [(x - t.y) ** 2 for x in (t.mid, t.p, t.model)]
    lo, hi = boot(bm - bp, bm, t.game_id)
    return dict(n=len(t), games=int(t.game_id.nunique()), market=float(bm.mean()), model=float(bo.mean()), combined=float(bp.mean()),
                gain=float(1 - bp.sum() / bm.sum()), lo=lo, hi=hi)


def main(final=False):
    lock = ROOT / "reports" / "results.json"
    done = lock.exists() and json.loads(lock.read_text())["final"]
    if final and done:
        sys.exit("The held-out weeks were already scored. New ideas need new data.")
    q = load()
    rows, scores, chosen, curves = [], [], {}, []
    for s, name in NAMES.items():
        d = q[q.series == s]
        tr, va, te = [d[d.period == x] for x in ("fit", "validation", "final")]
        if len(tr) < 100 or len(va) < 50:
            print("skip", name, len(tr), len(va))
            continue
        best = None
        for k in KINDS:
            p = forecast(tr, va, k)
            sc = score(va, p)
            if k == "price + model":
                scores.append(dict(series=f"{name}, validation", **sc))
            print(f"{name:16s} {k:19s} n={sc['n']:5d} market={sc['market']:.4f} model={sc['model']:.4f} this={sc['combined']:.4f} gain={sc['gain']:+.2%} [{sc['lo']:+.2%},{sc['hi']:+.2%}]")
            for th in THR:
                o = trades(va, p, th)
                if not len(o):
                    continue
                roi = o.pnl.sum() / o.cost.sum()
                lo, hi = boot(o.pnl, o.cost, o.game_id)
                rows.append(dict(name=f"{name}, {k}, over {th * 100:.0f}¢", period="Validation", n=len(o), net=float(o.pnl.sum()), roi=float(roi), lo=lo, hi=hi))
                print(f"    >{th:.2f} trades={len(o):4d} net={o.pnl.sum():8.0f} roi={roi:+.1%} [{lo:+.1%},{hi:+.1%}]")
                if len(o) >= MIN_TRADES and (best is None or roi > best[0]):
                    best = (roi, k, th)
        chosen[s] = best and dict(kind=best[1], thr=best[2], val_roi=float(best[0]), passed=False)
        if final and best:
            old = pd.concat([tr, va])
            p = forecast(old, te, best[1])
            scores.append(dict(series=f"{name}, final test", **score(te, forecast(old, te, "price + model"))))
            o = trades(te, p, best[2])
            roi, (lo, hi) = (o.pnl.sum() / o.cost.sum(), boot(o.pnl, o.cost, o.game_id)) if len(o) else (0, (np.nan, np.nan))
            rows.append(dict(name=f"{name}, {best[1]}, over {best[2] * 100:.0f}¢", period="Final test", n=len(o), net=float(o.pnl.sum()), roi=float(roi), lo=lo, hi=hi))
            chosen[s]["passed"] = bool(lo > 0)
            chosen[s].update(test_roi=float(roi), test_lo=lo, test_hi=hi, test_n=len(o))
            curves.append(o)
            print(f"FINAL {name} {best[1]} >{best[2]} trades={len(o)} net={o.pnl.sum():.0f} roi={roi:+.1%} [{lo:+.1%},{hi:+.1%}]")
    b = q[q.y.isin([0, 1]) & ((q.period != "final") | final)]
    b = b.assign(bin=np.minimum((b.mid * 10).astype(int), 9))
    calib = [dict(name="Kalshi price", points=[dict(p=float(g.mid.mean()), obs=float(g.y.mean()), n=len(g)) for _, g in b.groupby("bin")])]
    out = dict(ts=time.time(), final=final, scores=scores, trades=sorted(rows, key=lambda r: (r["period"] != "Final test", -r["roi"])), calib=calib, chosen=chosen,
               scores_note="Brier score, lower is better. The improvement compares price + model with the Kalshi price alone.")
    if curves and sum(map(len, curves)):
        c = pd.concat(curves).sort_values("kick_ts")
        day = c.groupby(c.kick_ts // 86400 * 86400).pnl.sum().cumsum()
        out["pnl"] = [dict(name="All chosen strategies", points=[dict(t=int(t), cum=float(v)) for t, v in day.items()])]
        out["pnl_note"] = "Held-out weeks, $50 per trade, buying at the quoted ask with exact fees."
        lo, hi = boot(c.pnl, c.cost, c.game_id)
        out["pooled"] = dict(n=len(c), net=float(c.pnl.sum()), roi=float(c.pnl.sum() / c.cost.sum()), lo=lo, hi=hi)
        print("POOLED FINAL", out["pooled"])
    ok = [NAMES[s] for s, v in chosen.items() if v and v["passed"]]
    if not final:
        out["verdict"], out["text"] = "Validation only so far", "The final weeks have not been scored yet."
    elif ok:
        out["verdict"], out["text"] = "Some markets passed: " + ", ".join(ok), "These cleared fees on held-out weeks with the whole 95% range above zero. Paper trading has to confirm it before it means anything for real money."
    else:
        out["verdict"], out["text"] = "No proven edge yet", "No market type made money after fees with enough certainty on the held-out weeks, so the system recommends no trades."
    if final:
        out["tiles"] = [["Held-out trades", f"{out['pooled']['n']:,}"], ["Return on stake", f"{out['pooled']['roi']:+.1%}"], ["95% range", f"{out['pooled']['lo']:+.1%} to {out['pooled']['hi']:+.1%}"]] if "pooled" in out else []
    clean = json.loads(json.dumps(out), parse_constant=lambda x: None)
    (STATE / ("validation.json" if done else "results.json")).write_text(json.dumps(clean))


if __name__ == "__main__":
    main("--final" in sys.argv)
