"""Do prices keep moving after a news story? A test on past GDELT headlines and Kalshi candles, under docs/experiments/news_history.md.
python -m kalshiquant.news_history markets | warmup | stories | hours | minutes | check | choose | approval | final CODE_HASH
Research only. Headlines are untrusted text: they are matched by fixed rules and never followed."""
import hashlib, html, json, math, re, sys, time, zlib
from collections import Counter, defaultdict
from contextlib import contextmanager
from itertools import groupby
import numpy as np, pandas as pd
from .config import DATA, ROOT
from .fees import fee

DIR, REPORTS = DATA / "news_history", ROOT / "reports"
DAY = 86400
TS = lambda s: int(pd.Timestamp(s, tz="UTC").timestamp())
WARM, START, STOP, FINAL_START, FINAL_STOP = map(TS, ("2026-07-01", "2026-07-04", "2026-09-01", "2026-09-01", "2026-12-17"))  # a STOP is the last moment a price may be read; entries end a day earlier
CATEGORIES = ("Politics", "Elections", "Economics", "Entertainment", "Science and Technology")
OUT = re.compile(r"\b(?:bitcoin|crypto\w*|ethereum|solana|dogecoin|stablecoins?|weather|temperature|hurricanes?|tornado\w*|rain\w*|snow\w*|NFL|NBA|WNBA|MLB|NHL|NCAA|UFC|FIFA|soccer|football|basketball|baseball|"
                 r"hockey|tennis|golf|super bowl|world cup|olympics?|sports?|F1|NASCAR|gas prices?|gasoline|diesel)\b", re.I)
MIN_OI = 1000


# ---------- downloads ----------
def client(rate=2.0):
    from .kalshi import Kalshi, Limiter
    api = Kalshi()
    api.lim = Limiter(rate, min(1.0, rate), rate)
    return api


def wanted(s):
    return (s.get("category") in CATEGORIES and float(s.get("volume_fp") or 0) >= MIN_OI and not s["ticker"].startswith("KXAAAGAS")
            and not OUT.search(" ".join([s.get("title") or "", *(s.get("tags") or [])])))


KEEP = ("ticker event_ticker title yes_sub_title open_time close_time status settlement_value_dollars settlement_ts volume_fp").split()


def fetch_markets(api=None):
    """Every contract of the wanted series that traded during the periods, settled or not. Saves progress, so it can be continued."""
    DIR.mkdir(parents=True, exist_ok=True)
    api = api or client()
    ser = {s["ticker"]: s for s in api.get("/series", include_volume="true")["series"] if wanted(s)}
    (DIR / "series.json").write_text(json.dumps({k: {x: s.get(x) for x in ("title", "category", "tags", "fee_type", "fee_multiplier")} for k, s in ser.items()}))
    (DIR / "fees.json").write_text(json.dumps(next(iter(api.get("/series/fee_changes", show_historical="true").values()))))
    part = DIR / "markets.jsonl"
    done = {json.loads(x)["done"] for x in part.open() if x.startswith('{"done"')} if part.exists() else set()
    ok = lambda m: float(m.get("volume_fp") or 0) >= MIN_OI and m["close_time"] > "2026-07-03" and m["open_time"] < "2026-12-16"
    with part.open("a") as f:
        def put(name, ms, series="", src="hist"):
            for m in ms:
                if ok(m):
                    f.write(json.dumps({"series": series, "src": src} | {k: m.get(k) for k in KEEP}) + "\n")
            if name:
                f.write(json.dumps({"done": name}) + "\n")
                f.flush()
        for st in ("open", "closed", "settled"):
            if st not in done:
                more = dict(min_close_ts=TS("2026-07-03")) if st == "settled" else {}
                for k, es in groupby(api.pages("/events", "events", limit=200, status=st, with_nested_markets="true", **more), lambda e: e["series_ticker"]):
                    if k in ser:
                        put(None, [m for e in es for m in e.get("markets") or []], k, "live")
                put(st, [])
                print(st, flush=True)
        for i, k in enumerate(sorted(ser)):
            if k not in done:
                put(k, api.pages("/historical/markets", "markets", limit=1000, series_ticker=k), k)
            if i % 500 == 0:
                print(i, len(ser), time.strftime("%H:%M"), flush=True)
    m = pd.DataFrame([json.loads(x) for x in part.open() if not x.startswith('{"done"')]).drop_duplicates("ticker", keep="last")
    m.to_parquet(DIR / "markets.parquet")
    print(len(m), "contracts", m.event_ticker.nunique(), "events", m.series.nunique(), "series")


# ---------- headlines ----------
def slots(day):
    """Start minutes of GDELT's files: runs that begin 1 minute after each quarter hour."""
    return [day + q * 900 + 60 for q in range(96)]


class Gdelt:
    def __init__(self, rate=2.8):
        import httpx
        from .kalshi import Limiter
        self.http, self.lim = httpx.Client(timeout=40, headers={"User-Agent": "news-rss-reader/1.0"}), Limiter(rate, .2, rate)

    def file(self, minute):
        """(publication time, English headlines) of one file, or None if there is none for that minute."""
        import httpx
        from email.utils import parsedate_to_datetime
        from . import news
        url = time.strftime(news.WEB_URL, time.gmtime(minute))
        for k in range(8):
            self.lim.wait()
            try:
                r = self.http.get(url)
            except httpx.TransportError:
                time.sleep(2 + 3 * k)
                continue
            if r.status_code == 404:
                return None
            if r.status_code == 200:
                break
            time.sleep(5 + 10 * k)
        else:
            raise RuntimeError(f"GDELT refused {url}")
        ts, out = int(parsedate_to_datetime(r.headers["last-modified"]).timestamp()), []
        if not minute < ts < minute + 6 * 3600:
            raise RuntimeError(f"{url}: published {ts - minute} seconds after its minute, so its publication time cannot be trusted")
        for x in zlib.decompressobj(31).decompress(r.content, 60_000_000).decode(errors="replace").splitlines():
            try:
                j = json.loads(x)
            except ValueError:
                continue
            if isinstance(j, dict) and j.get("lang") == "en":
                t, u = " ".join(html.unescape(str(j.get("title") or ""))[:300].split()), str(j.get("url") or "")
                if len(t) > 15 and not news.JUNK.match(t) and not news.stale(t, u, ts):
                    out.append((t, u))
        return ts, out

    def quarter(self, start):
        out = []
        for m in range(start, start + 13 * 60, 60):
            f = self.file(m)
            if f is None:
                break
            out.append(f)
        return out

    def day(self, day):
        """Files of one day in order of publication."""
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(5) as ex:
            return sorted((f for q in ex.map(self.quarter, slots(day)) for f in q), key=lambda f: f[0])


def tokens(s):
    from .markets import words
    s = re.sub(r"['\u2019]s\b", "", str(s)).replace("\u2019", "'").replace(".", "") if s else ""
    return [w for w in words(s) if not w.isdigit()]


def warmup(g=None):
    """How common each word is in headlines of the first three days, before any trade."""
    g, df, n, seen = g or Gdelt(), Counter(), 0, set()
    for d in range(WARM, START, DAY):
        for _, hs in g.day(d):
            for t, _ in hs:
                k = " ".join(tokens(t))
                if k not in seen:
                    seen.add(k)
                    n += 1
                    df.update(set(k.split()))
        print(time.strftime("%F", time.gmtime(d)), n, flush=True)
    (DIR / "words.json").write_text(json.dumps(dict(n=n, df={w: c for w, c in df.items() if c > 1})))


# ---------- matching ----------
GENERIC = set("winner win won winning next first become announce announced say said happen end before after above below least most more less than any other another person people party candidate january february "
              "march april may june july august september october november december jan feb mar apr jun jul aug sep sept oct nov dec year month week day today yes no exactly greater higher lower between during "
              "over under up down there which much new number total united into out from about its it their his her him he she they you your following released release official officially date time result top get "
              "have has do does make go if as not percent point average value level range part rate all single one two three four five best worst big".split())

PARTY = {"democrat", "democratic", "republican", "gop", "independent"}  # a party alone does not say which race


def rarity():
    d = json.loads((DIR / "words.json").read_text())
    return d["df"], d["n"]


class Matcher:
    """Which events a headline is about, by the fixed rules in the plan. `events`: {event: list of (contract title, contract name)}."""
    TITLE, NAMED, RARE, MASS = .8, .4, 1 / 300, 11

    def __init__(self, events, df, n):
        self.df, self.n, self.ev, self.index = df, n, {}, defaultdict(set)
        for e, cs in events.items():
            titles, names = [set(tokens(t)) for t, _ in cs], [tokens(x) for _, x in cs]
            both = set.intersection(*titles)
            title = {w for w in both - GENERIC if len(w) > 1}
            # Names of places, people and things: written with a capital in every title, not only as its first word
            proper = {w for w in title if all(re.search(rf"(?<!^)\b(?-i:[A-Z])(?i:{re.escape(w[1:])})", t.replace("'s", "")) for t, _ in cs)}
            keys = set()
            for x in names:
                x = [w for w in x if w not in GENERIC and w not in PARTY and w not in title and len(w) > 1]
                if x and self.rare(x[-1]):
                    keys.add(frozenset(x[-1:]))
                elif len(x) > 1 and any(map(self.rare, x)):
                    keys.add(frozenset(x))
            if not title:
                continue
            self.ev[e] = (title, sum(map(self.weight, title)), proper, keys)
            for w in {w for w in title if self.rare(w)} | {w for k in keys for w in k if self.rare(w)}:
                self.index[w].add(e)

    def weight(self, w):
        return math.log(self.n / (self.df.get(w, 0) + 1))

    def rare(self, w):
        return self.df.get(w, 0) < self.n * self.RARE

    def possible(self, e):
        """Whether any headline at all could match this event under the limits, judged from its titles and names alone."""
        if e not in self.ev:
            return False
        title, total, proper, keys = self.ev[e]
        return bool(keys) or (len(title) >= 2 and total >= self.MASS and bool(proper) and any(map(self.rare, title)))

    def match(self, headline):
        h = set(tokens(headline))
        out = []
        for e in {e for w in h for e in self.index.get(w, ())}:
            title, total, proper, keys = self.ev[e]
            hit = title & h
            mass = sum(map(self.weight, hit))
            share = mass / total
            if (len(hit) >= 2 and mass >= self.MASS and share >= self.TITLE and proper and proper <= h and any(map(self.rare, hit))) or (hit and share >= self.NAMED and any(k <= h for k in keys)):
                out.append(e)
        return out


OPEN = {"choose"}  # periods that may be read. Only final() adds the last one, for as long as it runs


@contextmanager
def unlocked():
    OPEN.add("final")
    try:
        yield
    finally:
        OPEN.discard("final")


def period(name):
    """First entry time and last price time of a period. The final one is shut except inside its single run."""
    if name not in OPEN:
        raise SystemExit("The final period may only be read by its single run, after the audit.")
    return {"choose": (START, STOP), "final": (FINAL_START, FINAL_STOP)}[name]


def folder(name, what):
    """The final period keeps its files apart from the choosing period's."""
    return what if name == "choose" else f"{name}_{what}"


def contracts(name="choose"):
    a, b = period(name)
    m = pd.read_parquet(DIR / "markets.parquet")
    m["open"], m["close"] = (pd.to_datetime(m[c], format="ISO8601", utc=True).astype("datetime64[s, UTC]").astype("int64") for c in ("open_time", "close_time"))
    return m[(m.open < b - DAY) & (m.close > a)].reset_index(drop=True)


def events(m):
    return {e: list(zip(g.title.fillna(""), g.yes_sub_title.fillna(""))) for e, g in m.groupby("event_ticker")}


def unmatchable(m):
    """Events that no headline can ever match under the fixed limits. They would only ever count as having no news, so both sides leave them out."""
    mt = Matcher(events(m), *rarity())
    return {e for e in m.event_ticker.unique() if not mt.possible(e)}


def story_days(name="choose"):
    """The usual count looks back 73 hours, so the final period's headlines start on 28 August, matched against its own contracts."""
    a, b = period(name)
    return list(range(WARM if name == "choose" else a - 4 * DAY, b - DAY, DAY))


def stories(g=None, name="choose"):
    """Matching headlines only, each with the time GDELT published the file. One file per day, so it can be continued."""
    g, mt, seen, out = g or Gdelt(), Matcher(events(contracts(name)), *rarity()), {}, DIR / folder(name, "stories")
    out.mkdir(exist_ok=True)
    for d in story_days(name):
        f = out / time.strftime("%Y%m%d.parquet", time.gmtime(d))
        if f.exists():
            continue
        rows, files, n = [], [], 0
        for ts, hs in g.day(d):
            files.append(ts)
            n += len(hs)
            for t, u in hs:
                es = seen.get(t)
                if es is None:
                    es = seen[t] = mt.match(t)
                rows += [(ts, e, t, u[:300]) for e in es]
        seen = {}
        pd.DataFrame(files, columns=["ts"]).to_parquet(f.with_suffix(".files"))
        pd.DataFrame(rows, columns=["ts", "event", "title", "url"]).to_parquet(f)
        print(f.stem, len(files), "files", n, "headlines", len(rows), "matches", time.strftime("%H:%M"), flush=True)


def known(news, m):
    """Drops a match that needs a contract which was not open yet when the headline was published."""
    df, n = rarity()
    by = {e: g.sort_values("open", kind="stable") for e, g in m.groupby("event_ticker")}
    opens = {e: g.open.values for e, g in by.items()}
    matchers, memo, keep = {}, {}, []
    for ts, e, t in zip(news.ts, news.event, news.title):
        k = int(np.searchsorted(opens[e], ts, side="right")) if e in opens else 0
        if (e, k, t) not in memo:
            if k and (e, k) not in matchers:
                g = by[e].iloc[:k]
                matchers[e, k] = Matcher({e: list(zip(g.title.fillna(""), g.yes_sub_title.fillna("")))}, df, n)
            memo[e, k, t] = bool(k) and e in matchers[e, k].match(t)
        keep.append(memo[e, k, t])
    return news[np.array(keep, bool)].reset_index(drop=True)


# ---------- prices ----------
def flat(cs):
    x = lambda c, s, k: float(c[s][k + "_dollars"] if k + "_dollars" in c[s] else c[s][k]) if c.get(s) and (c[s].get(k + "_dollars") or c[s].get(k)) is not None else np.nan
    return [(c["end_period_ts"], *(x(c, s, k) for s in ("yes_bid", "yes_ask") for k in ("open", "high", "low", "close")), float(c.get("open_interest_fp") or c.get("open_interest") or 0),
             float(c.get("volume_fp") or c.get("volume") or 0)) for c in cs or []]


COLS = "ts bid_open bid_high bid_low bid ask_open ask_high ask_low ask oi volume".split()


def candles(api, ticker, src, a, b, minutes):
    """[(ticker, *COLS)]. Contracts still on the live list can go several to a request, separated by commas."""
    if b > max(period(p)[1] for p in OPEN):
        raise ValueError("prices after the choosing period stay unread until the final run")
    q = dict(start_ts=int(a), end_ts=int(b), period_interval=minutes)
    if src == "hist":
        return [(ticker, *r) for r in flat((api.get(f"/historical/markets/{ticker}/candlesticks", **q) or {}).get("candlesticks"))]
    ms = (api.get("/markets/candlesticks", market_tickers=ticker, **q) or {}).get("markets") or []
    return [(k["market_ticker"], *r) for k in ms for r in flat(k["candlesticks"])]


SIZE = 400


def plain(jobs):
    return [[t, src, int(a), int(b)] for t, src, a, b in jobs]


def digest(jobs):
    return hashlib.sha256(json.dumps(plain(jobs)).encode()).hexdigest()


def misfit(jobs, name, size=SIZE):
    """Parts on disk that hold anything the job list would not have put there."""
    bad = []
    for f in sorted((DIR / name).glob("*.parquet")):
        k, want = int(f.stem), {}
        for t, _, a, b in jobs[k * size:(k + 1) * size]:
            for x in t.split(","):
                want.setdefault(x, []).append((a, b))
        d = pd.read_parquet(f, columns=["ticker", "ts"])
        for t, g in d.groupby("ticker"):
            inside = np.zeros(len(g), bool)
            for a, b in want.get(t, []):
                inside |= (g.ts.values >= a) & (g.ts.values <= b + 3600)
            if not inside.all():
                bad.append(f.name)
                break
    return bad


def write_record(jobs, name, minutes, size):
    (DIR / name / "jobs.json").write_text(json.dumps(dict(hash=digest(jobs), minutes=minutes, size=size, jobs=plain(jobs))))


def record(name):
    """The job list saved beside the parts, or None. A list that does not fit its own hash is refused."""
    f = DIR / name / "jobs.json"
    if not f.exists():
        return None
    r = json.loads(f.read_text())
    if digest(r["jobs"]) != r["hash"]:
        raise SystemExit(f"{name}/jobs.json was changed after it was written.")
    return r


def adopt(name, jobs, minutes, size=SIZE):
    """Records the job list of parts downloaded before lists were kept, but only if every part fits it."""
    if record(name) and record(name)["hash"] != digest(jobs):
        raise SystemExit(f"{name} already has another job list.")
    if bad := misfit(plain(jobs), name, size):
        raise SystemExit(f"{name}: these parts do not fit the job list: {', '.join(bad[:5])}")
    write_record(jobs, name, minutes, size)


def pull(api, jobs, name, minutes, size=SIZE):
    """Candles for jobs of (ticker, src, start, end), saved in numbered parts so that a stopped run can continue with the same list, and no other."""
    from concurrent.futures import ThreadPoolExecutor
    (DIR / name).mkdir(exist_ok=True)
    old = record(name)
    if old and (old["hash"], old["size"], old["minutes"]) != (digest(jobs), size, minutes):
        raise SystemExit(f"{name} was downloaded for another job list. Nothing was changed.")
    if not old and any((DIR / name).glob("*.parquet")):
        raise SystemExit(f"{name} has parts but no job list. Check them with adopt() first.")
    if not old:
        write_record(jobs, name, minutes, size)
    for k in range(0, len(jobs), size):
        f = DIR / name / f"{k // size:04}.parquet"
        if f.exists():
            continue
        with ThreadPoolExecutor(3) as ex:
            got = list(ex.map(lambda j: candles(api, *j, minutes), jobs[k:k + size]))
        tmp = f.with_suffix(".tmp")
        pd.DataFrame([r for x in got for r in x], columns=["ticker", *COLS]).to_parquet(tmp)
        tmp.replace(f)
        print(name, min(k + size, len(jobs)), "of", len(jobs), time.strftime("%H:%M"), flush=True)


def folders(name, what):
    """A download and its later additions, such as minutes, minutes_2."""
    return [what_ for what_ in [folder(name, what)] + [f"{folder(name, what)}_{k}" for k in range(2, 100)] if (DIR / what_).exists()]


def missing(need, have):
    """The parts of the needed jobs that no job in `have` covers."""
    got, out = defaultdict(list), []
    for t, _, a, b in have:
        for x in t.split(","):
            got[x].append((a, b))
    for t, src, a, b in need:
        for x, y in sorted(got.get(t, [])):
            if x <= a < y:
                a = y
            elif a < x < b:
                out.append((t, src, a, x))
                a = max(a, y)
            if a >= b:
                break
        if a < b:
            out.append((t, src, a, b))
    return out


def recorded(name, what):
    return [tuple(j) for f in folders(name, what) if record(f) for j in record(f)["jobs"]]


def fetch(name, what, need, minutes, join=list):
    """Finishes what was started, then puts anything newly needed in a folder of its own. `join` may put several contracts in one request, after comparing them one by one."""
    api = client()
    for f in folders(name, what):
        if r := record(f):
            pull(api, [tuple(j) for j in r["jobs"]], f, minutes, r["size"])
        else:
            raise SystemExit(f"{f} has no job list. Check it with adopt() first.")
    new = missing(need, recorded(name, what))
    if new:
        k = len(folders(name, what))
        pull(api, join(new), folder(name, what) + (f"_{k + 1}" if k else ""), minutes)


def hour_jobs(name="choose"):
    m, (a, b) = contracts(name), period(name)
    lo, hi = np.maximum(m.open, a - 2 * DAY), np.minimum(m.close + 3600, b)
    return sorted((t, s, int(x), int(y)) for t, s, x, y in zip(m.ticker, m.src, lo, hi) if y > x)


def batches(jobs, longest=9000):
    """Contracts on the live list, joined so that a request stays under the 10,000 candles Kalshi allows."""
    live, out = [j for j in jobs if j[1] == "live"], []
    n = max(1, int(longest * 3600 // max([y - x for *_, x, y in live], default=1)))
    for i in range(0, len(live), n):
        g = live[i:i + n]
        out.append((",".join(j[0] for j in g), "live", min(j[2] for j in g), max(j[3] for j in g)))
    return out


def fetch_hours(name="choose"):
    jobs = hour_jobs(name)
    fetch(name, "hours_live", [j for j in jobs if j[1] == "live"], 60, batches)
    fetch(name, "hours_hist", [j for j in jobs if j[1] != "live"], 60)
    fetch(name, "retry_hours", other_address(empties(name, ["hours"])), 60)


def busy(h):
    """Hours in which a contract could have moved 3 cents within 60 minutes at a tradable quote. Built from the highs and lows, so it can only be too wide."""
    h = h.sort_values(["ticker", "ts"])
    g = h.groupby("ticker")
    top, low = (h.bid_high.fillna(0) + h.ask_high.fillna(1)) / 2, (h.bid_low.fillna(0) + h.ask_low.fillna(1)) / 2
    prev = (g.bid.shift().fillna(0) + g.ask.shift().fillna(1)) / 2  # the quote carried into this hour
    near = (h.ts - g.ts.shift()) <= 3600
    top0, low0 = top.groupby(h.ticker).shift().where(near, prev), low.groupby(h.ticker).shift().where(near, prev)
    move = np.maximum(top, top0) - np.minimum(low, low0)
    ok = (move >= .03 - 1e-9) & (h.oi >= MIN_OI) & (h.ask_low.fillna(1) - h.bid_high.fillna(0) <= .05 + 1e-9) & (h.ask_high > .05) & (h.bid_low < .95)
    return h[ok]


def spans(ts, before=2 * 3600, after=26 * 3600, longest=4800 * 60):
    """Joined time ranges around the busy hours, cut to the longest request Kalshi allows."""
    out = []
    for t in sorted(ts):
        a, b = t - before, t + after
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(x, min(x + longest, b)) for a, b in out for x in range(int(a), int(b), longest)]


def load_parts(*names):
    return pd.concat([pd.read_parquet(f) for n in names for f in sorted((DIR / n).glob("*.parquet"))], ignore_index=True)


def load_hours(name="choose"):
    return load_parts(*folders(name, "hours_live"), *folders(name, "hours_hist"), *folders(name, "retry_hours"))


def load_minutes(name="choose"):
    return load_parts(*folders(name, "minutes"), *folders(name, "retry_minutes"))


SAMPLE = 10  # one event-day in this many supplies the no-news trades


def sampled(event, days):
    """A fixed random choice of event-days that ignores everything but the names, so that only these need minute prices for the no-news side."""
    return np.array([zlib.crc32(f"{event}|{int(d)}".encode()) % SAMPLE == 0 for d in days], bool)


def minute_jobs(name="choose"):
    """Minute prices are read only where a trade is possible: near news, and on the sampled days for the no-news side."""
    m, (a, b) = contracts(name).set_index("ticker"), period(name)
    files, news = load_news(name)
    files = np.unique(files[(files >= a) & (files < b - DAY)])
    cover, h = coverage(files, news), busy(load_hours(name))
    h = h[(h.ts > a) & (h.ts < b - DAY + 3600)].assign(event=lambda x: x.ticker.map(m.event_ticker))
    h = h[~h.event.isin(unmatchable(m.reset_index()))]
    jobs = []
    for e, g in h.groupby("event"):
        # a decision in this hour, or in the next one if nothing changed there
        first, last = np.searchsorted(files, g.ts.values - 3700), np.searchsorted(files, g.ts.values + 3600, side="right")
        burst = np.concatenate([[0], np.cumsum(cover[e][0])]) if e in cover else np.zeros(len(files) + 1)
        near = burst[last] > burst[first]
        near |= sampled(e, (g.ts - 3700) // DAY) | sampled(e, (g.ts + 3600) // DAY)
        for t, x in g[near].groupby("ticker"):
            jobs += [(t, m.src[t], int(s), int(min(z, b))) for s, z in spans(x.ts) if s < min(z, b)]
    return sorted(jobs)


def fetch_minutes(name="choose"):
    fetch(name, "minutes", minute_jobs(name), 1)
    fetch(name, "retry_minutes", other_address(empties(name, ["minutes"])), 1)


def empties(name="choose", kinds=("hours", "minutes")):
    """Needed jobs without a single candle, after any retry: [(kind, job, whether there was trading inside)].
    For minutes, trading means an hourly candle with volume. For hours, it means a contract that opened and closed within the job, since only traded contracts are listed."""
    out, hours = [], load_hours(name)
    for kind in kinds:
        jobs, q = (hour_jobs(name), hours) if kind == "hours" else (minute_jobs(name), load_minutes(name))
        has = {t: np.sort(x.values) for t, x in q.groupby("ticker").ts}
        none = [j for j in jobs if not (j[0] in has and np.searchsorted(has[j[0]], j[2]) < np.searchsorted(has[j[0]], j[3], side="right"))]
        if kind == "hours" and none:
            m = contracts(name).set_index("ticker")
            busy_ = lambda t, a, b: a <= m.open[t] and m.close[t] <= b and float(m.volume_fp[t] or 0) > 0
        else:
            traded = {t: x.values for t, x in hours[(hours.volume > 0) & hours.ticker.isin({j[0] for j in none})].groupby("ticker").ts}
            busy_ = lambda t, a, b: t in traded and bool(((traded[t] - 3600 >= a) & (traded[t] <= b)).any())
        out += [(kind, j, busy_(j[0], j[2], j[3])) for j in none]
    return out


def other_address(rows):
    """The same jobs for Kalshi's other address: historical for live, live for historical."""
    return [(t, "hist" if src == "live" else "live", a, b) for _, (t, src, a, b), _ in rows]


MOST_EMPTY = .01


def hollow_spots(name="choose"):
    """What the plan does not allow about empty answers."""
    out, rows = [], empties(name)
    for kind, jobs in (("hours", hour_jobs(name)), ("minutes", minute_jobs(name))):
        mine = [r for r in rows if r[0] == kind]
        if lost := missing(other_address(mine), recorded(name, f"retry_{kind}")):
            out.append(f"{len(lost)} empty {kind} jobs were not tried at the other address")
        if traded := [r[1][0] for r in mine if r[2]]:
            out.append(f"{len(traded)} empty {kind} jobs had trading inside, such as {traded[0]}")
        need, some = {j[0] for j in jobs}, {j[0] for j in set(jobs) - {r[1] for r in mine}}
        if len(need - some) > MOST_EMPTY * len(need):
            out.append(f"{len(need - some)} of {len(need)} contracts have no {kind} candles at all")
    return out


KINDS = ("hours_live", "hours_hist", "minutes", "retry_hours", "retry_minutes")


def problems(name="choose"):
    """Everything that is missing from the downloads, compared with the full lists of what they should hold. Empty means complete."""
    out = []
    for d in story_days(name):
        f = DIR / folder(name, "stories") / time.strftime("%Y%m%d.parquet", time.gmtime(d))
        if not f.exists() or not f.with_suffix(".files").exists() or not len(pd.read_parquet(f.with_suffix(".files"))):
            out.append(f"headlines of {f.stem}")
    for what in KINDS:
        for f in folders(name, what):
            r = record(f)
            if not r:
                out.append(f"{f}: no job list")
                continue
            want = {f"{k:04}.parquet" for k in range(math.ceil(len(r["jobs"]) / r["size"]))}
            have = {x.name for x in (DIR / f).glob("*.parquet")}
            out += [f"{f}: part {x} missing" for x in sorted(want - have)[:3]] + [f"{f}: part {x} is not in the list" for x in sorted(have - want)[:3]]
            out += [f"{f}: part {x} does not fit the list" for x in misfit(r["jobs"], f, r["size"])[:3]]
    if out:
        return out
    jobs = hour_jobs(name)
    if lost := missing([j for j in jobs if j[1] == "live"], recorded(name, "hours_live")) + missing([j for j in jobs if j[1] != "live"], recorded(name, "hours_hist")):
        return [f"{len(lost)} hourly jobs were never downloaded"]
    if lost := missing(minute_jobs(name), recorded(name, "minutes")):
        return [f"{len(lost)} minute jobs were never downloaded"]
    return hollow_spots(name)


def check(name="choose"):
    if bad := problems(name):
        raise SystemExit("The downloads are not complete: " + "; ".join(bad))
    print("complete")


# ---------- the test ----------
class Path:
    """A contract's quotes. at(t) is what stood at time t, from candles that had ended by then."""
    def __init__(self, ts, bid, ask, oi):
        o = np.argsort(ts, kind="stable")
        self.ts, self.bid, self.ask, self.oi = (np.asarray(x, float)[o] for x in (ts, bid, ask, oi))
        self.bid = np.nan_to_num(self.bid, nan=0.0)
        self.ask = np.where(np.nan_to_num(self.ask, nan=0.0) <= 0, 1.0, self.ask)

    def at(self, t):
        i = np.searchsorted(self.ts, t, side="right") - 1
        pick = lambda v: np.where(i >= 0, v[np.maximum(i, 0)], np.nan)
        return pick(self.bid), pick(self.ask), pick(self.oi)


def coverage(files, news):
    """For every publication time and event with news: headlines in the last hour, the usual hourly number, and the count over six hours.
    `news`: rows of ts, event, title. For the last hour and the usual number, the same title for the same event counts once in 73 hours. The six hours count every headline."""
    out = {}
    for e, g in news.sort_values("ts", kind="stable").groupby("event"):
        last, ts = {}, []
        for t, x in zip(g.ts, g.title):
            k = " ".join(str(x).casefold().split())
            if t - last.get(k, -1e12) > 73 * 3600:
                ts.append(t)
                last[k] = t
        ts = np.array(ts)
        n = lambda t: np.searchsorted(ts, t, side="right")
        every = np.sort(g.ts.values)
        seen = lambda t: np.searchsorted(every, t, side="right")
        hour, usual = n(files) - n(files - 3600), (n(files - 3600) - n(files - 73 * 3600)) / 72
        out[e] = ((hour >= 1) & (hour >= 3 * usual), seen(files) - seen(files - 6 * 3600) == 0)
    return out


def multiplier(base, changes):
    """The fee multiplier of a series at a time, from Kalshi's list of changes. Before the first listed change it is 1."""
    by = defaultdict(list)
    for c in changes:
        by[c["series_ticker"]].append((pd.Timestamp(c["scheduled_ts"]).timestamp(), float(c["fee_multiplier"])))
    past = {k: sorted(v) for k, v in by.items()}

    def mult(s, t):
        v = past.get(s)
        if not v:
            return float(base.get(s, 1))
        return next((m for ts, m in reversed(v) if ts <= t), 1.0)
    return mult


QTY, SPREAD, HOLD = 100, .05, DAY
VARIANTS = {"primary": (.03, DAY, 1), "exit after 4 hours": (.03, 4 * 3600, 1), "moves of 5 cents": (.05, DAY, 1), "against the move": (.03, DAY, -1)}


def trades(paths, meta, files, cover, mult, start, stop, least=.03, hold=DAY, way=1):
    """Every trade of the rule, for news and for no news. `meta`: {ticker: (event, series, close, settlement value or nan)}."""
    assert (np.diff(files) > 0).all(), "`cover` belongs to these publication times, in order"
    when = np.ceil((files + 60) / 60) * 60  # the decision; the order fills one minute later
    good = (files >= start) & (files < stop) & (when + 60 + hold <= stop + DAY)
    never = (np.zeros(len(files), bool), np.ones(len(files), bool))
    rows = []
    for t, p in paths.items():
        event, series, close, value = meta[t]
        b0, a0, _ = p.at(when - 3600)
        b1, a1, oi = p.at(when)
        be, ae, _ = p.at(when + 60)
        move = (b1 + a1 - b0 - a0) / 2
        price = np.where(move * way > 0, ae, 1 - be)
        real = (b0 > 0) & (a0 < 1) & (b1 > 0) & (a1 < 1) & (be > 0) & (ae < 1)  # a missing side is no quote, and no move
        ok = good & real & (np.abs(move) >= least - 1e-9) & (ae - be <= SPREAD + 1e-9) & (ae > be) & (price >= .05 - 1e-9) & (price <= .95 + 1e-9) & (oi >= MIN_OI) & (when + 60 < close)
        idx = np.flatnonzero(ok)
        if not len(idx):
            continue
        out = when[idx] + 60 + hold
        bx, ax, _ = p.at(out)
        burst, quiet = cover.get(event, never)
        quiet = quiet & sampled(event, files // DAY)
        rows.append(pd.DataFrame(dict(ts=when[idx] + 60, ticker=t, event=event, series=series, move=np.abs(move[idx]), yes=(move[idx] * way > 0), price=price[idx], spread=(ae - be)[idx],
                                      bx=bx, ax=ax, settled=close <= out, value=value, burst=burst[idx], quiet=quiet[idx])))
    if not rows:
        return pd.DataFrame()
    d = pd.concat(rows, ignore_index=True)
    d = d[d.burst | d.quiet]
    d = d.sort_values(["ts", "event", "move", "ticker"], ascending=[True, True, False, True], kind="stable").drop_duplicates(["ts", "event"])
    d["arm"] = np.where(d.burst, "news", "no news")
    take, last = [], {}
    for ts, e, arm in zip(d.ts, d.event, d.arm):  # one trade per event in 24 hours
        go = ts - last.get((e, arm), -1e12) >= DAY
        take.append(go)
        if go:
            last[e, arm] = ts
    d = d[take].copy()
    d["exit"] = np.where(d.settled, np.where(d.yes, d.value, 1 - d.value), np.where(d.yes, d.bx, 1 - d.ax))
    d["exit_mid"] = np.where(d.settled | (d.bx <= 0) | (d.ax >= 1), d.exit, np.where(d.yes, (d.bx + d.ax) / 2, 1 - (d.bx + d.ax) / 2))
    d["fee"] = [fee(p, QTY, mult(s, t)) + (0 if done or not 0 < x < 1 else fee(x, QTY, mult(s, t + hold))) for p, s, t, x, done in zip(d.price, d.series, d.ts, d.exit, d.settled)]
    d["unknown"] = d.exit.isna()
    d["mid"] = d.price - d.spread / 2
    d["cost"] = d.price + d.fee / QTY
    d["pnl"] = d.exit - d.cost
    return d.drop(columns=["bx", "ax", "burst", "quiet"]).reset_index(drop=True)


def weights(d, by, n, rng):
    """How often each group is drawn, one column per resample, for every row of d."""
    g, names = pd.factorize(d[by])
    return rng.multinomial(len(names), np.full(len(names), 1 / len(names)), n).T[g]


def interval(d, n=5000, seed=7):
    """Return after fees. The range runs from the lowest low end to the highest high end of resampling by series, event and day."""
    d, out = d.assign(day=d.ts // DAY), {}
    for by in ("series", "event", "day"):
        w = weights(d, by, n, np.random.default_rng(seed))
        r = (d.pnl.values @ w) / np.maximum(d.cost.values @ w, 1e-9)
        out[by] = [float(x) for x in np.quantile(r, [.005, .025, .975, .995])]
    low, high = np.min(list(out.values()), 0), np.max(list(out.values()), 0)
    return dict(trades=len(d), events=d.event.nunique(), series=d.series.nunique(), days=int(d.day.nunique()), roi=d.pnl.sum() / d.cost.sum(), cents=100 * d.pnl.mean(),
                before_costs=100 * (d.exit_mid - d.mid).mean(), won=(d.pnl > 0).mean(), ranges=out, r95=[float(low[1]), float(high[2])], r99=[float(low[0]), float(high[3])])


def versus(d, n=5000, seed=7):
    """News minus no news in cents a contract, within groups of similar move, price and spread, weighted to the news trades.
    News trades with no such partner are left out, and their share is reported."""
    d = d.assign(day=d.ts // DAY)
    d["cell"] = pd.cut(d.move, [0, .05 - 1e-9, .10 - 1e-9, 1], labels=False) * 100 + pd.cut(d.price, [0, .2 - 1e-9, .8 + 1e-9, 1], labels=False) * 10 + (d.spread > .02 + 1e-9)
    news, cells = (d.arm == "news").values, d.cell.values
    both = sorted(set(cells[news]) & set(cells[~news]))

    def diff(w, pay):
        num = den = 0
        for c in both:
            a, b = news & (cells == c), ~news & (cells == c)
            na, nb = w[a].sum(0), w[b].sum(0)
            use = (na > 0) & (nb > 0)
            gap = (pay[a] @ w[a]) / np.maximum(na, 1) - (pay[b] @ w[b]) / np.maximum(nb, 1)
            num, den = num + np.where(use, na * gap, 0), den + np.where(use, na, 0)
        return 100 * num / np.maximum(den, 1)
    one, out = np.ones((len(d), 1)), {}
    for by in ("series", "event", "day"):
        w = weights(d, by, n, np.random.default_rng(seed)).astype(float)
        out[by] = [float(x) for x in np.quantile(diff(w, d.pnl.values), [.025, .975])]
    wide = [min(q[0] for q in out.values()), max(q[1] for q in out.values())]
    return dict(cents=float(diff(one, d.pnl.values)[0]), before_costs=float(diff(one, (d.exit_mid - d.mid).values)[0]), r95=wide, ranges=out, share_unmatched=float(1 - np.isin(cells[news], both).mean()))


def flips(sets, n=5000, seed=5):
    """Luck: how often the best of all variants does as well as the first one, the primary, really did, when each series' later price change has a random direction. Costs stay as they were."""
    names = sorted({s for d in sets for s in d.series})
    sign = np.random.default_rng(seed).choice([-1.0, 1.0], (len(names), n))
    best, real = [], sets[0].pnl.sum() / sets[0].cost.sum()
    for d in sets:
        i = pd.Categorical(d.series, categories=names).codes
        later = (d.exit_mid - d.mid).values
        best.append((later @ sign[i] + (d.pnl.values - later).sum()) / d.cost.sum())
    return (1 + int((np.max(best, 0) >= real - 1e-12).sum())) / (n + 1)


def load_news(name="choose"):
    fs = [DIR / folder(name, "stories") / time.strftime("%Y%m%d.parquet", time.gmtime(d)) for d in story_days(name)]
    news = pd.concat([pd.read_parquet(f) for f in fs], ignore_index=True)
    return np.concatenate([pd.read_parquet(f.with_suffix(".files")).ts.values for f in fs]).astype(float), known(news, contracts(name))


def load_paths(name="choose"):
    mins = load_minutes(name)
    q = pd.concat([load_hours(name), mins])[["ticker", "ts", "bid", "ask", "oi"]].drop_duplicates(["ticker", "ts"], keep="last")
    q = q[q.ticker.isin(set(mins.ticker))]
    return {t: Path(g.ts, g.bid, g.ask, g.oi) for t, g in q.groupby("ticker")}


def approval():
    """One hash of this code, the modules it scores with, and the plan. The final run needs it from whoever audited them."""
    h = hashlib.sha256()
    for f in ("kalshiquant/news_history.py", "kalshiquant/news.py", "kalshiquant/markets.py", "kalshiquant/fees.py", "kalshiquant/luck.py", "docs/experiments/news_history.md"):
        h.update((ROOT / f).read_bytes())
    return h.hexdigest()


def hashes(name):
    """Hashes of the code and plan, of every input file, and of the job lists."""
    fs = [DIR / f for f in ("markets.parquet", "series.json", "fees.json", "words.json")]
    for f in [folder(name, "stories")] + [x for w in KINDS for x in folders(name, w)]:
        fs += sorted(x for x in (DIR / f).iterdir() if x.suffix in (".parquet", ".files", ".json"))
    h = hashlib.sha256()
    for f in fs:
        h.update(f"{f.relative_to(DIR)} {hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
    return dict(code=approval(), inputs=h.hexdigest(), jobs={f: record(f)["hash"] for w in KINDS for f in folders(name, w)})


def score(name):
    """All four variants of one period."""
    from .luck import luck
    a, b = period(name)
    m = contracts(name)
    value = pd.to_numeric(m.settlement_value_dollars, errors="coerce")
    meta = {t: (e, s, c, v) for t, e, s, c, v in zip(m.ticker, m.event_ticker, m.series, m.close, value)}
    files, news = load_news(name)
    base = {k: v["fee_multiplier"] for k, v in json.loads((DIR / "series.json").read_text()).items()}
    mult = multiplier(base, json.loads((DIR / "fees.json").read_text()))
    never, sets, out = unmatchable(m), {}, {}
    paths = {t: p for t, p in load_paths(name).items() if meta[t][0] not in never}
    files = np.unique(files[(files >= a) & (files < b)])
    cover = coverage(files, news)
    for v, (least, hold, way) in VARIANTS.items():
        d = trades(paths, meta, files, cover, mult, a, b - DAY, least, hold, way)
        lost = d[d.unknown].arm.value_counts().to_dict()
        d = d[~d.unknown]
        sets[v] = d
        d.assign(variant=v).to_parquet(DIR / f"{folder(name, 'trades')}_{v.replace(' ', '_')}.parquet")
        out[v] = dict(news=interval(d[d.arm == "news"]), no_news=interval(d[d.arm == "no news"]), versus=versus(d), dropped=lost)
    n = {v: d[d.arm == "news"] for v, d in sets.items()}
    bets = n["primary"].assign(side=lambda x: np.where(x.yes, "yes", "no"), qty=QTY, win=lambda x: x.exit.clip(0, 1), fair=lambda x: x["mid"].clip(.01, .99))
    out["luck_primary"] = luck(bets[["ticker", "price", "side", "qty", "fee", "win", "fair"]].assign(event=bets.series), tried=len(VARIANTS), n=5000)
    out["flips"] = flips(list(n.values()))
    return out


def choose():
    """The choosing period. It writes reports/news_history_choose.json and never touches the final period or the plan, whose hash is part of the approval."""
    check("choose")
    out = score("choose") | dict(hashes=hashes("choose"))
    (REPORTS / "news_history_choose.json").write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out, indent=1, default=float))


# ---------- the single final run ----------
def verdict(out, chose):
    """Every pass rule of the plan. The auditor's agreement comes on top."""
    n, p = out["primary"]["news"], out["primary"]["versus"]
    rules = {"at least 150 news trades": n["trades"] >= 150, "in at least 50 series": n["series"] >= 50, "99% range of the return above zero": n["r99"][0] > 0,
             "95% range of news minus no news above zero": p["r95"][0] > 0, "luck by flipped directions below 5%": out["flips"] < .05,
             "kalshiquant.luck for four variants below 5%": out["luck_primary"]["p"] < .05, "the choosing period made money": chose["primary"]["news"]["roi"] > 0}
    rules = {k: bool(v) for k, v in rules.items()}
    return dict(passed=all(rules.values()), rules=rules)


def fetch_final():
    stories(name="final")
    fetch_hours("final")
    fetch_minutes("final")


def log_run(**row):
    """One more line in the record of runs, which is only ever added to."""
    with (REPORTS / "news_history_runs.jsonl").open("a") as f:
        f.write(json.dumps(dict(ts=int(time.time())) | row) + "\n")


def final_started():
    f = REPORTS / "news_history_runs.jsonl"
    return f.exists() and any(r["period"] == "final" and r["what"] == "start" for r in map(json.loads, f.read_text().splitlines()))


def final(approved=None):
    """Downloads, checks and scores the final period, once. Later runs only show the saved result."""
    f = REPORTS / "news_history_final.json"
    if f.exists():
        text = f.read_text()
        if not text:
            raise SystemExit("A final run started scoring and did not finish. It is not repeated without a new decision.")
        print(text)
        return
    if final_started():
        raise SystemExit("The record of runs already holds a final run. It is not repeated.")
    if not approved or approved != approval():
        raise SystemExit("The final run needs the hash of the audited code and plan (python -m kalshiquant.news_history approval).")
    chosen = REPORTS / "news_history_choose.json"
    chose = json.loads(chosen.read_text()) if chosen.exists() else {}
    if chose.get("hashes", {}).get("code") != approved:
        raise SystemExit("The choosing period has to be scored with this same code first.")
    with unlocked():
        fetch_final()
        check("final")
        marks = hashes("final")
        with f.open("x") as out:  # from here on the one run is used up
            log_run(period="final", what="start", hashes=marks)
            r = score("final")
            v = verdict(r, chose)
            out.write(json.dumps(r | dict(verdict=v, hashes=marks), indent=1, default=float))
            log_run(period="final", what="result", hashes=marks, passed=v["passed"], rules=v["rules"], roi=float(r["primary"]["news"].get("roi", 0)))
    print(f.read_text())


if __name__ == "__main__":
    what = {"markets": fetch_markets, "warmup": warmup, "stories": stories, "hours": fetch_hours, "minutes": fetch_minutes, "check": check, "choose": choose, "approval": lambda: print(approval()), "final": final}
    what[sys.argv[1]](*sys.argv[2:3])
