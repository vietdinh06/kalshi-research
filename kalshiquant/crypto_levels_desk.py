"""Live play-money signals for the hourly and 5 PM "BTC or ETH above X" markets, from the frozen model in crypto_levels.py. Public data, no orders.
python -m kalshiquant.crypto_levels_desk          wait for the next decision minute and show its rows
python -m kalshiquant.crypto_levels_desk freeze   write the model, once
python -m kalshiquant.crypto_levels_desk compare  recent events: live inputs against the test's

Rules: "Live desk" in docs/experiments/crypto_levels.md."""
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo
import httpx, numpy as np, pandas as pd
from sklearn.linear_model import LinearRegression
from .config import ROOT
from .crypto_levels import GRID, HAR, LEFT, THR, Coin, Move, T, add_iv, gaps, near, prepare
from .kalshi import Kalshi

FROZEN = ROOT / "reports" / "crypto_levels_frozen.json"
ET = ZoneInfo("America/New_York")
TARGETS = (-1, -.5, .5, 1)          # the distances the test sampled, in forecast standard deviations
SPREAD, EVERY = .05, 5
BARS, STRIKES = 1800, 64            # minutes and 15-minute strikes kept: a day of volatility plus the wait since the first decision
PREP, FIRE, RETRY, LATE = 150, 2.5, 6.0, 9.0  # seconds before the minute, and after it: first try, last try, too late
RULE = ("At 45 and 20 minutes before each hour, and 4 hours and 1 hour before 5 PM New York, compares a volatility forecast with the Kalshi price "
        "and bets when that leaves more than 4 cents after fees.")
NOTE = ("Play money. This rule failed its test: 174 bets returned -3.0% (99% range -22.5% to +20.5%), and the forecast was no more accurate than Kalshi's price, "
        "so expect losses. The test tried one strike per event; this desk looks at up to four and may bet one.")


# ---------- model ----------
def freeze():
    if FROZEN.exists():
        sys.exit("Already frozen.")
    out = {}
    for c in GRID:
        k = Coin(c, T("2026-07-01 12:00"))
        out[c] = {str(a): dict(har=[float(m.har.intercept_), *m.har.coef_.tolist()], u=np.round(m.u, 5).tolist()) for a, m in k.m.items()}
    FROZEN.write_text(json.dumps(dict(fitted=time.strftime("%Y-%m-%d"), fitted_on="2025-07-08 to 2026-06-30, exchange prices and DVOL only", inputs=HAR, coins=out)))
    print("wrote", FROZEN)


def moves():
    f = json.loads(FROZEN.read_text())
    if f["inputs"] != HAR or set(f["coins"]) != set(GRID):
        raise ValueError("The frozen file does not match the model code.")
    out = {}
    for c, ks in f["coins"].items():
        out[c] = {}
        for k, z in ks.items():
            m = Move.__new__(Move)
            m.left, m.u, m.har = int(k), np.array(z["u"]), LinearRegression()
            m.har.intercept_, m.har.coef_ = z["har"][0], np.array(z["har"][1:])
            out[c][m.left] = m
    return out


def model(minute, bars, iv, strikes, frozen):
    """The test's own code on live inputs, cut at the decision minute. bars: {start: [t, low, high, open, close, volume]}."""
    d = pd.DataFrame(list(bars.values()), columns="t low high open close volume".split(), dtype=float)
    d.index = (d.t + 60).astype("int64")
    k = Coin.__new__(Coin)
    k.d = add_iv(prepare(d.reindex(range(minute - BARS * 60, minute + 60, 60))), pd.DataFrame([x for x in iv if x[0] <= minute], columns=["ts", "iv"]))
    # history before the first bar counts as missing, so a short download can never pass for a full day
    k.g = gaps(k.d, pd.DataFrame([(t, s) for t, s in strikes.items() if t <= minute], columns=["open", "strike"]))
    k.m = frozen
    return k


# ---------- events ----------
def due(minute):
    """[(kind, close, minutes left, minutes left at the first decision)] for this minute. The 5 PM event is never treated as hourly."""
    out = []
    for kind, ks in LEFT.items():
        for left in ks:
            close = minute + left * 60
            t = datetime.fromtimestamp(close, ET)
            if t.minute == 0 and t.second == 0 and (t.hour == 17) == (kind == "5 PM"):
                out.append((kind, close, left, ks[0]))
    return out


def name(coin, close):
    return f"KX{coin}D-" + datetime.fromtimestamp(close, ET).strftime("%y%b%d%H").upper()


def window(coin, opened):
    """Name of the 15-minute market that opened then; its strike is the index average over the minute before."""
    t = datetime.fromtimestamp(opened + 900, ET)
    return f"KX{coin}15M-{t.strftime('%y%b%d%H%M').upper()}-{t.minute:02d}"


def following(now):
    """The next minute with a decision, counting the one just reached until it is too late to use."""
    m = int(now - LATE) // 60 * 60 + 60
    while not due(m):
        m += 60
    return m


# ---------- live inputs ----------
class Feed:
    def __init__(self, api=None, http=None, clock=time.time, sleep=time.sleep):
        if api is None:
            api = Kalshi(.3)
            api.lim.lo, api.lim.hi = .1, .3  # the shared client would otherwise speed up over time
        self.api, self.http, self.clock, self.sleep = api, http or httpx.Client(timeout=4), clock, sleep
        self.frozen, self.ready, self.done, self.rows = moves(), None, None, []

    def candles(self, coin, end, n=1):
        f = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
        out = {}
        for i in range(n):
            e = end - 60 - i * 300 * 60
            r = self.http.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/candles", params=dict(granularity=60, start=f(e - 299 * 60), end=f(e))).raise_for_status()
            out |= {int(b[0]): b for b in r.json() if b[0] < end}  # the minute still running is not finished, so it is not used
        return out

    def dvol(self, coin, minute):
        """(time the hour ended, value), finished hours only."""
        j = self.http.get("https://www.deribit.com/api/v2/public/get_volatility_index_data", params=dict(
            currency=coin, start_timestamp=(minute - 40 * 3600) * 1000, end_timestamp=minute * 1000, resolution=3600)).raise_for_status().json()
        return [(x[0] // 1000 + 3600, x[4]) for x in j["result"]["data"] if x[0] // 1000 + 3600 <= minute]

    def prepare(self, minute):
        """Everything slow, before the decision minute."""
        old, strikes, listed = {}, {}, {}
        for c in GRID:
            old[c] = self.candles(c, minute - 120, BARS // 300)
            r = self.api.get("/markets", series_ticker=f"KX{c}15M", status="settled", min_close_ts=minute - STRIKES * 900, max_close_ts=minute, limit=200)
            strikes[c] = {T(m["open_time"][:19]): float(m["floor_strike"]) for m in r["markets"] if m.get("floor_strike")}
            for kind, close, _, _ in due(minute):
                if kind == "5 PM":
                    e = name(c, close)
                    listed[e] = [m for m in (self.api.get("/markets", event_ticker=e, limit=1000) or {}).get("markets", [])
                                 if m["strike_type"] == "greater" and T(m["open_time"][:19]) <= close - LEFT[kind][0] * 60]
        self.ready = (minute, old, strikes, listed)

    def newest(self, minute):
        """Last bars and DVOL for both coins at once. Tries again until every coin's last minute is published or time is up."""
        old = self.ready[1]
        bars, iv = {}, {}

        def one(c):
            while True:
                try:
                    bars[c] = old[c] | self.candles(c, minute)
                    if minute - 60 in bars[c] or self.clock() > minute + RETRY:
                        break
                except httpx.HTTPError:
                    if self.clock() > minute + RETRY:
                        return
                self.sleep(.5)

        def vol(c):
            try:
                iv[c] = self.dvol(c, minute)
            except httpx.HTTPError:
                iv[c] = []
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda f: f[0](f[1]), [(f, c) for f in (one, vol) for c in GRID]))
        return bars, iv

    def fire(self, minute):
        """Forecasts for one decision minute."""
        _, _, strikes, listed = self.ready
        bars, iv = self.newest(minute)
        strikes, want, k = {c: dict(s) for c, s in strikes.items()}, [], {}
        opens = [minute // 900 * 900 - 900 * i for i in range(3)]  # the latest windows are not settled yet
        for c in GRID:
            if minute - 60 not in bars.get(c, {}):
                continue
            want += [window(c, o) for o in opens]
            k[c] = model(minute, bars[c], iv[c], strikes[c], self.frozen[c])
            for x in due(minute):
                want += self.names(c, x, k[c], listed)
        if not want:
            return []
        want, sent = list(dict.fromkeys(want))[:200], self.clock()  # before the request, so a quote is never called newer than it is
        got = {}
        for i in range(0, len(want), 100):
            got |= {m["ticker"]: m for m in self.api.get("/markets", tickers=",".join(want[i:i + 100]), limit=1000)["markets"]}
        if self.clock() > minute + LATE:
            return []
        rows = []
        for c in k:
            strikes[c] |= {T(m["open_time"][:19]): float(m["floor_strike"]) for o in opens if (m := got.get(window(c, o))) and m.get("floor_strike")}
            k[c] = model(minute, bars[c], iv[c], strikes[c], self.frozen[c])
            for x in due(minute):
                ms = [m for m in got.values() if m["event_ticker"] == name(c, x[1])]
                rows += [r for m in choose(k[c], x, ms) if (r := row(c, x, k[c], m, minute, sent))]
        return rows

    def names(self, c, x, k, listed):
        """Contracts close to each target. A few spares each, because the final target moves a little with the newest strike."""
        kind, close, _, _ = x
        e, out = name(c, close), []
        for level in levels(k, x):
            if kind == "5 PM":
                out += [m["ticker"] for m in sorted(listed.get(e, []), key=lambda m: (abs(float(m["floor_strike"]) - level), m["ticker"]))[:3]]
            else:
                out += [near(e, level + j * s, s) for s in GRID[c] for j in (-1, 0, 1)]
        return out

    def signals(self):
        """Quick and without requests except around a decision minute. Rows stay up, with their own times, until the next decision or their close."""
        now = self.clock()
        minute = following(now)
        if self.done != minute and now >= minute - PREP:
            if (self.ready or (0,))[0] != minute and now < minute - 30:  # starting later than this cannot finish in time
                self.prepare(minute)
            now = self.clock()
            if (self.ready or (0,))[0] == minute and minute - 2 * EVERY <= now <= minute + RETRY:
                self.sleep(max(0, minute + FIRE - now))
                self.done, self.rows = minute, []
                self.rows = self.fire(minute)
        now = self.clock()
        return dict(ts=now, name="crypto_levels", rule=RULE, note=NOTE, every=EVERY, edge=THR, rows=[r for r in self.rows if r["closes"] > now])


# ---------- rows ----------
def levels(k, x):
    """Price levels to look near, set at the event's first decision time and then kept, as in the test. Empty when that forecast is missing."""
    _, close, _, first = x
    f = k.at([close - first * 60], first).iloc[0]
    return [] if not f.notna().all() else [f.px * np.exp(t * f.width) for t in TARGETS]


def choose(k, x, ms):
    """The nearest contract to each target, once each."""
    out = {}
    for level in levels(k, x):
        if ms:
            m = min(ms, key=lambda m: (abs(float(m["floor_strike"]) - level), m["ticker"]))
            out[m["ticker"]] = m
    return list(out.values())


def row(c, x, k, m, minute, sent):
    _, close, left, _ = x
    f = k.at([minute], left).iloc[0]
    bid, ask, strike = float(m.get("yes_bid_dollars") or 0), float(m.get("yes_ask_dollars") or 0), float(m["floor_strike"])
    if not f.notna().all() or m.get("status") != "active" or not 0 < bid < ask < 1 or ask - bid > SPREAD + 1e-9:
        return None
    p = float(k.m[left].above(np.log(strike / f.px) / f.width))
    at = datetime.fromtimestamp(close, ET)
    hour, say = f"{at.hour % 12 or 12} {'AM' if at.hour < 12 else 'PM'} New York time", f"${strike + .01:,.0f}"
    return dict(ticker=m["ticker"], title=f"{c} at {say} or more, {hour}", plain=f"{c} is at {say} or above at {hour}", plain_no=f"{c} is below {say} at {hour}",
                chance=p, bid=bid, ask=ask, quote_ts=sent, forecast_ts=minute, event=m["event_ticker"], closes=close,
                why=f"{c} was at about ${f.px:,.2f} with {left} minutes left, and a typical move in that time is {100 * f.width:.2f}%.")


_feed = None


def signals():
    global _feed
    _feed = _feed or Feed()
    return _feed.signals()


# ---------- check ----------
def compare(n=12):
    """Recent decision times: inputs downloaded the live way against the test's stored ones, plus the effect of a late 15-minute strike. Uses no outcomes."""
    m = pd.read_parquet(ROOT / "data" / "crypto_levels" / "markets.parquet")
    m = m[(m.period == "recent") & (m.strike_type == "greater") & (m.close > m.close.max() - 86400 * 1.2)]
    test, feed, out = {c: Coin(c) for c in GRID}, Feed(), []
    marks = sorted({int(r.close) - a * 60 for r in m.itertuples() for a in LEFT[r.kind]})
    for minute in [marks[i] for i in np.linspace(0, len(marks) - 1, n).astype(int)]:
        feed.prepare(minute)
        _, old, strikes, _ = feed.ready
        for g in feed.api.get("/markets", tickers=",".join(window(c, minute // 900 * 900) for c in GRID))["markets"]:
            strikes[g["ticker"][2:5]][T(g["open_time"][:19])] = float(g["floor_strike"])
        for c in GRID:
            bars, iv = old[c] | feed.candles(c, minute), feed.dvol(c, minute)
            late = {t: s for t, s in strikes[c].items() if t < minute // 900 * 900}
            for kind, close, left, first in due(minute):
                for r in m[(m.coin == c) & (m.close == close)].itertuples():
                    p = []
                    for k in (test[c], model(minute, bars, iv, strikes[c], feed.frozen[c]), model(minute, bars, iv, late, feed.frozen[c])):
                        f = k.at([minute], left).iloc[0]
                        p += [f.px, f.width, float(k.m[left].above(np.log(float(r.floor_strike) / f.px) / f.width))]
                    out.append(dict(ticker=r.ticker, left=left, px_test=p[0], px_live=p[3], sd_test=p[1], sd_live=p[4], p_test=p[2], p_live=p[5], p_late=p[8]))
    d = pd.DataFrame(out)
    print(d.round(5).to_string())
    print("largest gap in chance:", (d.p_test - d.p_live).abs().max(), "| if the newest strike is late:", (d.p_test - d.p_late).abs().max())


if __name__ == "__main__":
    a = sys.argv[1:]
    if a in (["freeze"], ["compare"]):
        globals()[a[0]]()
    else:
        f = Feed()
        print("next decision", time.strftime("%F %T", time.localtime(following(time.time()))), flush=True)
        while f.done is None:
            d = f.signals()
            time.sleep(1)
        print(json.dumps(d | dict(took=round(d["ts"] - f.done, 1)), indent=1))
