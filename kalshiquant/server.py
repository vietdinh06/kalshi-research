"""Local-only dashboard: python -m kalshiquant.server -> http://127.0.0.1:8765"""
import base64, hashlib, json, logging, math, re, signal, sys, threading, time
from urllib.parse import urlsplit
import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse
from . import board, pid, verdict
from .config import DATA, ROOT, STATE

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
CHECK_GAP, CHECK_TIMEOUT, QUEUE = 1.0, 15.0, 3.0  # seconds between Kalshi lookups, the longest one may take, and the longest wait for a turn
FORECASTS = DATA / "live" / "crypto_forecasts.jsonl"
DOWN = "Kalshi could not be reached, so there is nothing to show. Try again in a minute."
VERDICT_S = 120  # seconds a verdict counts as current
MAX_BODY = 8192  # bytes in a watchlist change
busy, last_check, watch_lock = threading.Lock(), -math.inf, threading.Lock()
seen, seen_lock = {}, threading.Lock()  # recent game-winner chances


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Refuse other Host names, so a website cannot reach this server by pointing its own domain at it."""
    port = (request.scope.get("server") or (None, None))[1]
    if request.headers.get("host", "").lower() not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        r = JSONResponse({"error": "This server only answers on this computer."}, 403)
    else:
        r = await call_next(request)
    r.headers["X-Content-Type-Options"], r.headers["Cache-Control"] = "nosniff", "no-store"
    return r


def foreign(request):
    """True when a browser says another website started this request."""
    return request.headers.get("sec-fetch-site", "none") not in ("same-origin", "none")


def parse(text):
    return json.loads(text, parse_constant=lambda _: None)  # NaN and Infinity are not valid JSON for the page


def read(name):
    p = STATE / f"{name}.json"
    try:
        return parse(p.read_text())
    except (FileNotFoundError, ValueError):
        return None


def read_log():
    """Build log entries, skipping damaged lines."""
    out = []
    try:
        lines = (STATE / "log.jsonl").read_text(errors="replace").splitlines()
    except FileNotFoundError:
        return out
    for x in lines:
        try:
            row = parse(x)
        except ValueError:
            continue
        if isinstance(row, dict) and {"ts", "title", "detail"} <= row.keys():
            out.append(row)
    return out


def ticker_from(text):
    """A contract ticker from a ticker or a pasted Kalshi link. Raises ValueError when it would be a guess."""
    t = text.strip()
    if not t:
        raise ValueError("Enter a contract ticker.")
    if "/" in t:
        try:
            u = urlsplit(t if "://" in t else "https://" + t)
            host = u.hostname or ""
        except ValueError:
            host = ""
        if host != "kalshi.com" and not host.endswith(".kalshi.com"):
            raise ValueError("That is not a Kalshi link. Paste a kalshi.com link or a contract ticker.")
        t = u.path.rstrip("/").rsplit("/", 1)[-1].upper()
        if not re.fullmatch(r"KX[A-Z0-9.]+(-[A-Z0-9.]+){2,}", t):
            raise ValueError("That link is for a page that can hold several contracts, so it does not say which one you mean. "
                             "Paste the ticker of one contract, for example from the list below.")
    t = t.upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{2,119}", t):
        raise ValueError("That does not look like a Kalshi ticker. Tickers use letters, numbers, dots and dashes.")
    return t


def price_from(text):
    if not text.strip():
        return None
    try:
        p = float(text)
    except ValueError:
        p = math.nan
    if not 0 < p < 1:
        raise ValueError("The price must be more than 0¢ and less than 100¢.")
    return p


def fail(code, text):
    return JSONResponse({"error": text}, code)


def live(request, clean, ask):
    """Run one Kalshi lookup for this page: clean() validates, then ask(*clean()) runs alone, spaced out and with a time limit."""
    if foreign(request):  # another website must not use up the Kalshi limit
        return fail(403, "Lookups can only be started from this page.")
    try:
        args = clean()
    except ValueError as e:
        return fail(400, str(e))
    if not busy.acquire(timeout=QUEUE):
        return fail(429, "Another lookup is still running. Try again in a few seconds.")
    out = {}

    def work():
        global last_check
        try:
            time.sleep(max(0, last_check + CHECK_GAP - time.monotonic()))
            last_check = time.monotonic()
            out["row"] = parse(json.dumps(ask(*args), default=float))
        except Exception as e:
            out["err"] = e
        finally:
            busy.release()

    # A lookup may retry for longer than this, so wait only so long. Until it gives up, no second one starts.
    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(CHECK_TIMEOUT)
    if "row" in out:
        return out["row"]
    e = out.get("err")
    if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError):
        return fail(400, str(e))
    if e is None or isinstance(e, (httpx.HTTPError, RuntimeError, OSError, json.JSONDecodeError)):
        return fail(502, DOWN)
    logging.getLogger("uvicorn.error").error("lookup failed", exc_info=e)
    return fail(500, "The lookup failed because of a bug here.")


@app.get("/api/check")
def check(request: Request, ticker: str = "", side: str = "", price: str = ""):
    def clean():
        s = side.strip().lower()
        if s not in ("yes", "no"):
            raise ValueError("Choose yes or no.")
        return ticker_from(ticker), s, price_from(price)
    return live(request, clean, verdict.check)


@app.get("/api/history")
def history(request: Request, ticker: str = "", days: str = "7"):
    def clean():
        if days not in ("1", "7", "30"):
            raise ValueError("Choose 1, 7 or 30 days.")
        return ticker_from(ticker), int(days)
    return live(request, clean, board.history)


def moves(d, now):
    """Adds `was` and `was_ts` to each game-winner pick: its chance up to an hour ago, from what this server has seen since it started."""
    for p in d["picks"]:
        if p.get("series") != "Game winner" or p.get("chance") is None:
            continue
        with seen_lock:
            old = seen[p["ticker"], p["side"]] = [x for x in seen.get((p["ticker"], p["side"]), []) if now - x[0] <= 3600]
            if not old or p["ts"] - old[-1][0] >= 60:
                old.append((p["ts"], p["chance"]))
            p["was_ts"], p["was"] = old[0] if old[0][0] < p["ts"] else (None, None)
    return d


def expire(d, now):
    """Old verdicts must not read as current. Good and unproven become unknown; `recent` is history and stays as it was."""
    if not isinstance(d, dict):
        return None
    ts = d.get("ts")
    if isinstance(ts, (int, float)) and -5 <= now - ts <= VERDICT_S:
        return d | {"stale": False}
    n = dict(d.get("counts") or {})
    n["unknown"] = sum(n.get(k) or 0 for k in ("good", "unproven", "unknown"))
    return d | dict(stale=True, headline="The verdicts are out of date, so there is no current call on any trade.",
                    counts=n | dict(good=0, unproven=0), rows=[void(r) for r in d.get("rows") or []])


def void(r):
    if r.get("verdict") not in ("good", "unproven"):
        return r
    return r | dict(verdict="unknown", max_stake=0, reason="This verdict is out of date.")


def nfl():
    """Ranked NFL picks. A problem there must not take the rest of the page down."""
    try:
        return moves(parse(json.dumps(board.nfl(), default=float)), time.time())
    except Exception as e:
        logging.getLogger("uvicorn.error").error("nfl board failed", exc_info=e)
        return None


def desks():
    """When each trading desk last ran. Its signals stay out: the page only needs to know whether it is alive."""
    out = {}
    for p in sorted(STATE.glob("desk_*.json")):
        d = read(p.stem)
        if isinstance(d, dict):
            out[p.stem.removeprefix("desk_")] = {k: d.get(k) for k in ("ts", "name", "rule", "note", "every")} | {"signals": len(d.get("rows") or [])}
    return out


def crypto_points(now):
    """Logged forecasts for the crypto windows that are open now."""
    try:
        with FORECASTS.open("rb") as f:
            f.seek(max(0, f.seek(0, 2) - 100_000))
            lines = f.read().decode(errors="replace").splitlines()
    except FileNotFoundError:
        return []
    out = []
    for x in lines:
        try:
            r = parse(x)
            if r["close"] > now:
                out.append({k: r[k] for k in ("ticker", "ts", "price", "strike", "close", "bid", "ask", "p")})
        except (ValueError, KeyError, TypeError):
            continue  # settlements and damaged or cut-off lines
    return out


@app.exception_handler(ImportError)
def not_ready(request, e):
    return JSONResponse({"error": "This part is not installed yet."}, 503)


def change_watchlist(body):
    from . import news
    try:
        d = json.loads(body)
    except (ValueError, RecursionError):
        raise ValueError("The request was not valid JSON.") from None
    if not isinstance(d, dict) or d.get("action") not in ("add", "remove"):
        raise ValueError("The action must be add or remove.")
    name, aliases = d.get("name"), d.get("aliases") or []
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Enter a name.")
    if not isinstance(aliases, list) or not all(isinstance(x, str) for x in aliases):
        raise ValueError("Aliases must be a list of names.")
    name, aliases = name.strip(), [x.strip() for x in aliases if x.strip()]
    if len(aliases) > 20 or any(len(x) > 80 or not x.isprintable() for x in [name, *aliases]):
        raise ValueError("Names can be up to 80 characters, with up to 20 aliases.")
    with watch_lock:
        news.watch_add(name, aliases) if d["action"] == "add" else news.watch_remove(name)
        return news.watch_list()


@app.get("/api/watchlist")
def watchlist():
    from . import news
    return news.watch_list()


@app.post("/api/watchlist")
async def edit_watchlist(request: Request):
    if foreign(request):
        return fail(403, "The watchlist can only be changed from this page.")
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return fail(415, "The request must be JSON.")
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            return fail(413, "That is too long.")
    try:
        return await run_in_threadpool(change_watchlist, body)
    except ValueError as e:
        return fail(400, str(e))


@app.get("/api/state")
def state():
    log = read_log()
    names = ("phases", "ingest", "results", "sports", "crypto", "crypto_live", "recorder", "opportunities", "paper", "audit", "verdicts", "news", "sim", "weather", "scorecard")
    out = {"log": log[::-1], "nfl": nfl(), "crypto_points": crypto_points(time.time())} | {n: read(n) for n in names}
    out["desks"] = desks()
    v = out["verdicts"] = expire(out["verdicts"], time.time())
    if out["nfl"] and (not v or v["stale"]):
        out["nfl"]["picks"] = [void(p) for p in out["nfl"]["picks"]]
    return out


@app.get("/")
def index():
    html = (ROOT / "web" / "index.html").read_text()
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]  # only this exact script may run
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    return HTMLResponse(html, headers={
        "Content-Security-Policy": f"default-src 'self'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; "
                                   "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"})


if __name__ == "__main__":
    if not pid.claim(STATE / "server.pid", "server"):
        sys.exit("The website is already running at http://127.0.0.1:8765")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # uvicorn re-sends the signal, which would skip the clean-up
    try:
        uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
    finally:
        pid.release(STATE / "server.pid")
