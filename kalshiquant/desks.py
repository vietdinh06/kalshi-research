"""Runs every trading desk and its play-money account in one process. Public data, no real orders.
python -m kalshiquant.desks run | stop | once [--data DIR]

Each desk forecasts in its own thread, so a slow or broken one cannot stop the others. Only the main thread touches the accounts.
Rules: docs/experiments/sim.md. Contract: "Trading desks" in docs/AGENTS.md."""
import fcntl, json, math, re, shutil, signal, sys, threading, time
from pathlib import Path
from . import pid, sim
from . import verdict as V
from .config import DATA, STATE
from .crypto import MINUTES
from .crypto_live import RULE

LOG_CAP, FREE = 100e6, 20e9        # bytes per desk log; stop logging when the disk has less than this left
SAME, AGAIN = .005, 6 * 3600       # a row whose chance and prices moved less than this is logged again only after 6 hours
SHOW, SCORE_S = 200, 60
QUIET = (22, 45)                   # seconds of each minute for everything but crypto bets, whose signals come in the first 20
TICKER = re.compile(r"[A-Za-z0-9._-]{1,100}")
stop = threading.Event()


def say(label, e):
    print(time.strftime("%F %T"), label, type(e).__name__, str(e)[:200], flush=True)


# ---------- the first two desks, in the shape every desk uses ----------
def nfl():
    """Every contract our model priced, with the re-quote taken nearest to that forecast. The scan does not say when it read a price, so its own prices are not used."""
    d, q = V.load(V.OPPS), V.load(V.QUOTES).get("quotes") or {}
    made, rows = d.get("ts") or 0, []
    for x in d.get("rows", []):
        g, p, k = sim.GAME.fullmatch(x["title"]), x.get("model"), q.get(x["ticker"]) or {}
        if not g or not isinstance(p, (int, float)) or not k.get("open") or abs((k.get("ts") or 0) - made) > 300:
            continue
        series, code = x["ticker"].split("-")[:2]
        yes, no = (sim.describe(series, g[1], s, g[2], g[3]) for s in ("yes", "no"))
        rows.append(dict(ticker=x["ticker"], title=x["title"], plain=yes, plain_no=no, chance=p, bid=k["bid"], ask=k["ask"], quote_ts=k["ts"], forecast_ts=made,
                         event=code, starts=x["kick_ts"], closes=k.get("closes") or x["kick_ts"] + 3 * 3600, why=x["why"] + "."))
    return dict(ts=made, name="nfl", rule=sim.TEXT["nfl"], note=sim.NOTE["nfl"], every=60, rows=rows)


def crypto():
    """The frozen forecasts at the tested minutes. forecast_ts is the minute mark, the time of the coin price they use."""
    d, rows = V.load(V.VIEW), []
    for coin, x in (d.get("now") or {}).items():
        minute = x["ts"] // 60 * 60
        if coin not in RULE or (minute - (x["close"] - 900)) / 60 not in MINUTES or x["ts"] - minute < 3:
            continue
        at = time.strftime("%I:%M %p", time.localtime(x["close"])).lstrip("0")
        rows.append(dict(ticker=x["ticker"], title=f"{coin} 15-minute window ending {at}", plain=f"{coin} ends at or above ${x['strike']:,.2f} at {at}",
                         plain_no=f"{coin} ends below ${x['strike']:,.2f} at {at}", chance=x["p"][RULE[coin][0]], bid=x["bid"], ask=x["ask"], quote_ts=x["ts"], forecast_ts=minute,
                         event=str(int(x["close"])), closes=x["close"], why=f"{coin} was at ${x['price']:,.2f}.", src=x.get("src")))
    return dict(ts=d.get("ts"), name="crypto", rule=sim.TEXT["crypto"], note=sim.NOTE["crypto"], every=5, rows=rows)


def modules():
    """{desk: signals function} for every desk that is ready. One that will not import is reported and skipped."""
    def sports():
        from . import sports_desk as m
        return m

    def weather():
        from . import weather_desk as m
        return m

    def weather_v2():
        from . import weather_v2_desk as m
        return m

    def crypto_levels():
        from . import crypto_levels_desk as m
        return m

    def economics():
        from . import economics_desk as m
        return m
    out = dict(nfl=nfl, crypto=crypto)
    for f in (sports, weather, weather_v2, crypto_levels, economics):
        try:
            if fn := getattr(f(), "signals", None):
                out[f.__name__] = fn
        except (Exception, SystemExit) as e:
            if not Path(__file__).with_name(f"{f.__name__}_desk.py").exists():
                continue  # not built yet
            say(f"{f.__name__} import", e)
    return out


# ---------- one desk ----------
def usable(x, now):
    num = lambda k: isinstance(x.get(k), (int, float)) and not isinstance(x.get(k), bool) and math.isfinite(x[k])
    return (isinstance(x, dict) and isinstance(x.get("ticker"), str) and TICKER.fullmatch(x["ticker"]) and all(num(k) for k in ("chance", "bid", "ask", "quote_ts", "forecast_ts", "closes"))
            and 0 < x["chance"] < 1 and 0 < x["bid"] < x["ask"] < 1 and max(x["quote_ts"], x["forecast_ts"]) <= now + 5 and x.get("event") not in (None, "")
            and all(isinstance(x.get(k), str) for k in ("title", "plain", "why")) and (x.get("starts") is None or num("starts")))


class Desk:
    """Calls one signals() function on time, publishes the answer and logs the forecasts before their outcome is known."""
    def __init__(self, name, signals, log, out):
        self.name, self.signals, self.log, self.out = name, signals, Path(log), Path(out)
        self.latest, self.error, self.full, self.seen, self.last, self.held = None, None, False, set(), {}, set()
        if self.log.exists():
            for x in self.log.read_text().splitlines():
                try:
                    self.remember(json.loads(x))
                except (ValueError, KeyError, TypeError):
                    pass  # a line cut off by a crash

    def remember(self, x):
        self.seen.add((x["ticker"], x["forecast_ts"]))
        self.last[x["ticker"]] = x

    def fresh(self, x):
        """Worth a line: a new forecast that differs from the last one, or is 6 hours newer, or belongs to a bet whose price we follow."""
        if (x["ticker"], x["forecast_ts"]) in self.seen:
            return False
        o = self.last.get(x["ticker"])
        return not o or x["ticker"] in self.held or x["forecast_ts"] - o["forecast_ts"] >= AGAIN or any(abs(x[k] - o[k]) >= SAME - 1e-9 for k in ("chance", "bid", "ask"))

    def write(self, rows, now):
        new = [{k: x[k] for k in ("ticker", "event", "chance", "bid", "ask", "quote_ts", "forecast_ts", "closes")} | dict(logged=round(now, 1)) | ({"src": x["src"]} if x.get("src") else {})
               for x in rows if now < min(x["closes"], x.get("starts") or math.inf) and self.fresh(x)]
        if not new:
            return
        self.full = self.log.exists() and self.log.stat().st_size > LOG_CAP or shutil.disk_usage(self.log.parent.parent).free < FREE
        if not self.full:
            sim.append(self.log, new)
            for x in new:
                self.remember(x)

    def once(self):
        """One call. A failure is shown and leaves the last good answer to go stale by itself."""
        try:
            d = self.signals()
            now = time.time()
            rows = [x for x in d["rows"] if usable(x, now)]
            d = {k: d.get(k) for k in ("ts", "name", "rule", "note", "every")} | dict(rows=rows)
            if not isinstance(d["rule"], str) or not isinstance(d["note"], str):
                raise ValueError("signals() needs a rule and a note")
            self.write(rows, now)
            self.latest, self.error = d, None
        except (Exception, SystemExit) as e:
            self.error = f"{type(e).__name__}: {str(e)[:150]}"
            say(f"{self.name} signals", e)
        self.publish()

    def publish(self):
        d = self.latest or dict(ts=None, name=self.name, rows=[])
        top = sorted(d["rows"], key=lambda x: -abs(x["chance"] - (x["bid"] + x["ask"]) / 2))[:SHOW]
        try:
            save(self.out, d | dict(rows=top, total=len(d["rows"]), checked=time.time(), error=self.error, log_full=self.full))
        except (OSError, ValueError) as e:
            say(f"{self.name} file", e)

    def loop(self):
        while not stop.is_set():
            t0 = time.time()
            self.once()
            every = (self.latest or {}).get("every") or 60
            stop.wait(max(1, min(max(every, 5), 3600) - (time.time() - t0)))


def save(path, o):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(o, allow_nan=False))
    tmp.replace(path)


# ---------- the accounts ----------
class Floor:
    def __init__(self, folder, live, state, signals):
        self.folder, self.state = Path(folder), Path(state)
        self.desks = {n: Desk(n, f, Path(live) / f"desk_{n}.jsonl", self.state / f"desk_{n}.json") for n, f in signals.items()}
        old = [n for n in sim.RULES if (self.folder / f"{n}.jsonl").exists()]  # an account outlives its desk, so its bets still settle
        self.acc = {n: sim.Account(n, folder) for n in sim.RULES if n in old or n in ("nfl", "crypto")}
        self.due, self.used, self.told = {n: 0.0 for n in sim.RULES}, {}, set()
        self.api, self.check, self.wrote, self.errors = sim.Quotes(), 0.0, 0.0, 0
        for n in ("nfl", "crypto"):
            self.acc[n].begin(time.time())

    def attempt(self, label, f, *a):
        try:
            return f(*a)
        except Exception as e:  # keep going after a failed request, but show it
            self.errors += 1
            say(label, e)

    def settle(self, a, due):
        if due:
            a.settle(self.api.markets([b["ticker"] for b in due]), time.time())

    def bet(self, n, f, d):
        """Place this desk's bets. None means the request failed. The chart shows the fee and spread at once."""
        a = self.acc[n]
        if got := self.attempt(f"{n} bets", f, a, self.api, d):
            a.point(time.time(), {})
        return got

    def join(self):
        """Open an account for a desk the first time it answers. Its start is that moment, whatever the others have done."""
        for n, k in self.desks.items():
            d = k.latest
            if n in ("nfl", "crypto") or n not in sim.RULES or not d:
                continue
            text = dict(text=d["rule"], note=d["note"])
            if n not in self.acc:
                self.acc[n] = sim.Account(n, self.folder)
            if n not in self.told:  # begin() writes nothing if the account is open and its rules are the same
                self.acc[n].begin(time.time(), text)
                self.told.add(n)

    def offers(self, n):
        """A new answer from a desk, once."""
        d = self.desks[n].latest if n in self.desks and n in self.acc else None
        if d and d["rows"] and self.used.get(n) is not d:
            return d

    def visit(self, n):
        """Settle, revalue and, for NFL, bet. About 10 seconds of requests at most."""
        a = self.acc[n]
        self.due[n] = time.time() + a.R["every"] - 20
        self.attempt(f"{n} settle", self.settle, a, list(a.open.values()))
        self.attempt(f"{n} value", sim.revalue, a, self.api, time.time())
        if n == "nfl":
            self.bet(n, sim.nfl_bets, V.load(V.OPPS))

    def step(self, everything=False):
        c, now, changed = self.acc["crypto"], time.time(), False
        changed |= bool(self.bet("crypto", sim.crypto_bets, V.load(V.VIEW)))
        self.join()
        others = [n for n in self.acc if n != "crypto"]
        quiet = everything or QUIET[0] <= time.time() % 60 <= QUIET[1]
        for n in others:
            if n != "nfl" and (d := self.offers(n)) and (quiet or sim.RULES[n]["fresh_s"] < 60):  # a forecast that is stale in seconds cannot wait
                got = self.bet(n, sim.desk_bets, d)
                if got is not None:  # after a failed request, try again until the forecast is too old
                    self.used[n] = d
                changed |= bool(got)
        if (everything or now % 60 > 21) and now >= self.check:
            self.check, k = now + 20, len(c.closed)
            self.attempt("crypto settle", self.settle, c, [b for b in c.open.values() if time.time() > b["closes"] + 5])
            changed |= len(c.closed) > k
        if (everything or now % 60 > 21) and now >= self.due["crypto"]:
            self.due["crypto"], changed = now // 60 * 60 + 60, True
            self.attempt("crypto value", sim.revalue, c, self.api, now)
        # one visit a step, longest overdue first, so crypto is looked at in between
        ready = sorted((n for n in others if time.time() >= self.due[n]), key=self.due.get)
        for n in ready if everything else ready[:1] if QUIET[0] <= time.time() % 60 <= QUIET[1] else []:
            self.visit(n)
            changed = True
        for n, k in self.desks.items():
            if n in self.acc:
                k.held = {b["ticker"] for b in self.acc[n].open.values()}
        if changed or now - self.wrote > 15:
            self.publish()

    def publish(self):
        now = self.wrote = time.time()
        save(self.state / "sim.json", dict(ts=now, errors=self.errors, accounts={k: a.view(now) for k, a in self.acc.items() if a.started}))


def score():
    """Grade the desks about once a minute, in its own thread because a pass can take 25 seconds."""
    while not stop.wait(SCORE_S):
        try:
            from . import scorecard
            scorecard.once()
        except (Exception, SystemExit) as e:
            say("scorecard", e)


def main(cmd, folder=None):
    test = Path(folder) if folder else None
    accounts, live, state = (test, test / "live", test) if test else (DATA / "sim", DATA / "live", STATE)
    mine = state / "desks.pid"
    if cmd == "stop":
        return print("stopping" if pid.stop(mine, "desks") else "not running")
    accounts.mkdir(parents=True, exist_ok=True)
    live.mkdir(parents=True, exist_ok=True)
    with open(accounts / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the same lock as the older sim loop: two writers could double-bet
        except OSError:
            sys.exit("Already running, or the older sim loop has not finished stopping.")
        if not pid.claim(mine, "desks"):
            sys.exit("Already running.")
        try:
            for s in (signal.SIGTERM, signal.SIGINT):
                signal.signal(s, lambda *_: stop.set())
            floor = Floor(accounts, live, state, modules())
            print(time.strftime("%F %T"), "desks:", ", ".join(floor.desks), flush=True)
            if cmd == "once":
                for d in floor.desks.values():
                    d.once()
                return floor.step(everything=True)
            for f in [d.loop for d in floor.desks.values()] + ([] if test else [score]):  # a trial must not overwrite the real scorecard
                threading.Thread(target=f, daemon=True).start()
            while not stop.is_set():
                floor.step()
                stop.wait(1)
            floor.publish()
        finally:
            pid.release(mine)


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("run", "stop", "once") or a[1:] and (len(a) != 3 or a[1] != "--data"):
        sys.exit(__doc__)
    main(a[0], a[2] if len(a) == 3 else None)
