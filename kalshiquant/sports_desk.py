"""Live play-money signals for NBA, NHL and Premier League games, from the price-only rule in sports.py. Public data, no orders.
python -m kalshiquant.sports_desk          one live look
python -m kalshiquant.sports_desk freeze   write the coefficients, once

Rules: docs/experiments/sports_desk.md."""
import hashlib, json, math, re, sys, time
from datetime import datetime
from zoneinfo import ZoneInfo
from .config import ROOT
from .kalshi import Kalshi

FROZEN = ROOT / "reports" / "sports_frozen.json"
LEAGUES = {"NBA": ("GAME", "SPREAD", "TOTAL"), "NHL": ("GAME", "AST", "GOAL", "TOTAL"), "EPL": ("GAME", "SPREAD", "TOTAL")}  # winner markets are always read, for the start time
COVERED = ("KXEPLGAME", "KXEPLSPREAD", "KXEPLTOTAL", "KXNBAGAME", "KXNBASPREAD", "KXNBATOTAL", "KXNHLAST", "KXNHLGOAL", "KXNHLTOTAL")
EDGE, SPREAD, LOW, HIGH = .01, .10, .03, .97
BEFORE_S, WINDOW_S, RUN_S, EVERY, LIST_S = 3600, 600, 3 * 3600, 300, 600
ET = ZoneInfo("America/New_York")
TICKER = re.compile(r"KX(NBA|NHL|EPL)([A-Z]+)-(\d\d[A-Z]{3}\d\d)([A-Z0-9]+)-(.+)")
FULL = {"NHL": {"New York I": "New York Islanders", "New York R": "New York Rangers"},
        "NBA": {"Los Angeles C": "Los Angeles Clippers", "Los Angeles L": "Los Angeles Lakers"}}
RULE = ("One hour before each game, adjusts the Kalshi price for the bias seen in earlier games of the same type, "
        "and bets when that leaves more than 1 cent after fees.")
NOTE = ("Play money. In testing this rule made 595 held-out trades and returned -2.6%, and no market type passed, so expect losses. "
        "Covers NBA, NHL and the Premier League. College basketball is left out because the rule never finds a bet there.")
stamp = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ---------- coefficients ----------
def fit():
    """Same fit as the test, on games that expired before the test period. Never reads a later outcome."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from .evaluate import design, forecast
    from .sports import SPLIT, load
    q, out = load(), {}
    q = q[q.exp < SPLIT]
    for s, d in q.groupby("series"):
        b = d[d.y.isin([0, 1])]
        if len(d) < 100:
            continue
        m = LogisticRegression(C=1.0).fit(design(b, "recalibrated price"), b.y)
        g = d.iloc[:7].assign(mid=np.array([.03, .1, .25, .5, .75, .9, .97]))
        out[s] = dict(b=float(m.intercept_[0]), k=float(m.coef_[0, 0]), fit=len(d), samples=[[float(a), float(p)] for a, p in zip(g.mid, forecast(d, g, "recalibrated price"))])
    return dict(before=SPLIT, types={s: c for s, c in out.items() if can_bet(c)})


def can_bet(c):
    """Would the rule ever bet with these coefficients at a 1-cent spread?"""
    for i in range(30, 971):
        x = i / 1000
        ev = max(chance(c, x - .005) - x, 1 - chance(c, 1 - x + .005) - x) - .07 * x * (1 - x)
        if ev > EDGE:
            return True
    return False


def chance(c, mid):
    m = min(max(mid, .005), .995)
    return 1 / (1 + math.exp(-(c["b"] + c["k"] * math.log(m / (1 - m)))))


def frozen():
    f = json.loads(FROZEN.read_text())
    if set(f["types"]) != set(COVERED):
        raise ValueError("The frozen sports file does not match the covered types.")
    return f["types"]


# ---------- games ----------
def split(ticker):
    m = TICKER.fullmatch(ticker)
    return m and dict(league=m[1], kind=m[2], day=m[3], code=m[4], last=m[5], game=f"{m[1]}-{m[3]}{m[4]}", series=f"KX{m[1]}{m[2]}")


def games(markets):
    """Contracts by game, with the start taken from the earliest expiry of any of them. Games we cannot time are left out."""
    out = {}
    for m in markets:
        if (t := split(m["ticker"])) and m.get("expected_expiration_time"):
            out.setdefault(t["game"], []).append(t | dict(m=m, end=stamp(m["expected_expiration_time"])))
    good = {}
    for g, ms in out.items():
        end = min(x["end"] for x in ms)
        start = end - RUN_S
        win = {x["last"]: x["m"]["yes_sub_title"] for x in ms if x["kind"] == "GAME"}
        teams = sides(ms[0]["league"], ms[0]["code"], win)
        if teams and datetime.fromtimestamp(start, ET).strftime("%y%b%d").upper() == ms[0]["day"]:
            good[g] = dict(game=g, league=ms[0]["league"], start=start, end=end, teams=teams, markets=ms)
    return good


def sides(league, code, win):
    """{code: name}, in the order the ticker gives them: away first in the US, home first in soccer. None if they do not fit the ticker."""
    t = {k: FULL.get(league, {}).get(v, v) for k, v in win.items() if k != "TIE"}
    a = [k for k in t if len(t) == 2 and all(code == k + j for j in t if j != k)]
    return {k: t[k] for k in (a[0], next(j for j in t if j != a[0]))} if len(a) == 1 else None


def sample(g):
    """The test's own sample: contracts open before the decision time, 4 per game for spreads and totals, 1 per player, by ticker hash."""
    by = {}
    for x in g["markets"]:
        if x["series"] in COVERED and stamp(x["m"]["open_time"]) < g["start"] - BEFORE_S:
            x["who"] = x["m"]["yes_sub_title"].split(":")[0] if x["kind"] in ("AST", "GOAL") else ""
            by.setdefault((x["series"], x["who"]), []).append(x)
    cap = {"SPREAD": 4, "TOTAL": 4, "AST": 1, "GOAL": 1}
    key = lambda x: hashlib.sha256(x["m"]["ticker"].encode()).hexdigest()[:12]
    return [x for (s, _), v in by.items() for x in sorted(v, key=key)[:cap.get(v[0]["kind"], 99)]]


def due(g, now):
    return g["start"] - BEFORE_S <= now < g["start"] - BEFORE_S + WINDOW_S


# ---------- wording ----------
def words(x, g):
    """(title, YES in words, NO in words), or None if the contract is not one we can describe."""
    (ka, a), (kb, b) = g["teams"].items()
    us, k, sub = g["league"] != "EPL", x["m"].get("floor_strike"), x["m"]["yes_sub_title"]
    game = f"{a} at {b}" if us else f"{a} vs {b}"
    if x["kind"] == "GAME":
        if x["last"] == "TIE":
            return f"{game}: draw", f"{a} and {b} draw", f"{a} and {b} do not draw"
        if x["last"] not in g["teams"]:
            return None
        me, other = (a, b) if x["last"] == ka else (b, a)
        return f"{game}: {me} to win", f"{me} beats {other}", f"{other} beats {me}" if us else f"{me} does not beat {other}"
    if k is None or float(k) % 1 != .5:
        return None
    n, unit = int(float(k) + .5), "points" if g["league"] == "NBA" else "goals"
    if x["kind"] == "TOTAL":
        return f"{game}: total {unit}", f"Over {k:g} {unit} in {game}", f"Under {k:g} {unit} in {game}"
    if x["kind"] == "SPREAD":
        c = re.sub(r"\d+$", "", x["last"])
        if c not in g["teams"]:
            return None
        me, other = (a, b) if c == ka else (b, a)
        by = f"beat {other} by more than {k:g} {unit}"
        return f"{game}: {me} by more than {k:g}", f"{me} {by.replace('beat', 'beats', 1)}", f"{me} does not {by}"
    who, thing = sub.split(":")[0], "assist" if x["kind"] == "AST" else "goal"
    verb = ("gets", "get") if thing == "assist" else ("scores", "score")
    no = f"{who} does not {verb[1]} {'an' if thing == 'assist' else 'a'} {thing}" if n == 1 else f"{who} {verb[0]} fewer than {n} {thing}s"
    return f"{game}: {who} {thing}s", f"{who} {verb[0]} {n} or more {thing}s in {game}", f"{no} in {game}"


# ---------- rows ----------
def row(x, g, c, ts, now):
    num = lambda k: float(x["m"].get(k) or 0)
    bid, ask, w = num("yes_bid_dollars"), num("yes_ask_dollars"), words(x, g)
    if not w or not 0 < bid < ask < 1 or ask - bid > SPREAD + 1e-9:
        return None
    mid = (bid + ask) / 2
    p = chance(c, mid)
    lean = f"{abs(p - mid) * 100:.1f} cents {'above' if p > mid else 'below'}"
    return dict(ticker=x["m"]["ticker"], title=w[0], plain=w[1], plain_no=w[2], chance=p, bid=bid, ask=ask, quote_ts=ts, forecast_ts=now, event=g["game"],
                group="|".join((g["game"], x["series"], x["who"])), starts=g["start"], closes=g["end"],
                why=f"Earlier games of this type put the chance {lean} Kalshi's midpoint of {mid * 100:.1f} cents.")


_api, _list = None, (0.0, [])


def client():
    api = Kalshi(.3)
    api.lim.lo, api.lim.hi = .1, .3  # the shared client would otherwise speed up over time
    return api


def listing(api, now):
    """Open markets of every league we cover. All or nothing: a missing type could make a start time wrong."""
    global _list
    if not 0 <= now - _list[0] < LIST_S:
        ms = [m for lg, kinds in LEAGUES.items() for k in kinds for m in api.pages("/markets", "markets", limit=1000, series_ticker=f"KX{lg}{k}", status="open")]
        _list = (now, ms)
    return _list[1]


def signals(api=None, clock=time.time):
    global _api
    if api is None:
        api = _api = _api or client()
    coef, rows = frozen(), []
    live = {k: g for k, g in games(listing(api, clock())).items() if due(g, clock())}
    # every winner contract is quoted too, so a game that has moved or closed is noticed
    want = sorted({x["m"]["ticker"] for g in live.values() for x in sample(g) + [y for y in g["markets"] if y["kind"] == "GAME"]})
    fresh, seen = {}, {}
    for i in range(0, len(want), 100):
        sent = clock()  # before the request, so a quote is never called newer than it is
        got = api.get("/markets", tickers=",".join(want[i:i + 100]), limit=1000) or {"markets": []}
        for m in got["markets"]:
            fresh[m["ticker"]], seen[m["ticker"]] = m, sent
    for g in live.values():
        ms = [x | dict(m=fresh[x["m"]["ticker"]]) for x in g["markets"] if x["m"]["ticker"] in fresh]
        wins = [x for x in g["markets"] if x["kind"] == "GAME"]
        if any(fresh.get(x["m"]["ticker"], {}).get("status") != "active" for x in wins):
            continue
        ends = [stamp(x["m"]["expected_expiration_time"]) for x in ms if x["m"].get("expected_expiration_time")]
        end = min([g["end"], *ends])
        now = g | dict(start=end - RUN_S, end=end, markets=ms)
        if not due(now, clock()):
            continue
        for x in sample(now):
            if x["m"].get("status") == "active" and (r := row(x, now, coef[x["series"]], seen[x["m"]["ticker"]], clock())):
                rows.append(r)
    return dict(ts=clock(), name="sports", rule=RULE, note=NOTE, every=EVERY, edge=EDGE, rows=rows)


def freeze():
    if FROZEN.exists():
        sys.exit("Already frozen.")
    f = fit()
    if set(f["types"]) != set(COVERED):
        sys.exit(f"Unexpected types: {sorted(f['types'])}")
    FROZEN.write_text(json.dumps(dict(fitted=time.strftime("%Y-%m-%d"), fitted_on="games expiring before 2026-12-08", chance="1 / (1 + exp(-(b + k * ln(mid / (1 - mid)))))") | f, indent=1))
    print("wrote", FROZEN)


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"]:
        freeze()
    else:
        d = signals()
        print(json.dumps(d, indent=1))
