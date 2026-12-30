"""Play-money signals from weather version 2's own forecast, read from the log weather_v2.py saves at each decision. No downloads, no orders.
Validation had this forecast behind Kalshi's price, so the account is expected to lose. It is kept apart from the `weather` account."""
import datetime as dt, json, time
from . import weather as W
from .weather_desk import PLACE
from .weather_v2 import LOG

WINDOW_S = 900
RULE = ("At 21:00 UTC the day before and 15:00 UTC on the day, compares our version 2 forecast of each city's high with Kalshi's price, "
        "and bets when the forecast alone shows more than 5 cents after fees.")
NOTE = ("Play money, expected to lose. On July to September 2026 this forecast had 5.5% (evening) and 7.3% (morning) more error than Kalshi's price. "
        "The account shows what betting on it anyway looks like. Up to 2% of the account per city and day.")
_seen = (None, [])


def label(r):
    return f"{r['lo'] + 1:.0f}° or above" if r["kind"] == "greater" else f"{r['hi'] - 1:.0f}° or below" if r["kind"] == "less" else f"{r['lo']:.0f}° to {r['hi']:.0f}°"


def saved(path):
    """The log's rows, read again only when the file changes. A line still being written is left for the next look."""
    global _seen
    if not path.exists():
        return []
    s = path.stat()
    if _seen[0] != (key := (str(path), s.st_mtime_ns, s.st_size)):
        rows = []
        for x in path.read_text().splitlines()[-600:]:
            try:
                rows.append(json.loads(x))
            except ValueError:
                pass
        _seen = key, rows
    return _seen[1]


def signals(path=LOG, clock=time.time):
    now, out = clock(), []
    for r in saved(path):
        if not 0 <= now - r["decision"] < WINDOW_S or r["v2"] is None or not (r["bid"] and r["ask"]):
            continue
        series, day = r["event"].split("-")[0], dt.date.fromisoformat(r["day"])
        what, name, date = label(r), PLACE[series.removeprefix("KXHIGH")], f"{day:%b} {day.day}"
        out.append(dict(ticker=r["ticker"], title=f"{name} high on {date}: {what}", plain=f"{name}'s high on {date} is {what}", plain_no=f"{name}'s high on {date} is not {what}",
                        chance=min(.995, max(.005, r["v2"])), bid=r["bid"], ask=r["ask"], quote_ts=r["quote_ts"], forecast_ts=r["decision"], event=r["event"],
                        closes=W.day_bounds(day, series)[1], why=f"Version 2 expects {r['high2']:.0f}°F and gives {100 * r['v2']:.0f}%, against Kalshi's {50 * (r['bid'] + r['ask']):.1f}%."))
    return dict(ts=now, name="weather_v2", rule=RULE, note=NOTE, every=60, rows=out)
