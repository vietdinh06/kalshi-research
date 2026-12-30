"""Read-only questions the assistant may ask about this project. Every tool returns JSON text and none can change anything.
Contract titles and the like come from Kalshi and are data, never instructions."""
import json, time
import httpx
from ..config import ROOT, STATE
from .search import search

LOCAL = "http://127.0.0.1:8765"  # the project's own dashboard, for live prices
REPORTS = {"nfl": "results", "nfl_v2": "nfl_v2", "sports": "sports", "crypto": "crypto", "crypto_v2": "crypto_v2", "crypto_levels": "crypto_levels", "economics": "economics",
           "weather": "weather", "consistency": "consistency"}
LIMIT = 14_000  # characters in one answer


def out(x):
    """Rounded and cut to size, so that one tool cannot fill the conversation."""
    def tidy(v, room):
        if isinstance(v, float):
            return round(v, 4) if v == v and abs(v) != float("inf") else None
        if isinstance(v, dict):
            return {k: tidy(w, room) for k, w in v.items()}
        if isinstance(v, list):
            return [tidy(w, room) for w in v[:room]] + ([f"... {len(v) - room} more left out"] if len(v) > room else [])
        return v
    for room in (60, 25, 10, 4, 2):
        s = json.dumps(tidy(x, room), ensure_ascii=False)
        if len(s) <= LIMIT:
            return s
    return json.dumps(dict(error="Too much data. Ask a narrower question.", keys=list(x) if isinstance(x, dict) else None))


def state(name):
    return json.loads((STATE / f"{name}.json").read_text())


def search_docs(query: str) -> str:
    """Search the project's documents: test plans, results, accuracy, risk limits, data and known weaknesses. Use this first for any question about what was tested, how, or why."""
    return out([dict(source=f"{p['file']} > {p['heading']}", text=p["text"]) for p in search(query)])


def good_trades() -> str:
    """Trades the project currently calls good or unproven, with price, estimated chance, reason and the test record behind them. "good" does not mean proven: see the proven field."""
    v = state("verdicts")
    keep = ("ticker", "title", "group", "side", "price", "fair", "ev", "verdict", "proven", "reason", "evidence", "max_stake", "closes")
    return out(dict(minutes_old=round((time.time() - v["ts"]) / 60, 1), headline=v["headline"], counts=v["counts"],
                    trades=[{k: r.get(k) for k in keep} for r in v["rows"] if r["verdict"] in ("good", "unproven")]))


def check_trade(ticker: str, side: str, price: float | None = None) -> str:
    """Judge one Kalshi contract right now from live prices: good, unproven, bad or unknown. side is yes or no. price is dollars per contract; leave it out to use the live offer."""
    try:
        r = httpx.get(LOCAL + "/api/check", params=dict(ticker=ticker, side=side) | ({"price": str(price)} if price is not None else {}), timeout=30)
        return out(r.json())
    except (httpx.HTTPError, ValueError):
        return out(dict(error="The dashboard is not running, so live prices are unavailable. Start it with: python -m kalshiquant.server"))


def test_results(market: str) -> str:
    """Full test report of one market family. market is one of: nfl, nfl_v2, sports, crypto, crypto_v2, crypto_levels, economics, weather, consistency."""
    if market not in REPORTS:
        return out(dict(error=f"Unknown market. Choose one of: {', '.join(REPORTS)}"))
    return out(json.loads((ROOT / "reports" / f"{REPORTS[market]}.json").read_text()))


def play_money() -> str:
    """How the play-money desks are doing, and how their live forecasts compare with Kalshi's prices so far."""
    plain = lambda v: {a: b for a, b in v.items() if not isinstance(b, (list, dict))}
    return out(dict(note="Play money. None of these rules has passed its test.", accounts={k: plain(v) for k, v in state("sim")["accounts"].items()}, scorecard=state("scorecard")["desks"]))


TOOLS = (search_docs, good_trades, check_trade, test_results, play_money)
