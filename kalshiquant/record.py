"""Records public order books that cannot be downloaded later. Reads only: no credentials, no orders.
python -m kalshiquant.record        run in the foreground
python -m kalshiquant.record stop   ask a running recorder to finish and exit

Crypto: top 10 levels of the live BTC and ETH up/down markets, plus three exchange prices, every 3 seconds.
Sports: best bid and ask with sizes every 2 minutes for games starting within 6 hours."""
import json, os, shutil, signal, sys, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
import httpx, pandas as pd
from .config import DATA, STATE
from .kalshi import Kalshi

OUT, PID, STATUS = DATA / "live", STATE / "recorder.pid", STATE / "recorder.json"
CRYPTO = {"KXBTC15M": "BTC", "KXETH15M": "ETH", "KXBTC5M": "BTC"}
SPORTS = ("KXNFLGAME KXNFLSPREAD KXNFLTOTAL KXNFLREC KXNFLRECYDS KXNFLRSHYDS KXNFLPASSYDS "
          "KXNBAGAME KXNBASPREAD KXNBATOTAL KXNBAREB KXNHLGAME KXNHLTOTAL KXNCAAMBGAME").split()
MAX_BYTES, MIN_FREE, FLUSH_S = 5e9, 20e9, 600
stop = threading.Event()
lock, buf, count, errors = threading.Lock(), {}, {}, {}


def put(kind, rows):
    with lock:
        buf.setdefault(kind, []).extend(rows)
        count[kind] = count.get(kind, 0) + len(rows)


def flush():
    with lock:
        ready = {k: v for k, v in buf.items() if v}
        buf.clear()
    for k, v in ready.items():
        d = OUT / k
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{int(time.time())}.tmp"
        pd.DataFrame(v).to_parquet(tmp, compression="zstd")
        tmp.rename(tmp.with_suffix(".parquet"))


def status(state="running"):
    size = sum(f.stat().st_size for f in OUT.rglob("*.parquet")) if OUT.exists() else 0
    tmp = STATUS.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(state=state, ts=time.time(), started=START, rows=count, errors=errors, bytes=size)))
    tmp.replace(STATUS)
    return size


def secs(s):
    return pd.Timestamp(s).timestamp()


def spot(http, coin):
    """Best bid and ask at three of the exchanges behind the settlement index."""
    def cb():
        j = http.get(f"https://api.exchange.coinbase.com/products/{coin}-USD/ticker").raise_for_status().json()
        return float(j["bid"]), float(j["ask"])

    def kr():
        j = http.get(f"https://api.kraken.com/0/public/Ticker?pair={'XBT' if coin == 'BTC' else coin}USD").raise_for_status().json()
        v = next(iter(j["result"].values()))
        return float(v["b"][0]), float(v["a"][0])

    def bs():
        j = http.get(f"https://www.bitstamp.net/api/v2/ticker/{coin.lower()}usd/").raise_for_status().json()
        return float(j["bid"]), float(j["ask"])
    return {"coinbase": cb, "kraken": kr, "bitstamp": bs}


def guard(name, f):
    try:
        return f()
    except Exception as e:  # one failed request must not end the recording
        errors[name] = errors.get(name, 0) + 1
        if errors[name] <= 3:
            print(time.strftime("%F %T"), name, type(e).__name__, str(e)[:200], flush=True)


def crypto(api):
    http, live = httpx.Client(timeout=4), {}
    feeds = {(c, n): f for c in ("BTC", "ETH") for n, f in spot(http, c).items()}

    def current(s):
        m = live.get(s)
        if not m or time.time() >= m["close"]:
            ms = [x for x in api.get("/markets", series_ticker=s, status="open", limit=5)["markets"] if x.get("floor_strike")]
            ms = [x for x in ms if secs(x["open_time"]) <= time.time() < secs(x["close_time"])]
            if not ms:
                return None
            x = min(ms, key=lambda x: x["close_time"])
            live[s] = m = dict(ticker=x["ticker"], strike=float(x["floor_strike"]), open=secs(x["open_time"]), close=secs(x["close_time"]))
        return m

    def book(s):
        m = current(s)
        if not m:
            return
        j = api.get(f"/markets/{m['ticker']}/orderbook", depth=10)
        b = (j or {}).get("orderbook_fp") or {}
        put("crypto_books", [dict(ts=time.time(), series=s, ticker=m["ticker"], strike=m["strike"], close_ts=m["close"],
                                  yes=json.dumps(b.get("yes_dollars") or []), no=json.dumps(b.get("no_dollars") or []))])

    def price(k):
        bid, ask = feeds[k]()
        put("spot", [dict(ts=time.time(), coin=k[0], venue=k[1], bid=bid, ask=ask)])

    with ThreadPoolExecutor(9) as ex:
        while not stop.is_set():
            t = time.time()
            js = [ex.submit(guard, s, lambda s=s: book(s)) for s in CRYPTO] + [ex.submit(guard, "-".join(k), lambda k=k: price(k)) for k in feeds]
            [j.result() for j in js]
            stop.wait(max(.2, 3 - (time.time() - t)))


def sports(api):
    def one(s):
        now, rows = time.time(), []
        for m in api.pages("/markets", "markets", limit=1000, series_ticker=s, status="open"):
            if not m.get("expected_expiration_time"):
                continue
            start = secs(m["expected_expiration_time"]) - 3 * 3600  # rough start; the true one is worked out when analysed
            if now - 1800 < start < now + 6 * 3600:
                f = lambda k: float(m.get(k) or 0)
                rows.append(dict(ts=now, series=s, ticker=m["ticker"], start=start, bid=f("yes_bid_dollars"), ask=f("yes_ask_dollars"),
                                 bid_n=f("yes_bid_size_fp"), ask_n=f("yes_ask_size_fp"), last=f("last_price_dollars"), volume=f("volume_fp")))
        put("sports_books", rows)

    while not stop.is_set():
        t = time.time()
        for s in SPORTS:
            if stop.is_set():
                break
            guard(s, lambda: one(s))
        stop.wait(max(1, 120 - (time.time() - t)))


def running():
    try:
        pid = int(PID.read_text())
        os.kill(pid, 0)
        return pid
    except (FileNotFoundError, ValueError, ProcessLookupError):
        return None


def main():
    if running():
        sys.exit("A recorder is already running.")
    PID.write_text(str(os.getpid()))
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    # separate pacing, so a slow sports sweep never delays the crypto books
    ts = [threading.Thread(target=guard, args=("thread " + f.__name__, lambda f=f, r=r: f(Kalshi(r))), daemon=True) for f, r in ((crypto, 5), (sports, 1))]
    [t.start() for t in ts]
    last, why = time.time(), "stopped"
    while not stop.wait(15):
        if time.time() - last > FLUSH_S:
            flush()
            last = time.time()
        if status() > MAX_BYTES or shutil.disk_usage(DATA).free < MIN_FREE:
            why = "stopped: disk limit"
            stop.set()
        if not all(t.is_alive() for t in ts):
            why = "stopped: a worker failed, see recorder.log"
            stop.set()
    [t.join(40) for t in ts]
    flush()
    status(why)
    PID.unlink(missing_ok=True)


START = time.time()
if __name__ == "__main__":
    if sys.argv[1:] == ["stop"]:
        p = running()
        if p:
            os.kill(p, signal.SIGTERM)
        print("stopping" if p else "not running")
    else:
        main()
