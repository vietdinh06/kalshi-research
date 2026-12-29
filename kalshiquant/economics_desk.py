"""Live play-money signals for the daily US gas price, from the price + forecast rule in economics.py. Public data, no orders.
python -m kalshiquant.economics_desk          one live look (rows only from 17:00 to 17:10 in New York)
python -m kalshiquant.economics_desk check    the desk's numbers beside the test's, on the last ten tested days

Rules and test result: docs/experiments/economics.md."""
import json, sys, time
import httpx, numpy as np, pandas as pd
from . import economics as E
from .kalshi import Kalshi, Limiter

EDGE, WINDOW_S, EVERY = E.THR, 600, 300
SAVED = E.DIR / "desk_values.json"  # AAA values settled after the test ended
# Weekdays without US stock trading. A weekday with no close that is not listed here counts as missing data.
HOLIDAYS = set(pd.to_datetime("2026-01-01 2026-01-19 2026-02-16 2026-04-03 2026-05-25 2026-06-19 2026-07-03 2026-09-07 2026-11-26 2026-12-25 "
                              "2027-01-01 2027-01-18 2027-02-15 2027-03-26 2027-05-31 2027-06-18 2027-07-05 2027-09-06 2027-11-25 2027-12-24".split()))
LAST = pd.Timestamp("2027-12-31")  # the list above ends here
RULE = ("At 5 pm New York time, combines the Kalshi price with our own forecast of tomorrow's AAA gas price, "
        "and bets when that leaves more than 2 cents after fees.")
NOTE = ("Play money. This rule did not pass its test: 76 bets on 59 days returned -0.6% (99% range -17.0% to +15.8%), and it missed the test's minimum of 100 bets. "
        "Kalshi's price was more accurate than our forecast, so expect no profit. Covers only the daily US gas price.")
stamp = lambda s: pd.Timestamp(s).timestamp()


def frozen():
    """Blend weights the final test used: start, weight on the Kalshi price, weight on the forecast."""
    c = json.loads(E.REPORT.read_text())["coef"]
    if len(c) != 3 or not np.isfinite(c).all():
        raise ValueError("The gas price report has no usable weights.")
    return c


def chance(coef, mid, model):
    return 1 / (1 + np.exp(-(coef[0] + coef[1] * E.lg(mid) + coef[2] * E.lg(model))))


def target(now):
    """The release being decided now, or None outside the ten minutes after the decision time."""
    day = pd.Timestamp(now, unit="s", tz="UTC").tz_convert(E.NY).tz_localize(None).normalize() + pd.Timedelta(days=1)
    return day if E.decision(day) <= now < E.decision(day) + WINDOW_S else None


# ---------- inputs ----------
def settled(markets):
    """{day: [value, settled at]} from settled contracts. A day whose contracts disagree with its value is an error, not a guess."""
    by, out = {}, {}
    for m in markets:
        by.setdefault(m["event_ticker"], []).append(m)
    for ev, ms in by.items():
        v = {float(m["expiration_value"]) for m in ms}
        if len(v) != 1 or any((m["result"] == "yes") != (float(m["expiration_value"]) > float(m["floor_strike"])) for m in ms):
            raise ValueError(f"Settled values of {ev} do not agree.")
        out[pd.to_datetime(ev.split("-")[1], format="%y%b%d")] = [v.pop(), max(stamp(m["settlement_ts"]) for m in ms)]
    return out


def history(api, day):
    """AAA values before `day`: the test's own, then newer ones from Kalshi. Gaps stay blank, which later blocks the forecast."""
    rel = E.releases(E.markets())
    new = {pd.Timestamp(k): v for k, v in json.loads(SAVED.read_text()).items()} if SAVED.exists() else {}
    last = max([rel.index[-1], *new])
    if last < day - pd.Timedelta(days=1):
        got = settled(api.pages("/markets", "markets", limit=1000, series_ticker=E.GAS, status="settled", min_settled_ts=E.decision(last)))
        new |= {k: v for k, v in got.items() if k > rel.index[-1]}
        tmp = SAVED.with_suffix(".tmp")
        tmp.write_text(json.dumps({str(k.date()): v for k, v in sorted(new.items())}))
        tmp.replace(SAVED)
    for k, v in new.items():
        rel.loc[k, ["value", "known"]] = v
    return rel[rel.index < day].reindex(pd.date_range(rel.index[0], day))


def fuel_closes(r, day, now):
    """Closes up to the day before `day`, or None if one is missing or that day's trading is not finished."""
    at = lambda t: pd.to_datetime(t, unit="s", utc=True).tz_convert(E.NY).tz_localize(None)
    f = pd.DataFrame(dict(day=at(r["timestamp"]).normalize(), close=pd.to_numeric(pd.Series(r["indicators"]["quote"][0]["close"]), errors="coerce").values)).dropna()
    f = f[f.day < day].drop_duplicates("day", keep="last")
    need = pd.bdate_range("2026-01-02", day - pd.Timedelta(days=1)).difference(sorted(HOLIDAYS))
    if day > LAST or len(need.difference(f.day)):
        return None
    if need[-1] == day - pd.Timedelta(days=1):
        end = r["meta"]["currentTradingPeriod"]["regular"]["end"]
        if at(end).normalize() != need[-1] or now < end or r["meta"]["regularMarketTime"] < end - 60:
            return None
    return f.reset_index(drop=True)


def fuel(day, now):
    r = httpx.get("https://query1.finance.yahoo.com/v8/finance/chart/UGA", timeout=30, headers={"User-Agent": "research-client"},
                  params=dict(period1=1767225600, period2=int(now) + 86400, interval="1d")).raise_for_status().json()["chart"]["result"][0]
    return fuel_closes(r, day, now)


# ---------- rows ----------
def forecast(rel, closes, day):
    """(centre, scale) for `day`, or None. economics.features blanks a day unless the last eight AAA values were settled before the decision."""
    p = E.predict(rel, closes)
    return tuple(map(float, p.loc[day])) if day in p.index else None


def rows(day, listed, rel, f, coef, ts, now):
    m = pd.DataFrame([dict(ticker=x["ticker"], day=day, floor_strike=float(x["floor_strike"]), bid=float(x.get("yes_bid_dollars") or 0), ask=float(x.get("yes_ask_dollars") or 0),
                           closes=stamp(x["close_time"])) for x in listed if x["status"] == "active" and x["strike_type"] == "greater" and stamp(x["open_time"]) < E.decision(day)])
    if m.empty:
        return []
    out, name = [], f"{day:%b} {day.day}"
    for x in E.chosen(m, rel).itertuples():
        if not 0 < x.bid < x.ask < 1 or x.ask - x.bid > E.MAX_SPREAD + 1e-9 or now >= x.closes:
            continue
        ours = float(E.above(*f, x.floor_strike))
        out.append(dict(ticker=x.ticker, title=f"US gas price on {name}: above ${x.floor_strike:.3f}", plain=f"The AAA average gas price on {name} is above ${x.floor_strike:.3f}",
                        plain_no=f"The AAA average gas price on {name} is ${x.floor_strike:.3f} or lower", chance=float(chance(coef, (x.bid + x.ask) / 2, ours)), bid=x.bid, ask=x.ask,
                        quote_ts=ts, forecast_ts=now, event=f"{E.GAS}-{day:%Y-%m-%d}", group=x.ticker, closes=x.closes,
                        why=f"Our forecast is ${f[0]:.3f}, give or take {100 * f[1]:.1f} cents, which alone gives {100 * ours:.0f}%. The rule leans mostly on Kalshi's {100 * (x.bid + x.ask) / 2:.1f}%."))
    return out


_api, _kept = None, (None, None, None)


def client():
    api = Kalshi()
    api.lim = Limiter(.2, .05, .2)
    return api


def signals(api=None, clock=time.time, closes=fuel):
    global _api, _kept
    out, day = [], target(clock())
    if day is not None:
        if api is None:
            api = _api = _api or client()
        if _kept[0] != day:  # once a day, and again on the next call if something was missing
            rel, f = history(api, day), None
            if (c := closes(day, clock())) is not None:
                f = forecast(rel, c, day)
            if f:
                _kept = (day, rel, f)
        if _kept[0] == day:
            sent = clock()  # before the request, so a quote is never called newer than it is
            got = api.get("/markets", event_ticker=f"{E.GAS}-{day:%y%b%d}".upper(), limit=1000) or {"markets": []}
            if target(clock()) == day:
                out = rows(day, got["markets"], _kept[1], _kept[2], frozen(), sent, clock())
    return dict(ts=clock(), name="economics", rule=RULE, note=NOTE, every=EVERY, edge=EDGE, rows=out)


# ---------- check against the test ----------
def check(days=10):
    """Feeds the desk the test's 17:00 quotes, but newly downloaded AAA values and fund closes, and compares every number."""
    api, test, m = client(), E.load(), E.markets()
    want = sorted(test.day.unique())[-days:]
    got = settled(api.pages("/markets", "markets", limit=1000, series_ticker=E.GAS, status="settled", min_settled_ts=E.decision(want[0]) - 10 * 86400))
    old, new = E.releases(m), E.releases(m)
    for k, v in got.items():
        if k in new.index:
            new.loc[k, ["value", "known"]] = v
    now = time.time()
    r = httpx.get("https://query1.finance.yahoo.com/v8/finance/chart/UGA", timeout=30, headers={"User-Agent": "research-client"},
                  params=dict(period1=1767225600, period2=int(now) + 86400, interval="1d")).raise_for_status().json()["chart"]["result"][0]
    raw = E.at(pd.read_parquet(E.DIR / "quotes.parquet"), m.set_index("ticker").day, E.HOUR)
    p, coef = E.blend(test[test.day < E.FINAL], test)
    test["p"] = p
    print("weights: report", frozen(), "refitted", coef)
    print("AAA values compared", len(set(got) & set(old.index)), "different", int((new.value != old.value).sum()))
    for day in map(pd.Timestamp, want):
        dec = E.decision(day)
        past = r | dict(meta=dict(r["meta"], regularMarketTime=dec - 3600, currentTradingPeriod=dict(regular=dict(end=dec - 3600))))  # a finished session, as at 17:00
        c = fuel_closes(past, day, dec)
        rel = new[new.index < day].reindex(pd.date_range(new.index[0], day))
        f = forecast(rel, c, day)
        ms = m[m.day == day].join(raw[["bid", "ask"]], on="ticker")
        iso = lambda t: pd.Timestamp(t, unit="s", tz="UTC").isoformat()
        listed = [dict(ticker=x.ticker, floor_strike=x.floor_strike, yes_bid_dollars=0 if x.bid != x.bid else x.bid, yes_ask_dollars=0 if x.ask != x.ask else x.ask, status="active",
                       strike_type=x.strike_type, open_time=iso(x.open_time), close_time=iso(x.close_time)) for x in ms.itertuples()]
        a = pd.DataFrame(rows(day, listed, rel, f, coef, dec, dec), columns=["ticker", "chance", "bid", "ask"]).set_index("ticker")
        b = test[test.day == day].set_index("ticker")
        gap = (a.chance - b.p).abs().max() if set(a.index) == set(b.index) else float("nan")
        print(day.date(), f"strikes desk {len(a)} test {len(b)} same {set(a.index) == set(b.index)} | forecast desk {f[0]:.5f} test {b['mean'].iloc[0]:.5f} | scale {f[1]:.5f} {b.scale.iloc[0]:.5f} | largest chance gap {gap:.6f}")


if __name__ == "__main__":
    check() if sys.argv[1:] == ["check"] else print(json.dumps(signals(), indent=1))
