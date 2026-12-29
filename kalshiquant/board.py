"""NFL picks ranked by chance of winning, and price history for charts. Research only: it never trades.
nfl() reads files the scan and the verdict loop already wrote. history() makes one public request per call, then caches it.

Which contracts are ranked, so that one game does not fill the list:
- Game winner: YES for each team. NO on one team is nearly the same bet as YES on the other, so it is used only when the other contract is missing.
- Spread and total points: two lines per game, the one closest to 50-50 and the one whose likelier side is closest to 75%.
- Player props: for each player and stat, the line closest to 50-50.
- Both sides of each chosen line are listed. Anything under 3% or over 97% is left out."""
import re, threading, time
import httpx
from . import verdict as V
from .names import TEAM

LOW, HIGH, SAFER = .03, .97, .75
OLD = 300                   # the verdict loop saves new quotes about every 90 seconds; after 5 minutes a price is called old and is not ranked
PERIOD = {1: 1, 7: 60, 30: 60}  # days shown -> minutes per candle
KEEP_S, KEEP_N = 60, 100
FULL = {"LAC": "Los Angeles Chargers", "LA": "Los Angeles Rams", "NYG": "New York Giants", "NYJ": "New York Jets"}
CITY = {}
for _name, _abbr in TEAM.items():
    CITY.setdefault(_abbr, FULL.get(_abbr, _name))  # the first name listed for a team is its city
STAT = {"KXNFLREC": "receptions", "KXNFLRECYDS": "receiving yards", "KXNFLRSHYDS": "rushing yards", "KXNFLPASSYDS": "passing yards"}
GAME = re.compile(r"(.+) \((\w+) at (\w+)\)")
_history, _lock = {}, threading.Lock()


def team(name):
    return CITY.get(TEAM.get(name), name)


def verb(name, one, many):
    """New York Giants beat, but Buffalo beats."""
    return many if team(name) in FULL.values() else one


def describe(series, sub, side, away, home):
    """One contract side in plain words. NO is always the opposite of the contract, never a different claim."""
    yes = side == "yes"
    if series == "KXNFLGAME":
        t = TEAM.get(sub)
        other = home if t == away else away
        return f"{team(sub)} {verb(sub, 'beats', 'beat') if yes else verb(sub, 'does', 'do') + ' not beat'} {CITY.get(other, other)}"
    if m := re.fullmatch(r"(.+) wins by over ([\d.]+) points?", sub):
        return f"{team(m[1])} {verb(m[1], 'wins', 'win') if yes else verb(m[1], 'does', 'do') + ' not win'} by more than {m[2]}"
    if m := re.fullmatch(r"Over ([\d.]+) points", sub):
        return f"{CITY.get(away, away)} and {CITY.get(home, home)} {'score' if yes else 'do not score'} more than {m[1]} points combined"
    if (m := re.fullmatch(r"(.+): (\d+)\+", sub)) and series in STAT:
        return f"{m[1]} {'gets' if yes else 'does not get'} {m[2]} or more {STAT[series]}"
    return f"{side.upper()} on {sub}"


def contracts(now):
    """Each scanned contract with the newest quote the verdict loop saved, and both sides' numbers, worked out by verdict.judge."""
    saved, top = V.load(V.QUOTES), {}
    quotes, fees = (saved.get(k) if isinstance(saved.get(k), dict) else {} for k in ("quotes", "fees"))
    for r in V.load(V.OUT).get("rows", []):
        if r["verdict"] == "good" and now - r["ts"] <= V.FRESH:
            top[r["ticker"], r["side"]] = r
    out = []
    for x in V.opp_rows():
        g, t = GAME.fullmatch(str(x.get("title"))), x["ticker"]
        if not g or t.count("-") < 2:
            continue
        series, code = t.split("-")[:2]
        q = quotes.get(t)
        fresh = isinstance(q, dict) and V.num(q.get("ts"))
        if not fresh:  # the scan stamps its end, so its prices can be this much older than it says
            q = dict(bid=x["bid"], ask=x["ask"], bid_n=0, ask_n=0, ts=V.opps_ts() - V.SCAN_MAX)
        age = now - q["ts"]
        status = "started" if now >= x["kick_ts"] else "current" if fresh and -5 <= age <= OLD else "old price"
        sides = {}
        for s in ("yes", "no"):
            j = V.judge(t, x["title"], "NFL", s, q, now=q["ts"], m=V.nfl_model(x, now), fees=fees.get(series))
            if j["fair"] is None:
                break
            verdict = j["verdict"] if status == "current" and age <= V.FRESH else "unknown"
            if status == "current" and (t, s) in top:
                j = top[t, s]
                verdict = "good"
            cost = None if j["fee"] is None else round(j["price"] + j["fee"], 6)
            own = x.get("model") if V.num(x.get("model")) else None
            sides[s] = dict(chance=j["fair"], price=j["price"], qty=j["qty"], fee=j["fee"], breakeven=cost, ev=j["ev"], win=None if cost is None else round(1 - cost, 6), lose=cost,
                            model=own if own is None or s == "yes" else round(1 - own, 6), verdict=verdict,
                            title=x["title"], plain=describe(series, g[1], s, g[2], g[3]), series=x.get("series"), side=s, ticker=t, game_id=code,
                            kick_ts=x["kick_ts"], ts=j["ts"], status=status)
        if len(sides) == 2:
            out.append(dict(t=t, series=series, code=code, sub=g[1], away=g[2], home=g[3], kick=x["kick_ts"], status=status, ts=q["ts"],
                            mid=(q["bid"] + q["ask"]) / 2, spread=q["ask"] - q["bid"], sides=sides))
    return out


def thin(cs):
    """The contract sides worth ranking, by the rules at the top of this file."""
    groups = {}
    for x in cs:
        who = x["sub"].split(":")[0] if x["series"] in STAT else ""
        groups.setdefault((x["code"], x["series"], who), []).append(x)
    out = []
    for (_, series, _), g in groups.items():
        g = [x for x in g if LOW <= x["mid"] <= HIGH]
        if series == "KXNFLGAME":
            out += [s for x in g for s in ([x["sides"]["yes"]] if len(g) > 1 else x["sides"].values())]
            continue
        near = lambda goal: min(g, key=lambda x: (round(abs(max(x["mid"], 1 - x["mid"]) - goal), 6), round(x["spread"], 6), x["t"]))
        if not g:
            continue
        keep = [near(.5)]
        if series not in STAT:
            g = [x for x in g if x is not keep[0]]
            keep += [near(SAFER)] if g else []
        out += [s for x in keep for s in x["sides"].values()]
    return out


def nfl():
    """Ranked picks and the games they belong to. Started games and old prices come last, with rank null."""
    now = time.time()
    cs = contracts(now)
    picks = sorted(thin(cs), key=lambda p: (p["status"] != "current", -p["chance"], p["breakeven"] or 9, p["ticker"], p["side"]))
    n = 0
    for p in picks:
        n += p["status"] == "current"
        p["rank"] = n if p["status"] == "current" else None
    games = {}
    for x in cs:
        g = games.setdefault(x["code"], dict(game_id=x["code"], title=f"{CITY.get(x['away'], x['away'])} at {CITY.get(x['home'], x['home'])}", kick_ts=x["kick"],
                                             home=x["home"], away=x["away"], status=x["status"], teams={}))
        if x["series"] == "KXNFLGAME" and TEAM.get(x["sub"]) in (x["home"], x["away"]):
            g["status"], a = x["status"], TEAM[x["sub"]]
            other = x["home"] if a == x["away"] else x["away"]
            row = lambda t, s: dict(name=CITY.get(t, t), abbr=t, ticker=x["t"], side=s) | {k: x["sides"][s][k] for k in ("chance", "price", "breakeven", "model")}
            g["teams"][a] = row(a, "yes")
            if g["teams"].get(other, {}).get("side") != "yes":
                g["teams"][other] = row(other, "no")  # replaced if the other team's own contract is listed
    empty = lambda t: dict(name=CITY.get(t, t), abbr=t, ticker=None, side=None, chance=None, price=None, breakeven=None, model=None)
    for g in games.values():
        g["teams"] = sorted((g["teams"].get(t) or empty(t) for t in (g["home"], g["away"])), key=lambda t: -(t["chance"] or 0))
    return dict(ts=V.load(V.QUOTES).get("ts") or V.opps_ts() or None, picks=picks, games=sorted(games.values(), key=lambda g: (g["kick_ts"], g["game_id"])))


def title_of(ticker):
    return next((r["title"] for p in (V.OPPS, V.OUT) for r in V.load(p).get("rows", []) if r["ticker"] == ticker), None)


def history(ticker, days):
    """Bid, ask and midpoint over 1, 7 or 30 days. ValueError on bad input, RuntimeError if Kalshi is down.
    Kalshi leaves out candles in which nothing changed, so times are not evenly spaced. A side with no quote is null, never filled in."""
    ticker, _, _ = V.parse(ticker, "yes", None)
    if isinstance(days, bool) or str(days) not in ("1", "7", "30"):
        raise ValueError("Days must be 1, 7 or 30.")
    key = (ticker, int(days))
    with _lock:  # a second click on the same chart waits for the first instead of asking again
        now = time.time()
        hit = _history.get(key)
        if hit and 0 <= now - hit["ts"] < KEEP_S:
            return hit
        try:
            r = V.client().get("/markets/candlesticks", market_tickers=ticker, start_ts=int(now) - key[1] * 86400, end_ts=int(now), period_interval=PERIOD[key[1]])
        except httpx.HTTPStatusError as e:
            raise ValueError(f"Kalshi rejected that ticker (HTTP {e.response.status_code}).") from None
        m, title = next((m for m in (r or {}).get("markets") or [] if m.get("market_ticker") == ticker), None), title_of(ticker)
        if not m and not title:
            raise ValueError(f"Kalshi has no price history for {ticker}.")
        points = []
        for x in sorted((m or {}).get("candlesticks") or [], key=lambda x: x["end_period_ts"]):
            num = lambda k: float((x.get(k) or {}).get("close_dollars") or 0)
            bid, ask = num("yes_bid"), num("yes_ask")
            bid, ask = bid if 0 < bid < 1 else None, ask if 0 < ask < 1 else None  # 0 and 1 mean nobody is quoting
            points.append(dict(ts=x["end_period_ts"], bid=bid, ask=ask, mid=round((bid + ask) / 2, 6) if bid and ask else None, volume=float(x.get("volume_fp") or 0)))
        if len(_history) >= KEEP_N:
            _history.clear()
        _history[key] = out = dict(ticker=ticker, title=title or ticker, points=points, ts=now)
        return out
