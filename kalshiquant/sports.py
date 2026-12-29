"""Price-only test on other sports, under the plan in docs/EXPERIMENT_LOG.md.
python -m kalshiquant.sports fetch | final"""
import hashlib, json, re, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
from .config import KALSHI, ROOT, STATE
from .evaluate import boot, forecast
from .fees import fee
from .ingest import flat
from .kalshi import Kalshi

MARKETS, QUOTES, OUT = KALSHI / "other_markets.parquet", KALSHI / "other_quotes.parquet", ROOT / "reports" / "sports.json"
SPLIT = pd.Timestamp("2026-12-08", tz="UTC").timestamp()
THR, STAKE, TYPES = .01, 50.0, 25
PLAYER = re.compile(r"(PTS|REB|AST|3PT|GOAL)$")


def sample():
    m = pd.read_parquet(MARKETS)
    m["exp"] = (pd.to_datetime(m.expected_expiration_time, format="ISO8601") - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)
    m["y"] = pd.to_numeric(m.settlement_value_dollars, errors="coerce")
    m["league"] = m.series.str.extract(r"KX(NBA|NHL|NCAAMB|NCAAWB|NCAAF|EPL|UCL)")[0]
    m["game_id"] = m.league + "-" + m.event_ticker.str.split("-").str[1]
    # Some types list a later expiry than others for the same game, so the earliest one marks the start (+3 h).
    m["listed"], m["exp"] = m.exp, m.groupby("game_id").exp.transform("min")
    ts = lambda c: (pd.to_datetime(m[c], format="ISO8601") - pd.Timestamp(0, tz="UTC")) / pd.Timedelta(seconds=1)
    op, end = ts("open_time"), ts("close_time")
    # A winner settled under 1.5 h after the assumed start means the start time is wrong: drop the whole game.
    bad = set(m.game_id[m.series.str.endswith("GAME") & (end < m.exp - 1.5 * 3600)])
    m = m[(op < m.exp - 4 * 3600) & (m.league != "NCAAF") & ~m.game_id.isin(bad)].copy()
    isp = m.series.str.contains(PLAYER)
    m["who"] = np.where(isp, m.yes_sub_title.str.split(":").str[0], "")
    m["h"] = [hashlib.sha256(t.encode()).hexdigest()[:12] for t in m.ticker]
    rank = m.groupby(["event_ticker", "who"]).h.rank(method="first")
    cap = np.where(isp, 1, np.where(m.series.str.contains("SPREAD|TOTAL"), 4, 99))
    return m[rank <= cap]


def fetch():
    m, api, old = sample(), Kalshi(8), None
    if QUOTES.exists():  # keep quotes that are already right for the current decision time
        old = m[["ticker", "exp"]].merge(pd.read_parquet(QUOTES), on="ticker")
        old = old[(old.end_ts <= old.exp - 4 * 3600) & (old.end_ts > old.exp - 5 * 3600)].drop(columns="exp")
        m = m[~m.ticker.isin(old.ticker)]
    jobs = [(int(e), g.ticker.tolist()[i:i + 50]) for e, g in m.groupby("exp") for i in range(0, len(g), 50)]
    print(len(m), "contracts", len(jobs), "requests", flush=True)

    def run(j):
        e, ts = j
        r = api.get("/markets/candlesticks", market_tickers=",".join(ts), start_ts=e - 10 * 3600, end_ts=e - 4 * 3600, period_interval=60) or {"markets": []}
        rows = []
        for mk in r["markets"]:
            c = [x for x in flat(mk["market_ticker"], mk["candlesticks"]) if x[1] <= e - 4 * 3600]
            if c:
                rows.append(max(c, key=lambda x: x[1]))
        return rows

    out, t0 = [], time.time()
    with ThreadPoolExecutor(12) as ex:
        for i, r in enumerate(ex.map(run, jobs)):
            out += r
            if i % 200 == 199:
                print(i + 1, "/", len(jobs), len(out), "quotes", round(time.time() - t0), "s", flush=True)
    pd.concat([old, pd.DataFrame(out, columns="ticker end_ts bid ask last volume oi".split())]).to_parquet(QUOTES)
    print("DONE", len(out), flush=True)


def load():
    q = sample().merge(pd.read_parquet(QUOTES), on="ticker")
    q = q[(q.end_ts <= q.exp - 4 * 3600) & (q.end_ts > q.exp - 10 * 3600)]
    q["spread"], q["mid"] = q.ask - q.bid, (q.bid + q.ask) / 2
    return q[(q.bid > 0) & (q.ask < 1) & (q.ask > q.bid) & (q.spread <= .10 + 1e-9) & q.y.notna()].reset_index(drop=True)


def bets(te, p):
    o = pd.concat([te.assign(side=s, price=c, prob=pr, win=w) for s, c, pr, w in
                   (("yes", te.ask, p, te.y), ("no", 1 - te.bid, 1 - p, 1 - te.y))])
    o["ev"] = o.prob - o.price - .07 * o.price * (1 - o.price)
    o = o[(o.ev > THR) & o.price.between(.03, .97)].sort_values("ev", ascending=False).drop_duplicates(["game_id", "series", "who"])
    qty = np.floor(STAKE / o.price)
    o["cost"] = qty * o.price + [fee(a, b) for a, b in zip(o.price, qty)]
    o["pnl"] = qty * o.win - o.cost
    return o


def tail(o, a, n=20000):
    d = o.groupby("game_id")[["pnl", "cost"]].sum().values
    i = np.random.default_rng(11).integers(0, len(d), (n, len(d)))
    s = d[i].sum(1)
    return float(np.quantile(s[:, 0] / s[:, 1], a))


def final():
    if OUT.exists():
        sys.exit("Already scored. New ideas need new data.")
    q, rows, all_ = load(), [], []
    for s, d in q.groupby("series"):
        tr, te = d[d.exp < SPLIT], d[d.exp >= SPLIT]
        if len(tr) < 100 or not len(te):
            rows.append(dict(series=s, skipped=True, fit=len(tr), n=len(te)))
            continue
        p = forecast(tr, te, "recalibrated price")
        b = te.y.isin([0, 1])
        em, ep = ((te.mid - te.y) ** 2)[b], ((p - te.y) ** 2)[b]
        lo, hi = boot(em - ep, em, te.game_id[b])
        r = dict(series=s, skipped=False, fit=len(tr), n=int(b.sum()), games=int(te.game_id.nunique()), market=float(em.mean()),
                 gain=float(1 - ep.sum() / em.sum()), gain_lo=lo, gain_hi=hi, trades=0, passed=False)
        o = bets(te, p)
        if len(o):
            l, h = boot(o.pnl, o.cost, o.game_id)
            strict = tail(o, .025 / TYPES) if o.game_id.nunique() >= 5 else float("nan")
            r.update(trades=len(o), net=float(o.pnl.sum()), roi=float(o.pnl.sum() / o.cost.sum()), lo=l, hi=h, strict=strict, passed=bool(strict > 0 and len(o) >= 100))
            all_.append(o)
        rows.append(r)
    o = pd.concat(all_) if all_ else None
    pooled = None
    if o is not None:
        lo, hi = boot(o.pnl, o.cost, o.game_id)
        pooled = dict(n=len(o), games=int(o.game_id.nunique()), net=float(o.pnl.sum()), roi=float(o.pnl.sum() / o.cost.sum()), lo=lo, hi=hi)
    out = json.loads(json.dumps(dict(ts=time.time(), rows=rows, pooled=pooled)), parse_constant=lambda x: None)
    OUT.write_text(json.dumps(out, indent=1))
    (STATE / "sports.json").write_text(json.dumps(out))
    print(pd.DataFrame(rows).round(4).to_string())
    print("POOLED", pooled)


if __name__ == "__main__":
    {"fetch": fetch, "final": final}[sys.argv[1]]()
