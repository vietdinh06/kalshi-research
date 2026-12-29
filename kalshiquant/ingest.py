"""Settled NFL markets and hourly pre-kickoff candles -> parquet. Resumable."""
import datetime as dt, hashlib, json, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
from .config import KALSHI, RAW, STATE
from .kalshi import Kalshi

SERIES = "KXNFLGAME KXNFLSPREAD KXNFLTOTAL KXNFLREC KXNFLPASSYDS KXNFLRSHYDS KXNFLRECYDS".split()
KEEP = ("ticker event_ticker yes_sub_title result status open_time close_time settlement_ts "
        "settlement_value_dollars expiration_value floor_strike cap_strike strike_type volume_fp rules_primary").split()
ALIAS = {"LA": ["LA", "LAR"], "JAX": ["JAC", "JAX"], "WAS": ["WAS", "WSH"], "ARI": ["ARI", "ARZ"],
         "LV": ["LV", "LVR"], "CLE": ["CLE", "CLV"], "BAL": ["BAL", "BLT"], "HOU": ["HOU", "HST"]}


def kickoffs():
    g = pd.read_csv(RAW / "games.csv", low_memory=False)
    g = g[g.season >= 2024].copy()
    g["kick"] = (pd.to_datetime(g.gameday + " " + g.gametime.fillna("13:00"))
                 .dt.tz_localize("America/New_York").dt.tz_convert("UTC"))
    out = {}
    for r in g.itertuples():
        d = dt.date.fromisoformat(r.gameday)
        for shift in (0, 1, -1):
            code = (d + dt.timedelta(days=shift)).strftime("%y%b%d").upper()
            for a in ALIAS.get(r.away_team, [r.away_team]):
                for h in ALIAS.get(r.home_team, [r.home_team]):
                    for pair in (a + h, h + a):
                        out.setdefault(code + pair, (r.game_id, int(r.kick.timestamp())))
    return out


def fetch_markets(api, s):
    rows = {}
    for src, path, extra in (("hist", "/historical/markets", {}), ("live", "/markets", {"status": "settled"})):
        for m in api.pages(path, "markets", limit=1000, series_ticker=s, **extra):
            rows[m["ticker"]] = {k: m.get(k) for k in KEEP} | {"series": s, "src": src}
    return list(rows.values())


def num(x):
    return None if x in (None, "") else float(x)


def flat(t, cs):
    for c in cs or []:
        g = lambda k: num((c.get(k) or {}).get("close_dollars", (c.get(k) or {}).get("close")))
        yield (t, c["end_period_ts"], g("yes_bid"), g("yes_ask"), g("price"),
               num(c.get("volume_fp", c.get("volume"))), num(c.get("open_interest_fp", c.get("open_interest"))))


def progress(**kw):
    p = STATE / "ingest.json"
    p.write_text(json.dumps(kw | {"updated": time.time()}))


def main():
    api = Kalshi(4)
    mp = KALSHI / "markets.parquet"
    if mp.exists() and time.time() - mp.stat().st_mtime < 6 * 3600:
        m = pd.read_parquet(mp)
    else:
        with ThreadPoolExecutor(4) as ex:
            m = pd.DataFrame([r for part in ex.map(lambda s: fetch_markets(api, s), SERIES) for r in part])
    k = kickoffs()
    code = m.event_ticker.str.split("-").str[1]
    m["game_id"] = [k.get(c, (None, None))[0] for c in code]
    m["kick_ts"] = [k.get(c, (None, None))[1] for c in code]
    for c in ("floor_strike", "cap_strike", "volume_fp", "settlement_value_dollars"):
        m[c] = pd.to_numeric(m[c], errors="coerce")
    m.to_parquet(mp)
    print("markets", len(m), "unmatched events", m[m.game_id.isna()].event_ticker.nunique(), flush=True)
    # Markets opened after kickoff can never be a pre-game trade.
    op = (pd.to_datetime(m.open_time, format="ISO8601").dt.tz_localize(None) - pd.Timestamp(0)) / pd.Timedelta(seconds=1)
    m = m[m.kick_ts.notna() & (op < m.kick_ts - 3600)]
    out = KALSHI / "candles"
    done = set()
    for f in out.glob("*.done"):
        done |= set(f.read_text().split())
    m = m[~m.ticker.isin(done)]
    # Sample by ticker hash, never by price, volume or outcome. Hash order also means a partial
    # download is still a random sample. Recent weeks come from the cheap batch endpoint in full.
    m["h"] = [hashlib.sha256(t.encode()).hexdigest()[:12] for t in m.ticker]
    who = m.event_ticker + "|" + m.yes_sub_title.str.split(":").str[0].where(m.series.str.contains("REC|YDS"), "")
    rank = m.groupby(who).h.rank(method="first")
    cap = m.series.map({"KXNFLGAME": 2, "KXNFLSPREAD": 5, "KXNFLTOTAL": 4}).fillna(2)
    m = m[(m.src == "live") | (rank <= cap)]
    m["pri"] = m.series.map({"KXNFLGAME": 0, "KXNFLSPREAD": 1, "KXNFLTOTAL": 1}).fillna(2).astype(int)
    m.loc[m.src == "live", "pri"] = 0
    m = m.sort_values(["pri", "h"])
    jobs = []
    for (kt, s), g in m[m.src == "live"].groupby(["kick_ts", "series"]):
        ts = g.ticker.tolist()
        jobs += [("live", s, int(kt), ts[i:i + 50]) for i in range(0, len(ts), 50)]
    jobs += [("hist", r.series, int(r.kick_ts), [r.ticker]) for r in m[m.src == "hist"].itertuples()]
    total, seen, t0 = len(m), 0, time.time()

    def run(j):
        src, s, kt, ts = j
        q = dict(start_ts=kt - 72 * 3600, end_ts=kt + 3599, period_interval=60)
        if src == "live":
            r = api.get("/markets/candlesticks", market_tickers=",".join(ts), **q) or {"markets": []}
            return ts, [x for mk in r["markets"] for x in flat(mk.get("market_ticker") or mk.get("ticker"), mk["candlesticks"])]
        r = api.get(f"/historical/markets/{ts[0]}/candlesticks", **q) or {}
        return ts, list(flat(ts[0], r.get("candlesticks")))

    cols = "ticker end_ts bid ask last volume oi".split()
    with ThreadPoolExecutor(12) as ex:
        for i in range(0, len(jobs), 300):
            tick, data = [], []
            for ts, rows in ex.map(run, jobs[i:i + 300]):
                tick += ts
                data += rows
            name = f"{int(time.time() * 1000)}"
            pd.DataFrame(data, columns=cols).to_parquet(out / f"{name}.parquet")
            (out / f"{name}.done").write_text("\n".join(tick))
            seen += len(tick)
            progress(done=seen, total=total, series=jobs[i][1], rate=round(api.lim.rate, 1), elapsed=round(time.time() - t0))
            print(seen, "/", total, jobs[i][1], len(data), "rows", round(api.lim.rate, 1), "req/s", round(time.time() - t0), "s", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
