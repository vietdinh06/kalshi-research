"""Forward log for NFL forecasts: old chance, version 2 chance and Kalshi's quote for the same contract, saved before the result is known.
Reads public data only and never trades. How it will be judged: docs/experiments/nfl_v2.md.

python -m kalshiquant.nfl_track run    keep logging: about 24 hours, and 60 to 50 minutes, before each kickoff
python -m kalshiquant.nfl_track once   log what is due now. If nothing is due, rehearse the next kickoff and save nothing
python -m kalshiquant.nfl_track stop"""
import os
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "2")
import hashlib, json, math, re, shutil, signal, subprocess, sys, threading, time
from pathlib import Path
import pandas as pd
from . import nfl_v2, pid, scan
from .config import DATA, RAW, STATE
from .ingest import kickoffs
from .sim import Quotes, append

LOG, PID, OPPS = DATA / "live" / "nfl_track.jsonl", STATE / "nfl_track.pid", STATE / "opportunities.json"
WINDOWS = {"day": (24 * 3600, 22 * 3600), "hour": (3600, 3000)}  # seconds before kickoff: opens, closes
SCAN_MAX, INPUT_MAX, CAP, FREE, PAUSE, BATCH, RATE = 45 * 60, 86400, 100_000_000, 20_000_000_000, 60, 100, .2
SERIES = ("KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL", *nfl_v2.PROP)
INPUTS = ("games.csv", "injuries_2026.parquet", "player_week_2026.parquet", "snaps_2026.parquet")
stop = threading.Event()


def say(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def window(kick, now):
    """The snapshot due at this time, or None."""
    return next((n for n, (a, b) in WINDOWS.items() if b <= kick - now <= a), None)


def contract(row, kicks):
    """A scan row with the parts it leaves out: series, game and strike. None if anything is unclear or the kickoff has moved."""
    try:
        s, event, _ = row["ticker"].split("-", 2)
        name = re.fullmatch(r"(.*) \([A-Z]+ at [A-Z]+\)", row["title"]).group(1)
        if s not in SERIES or not math.isfinite(row["model"]):
            return None
        pat = {"KXNFLGAME": None, "KXNFLSPREAD": r".* wins by over (\d+\.5) points?", "KXNFLTOTAL": r"Over (\d+\.5) points(?: scored)?"}.get(s, r".+: (\d+)\+")
        k = float(re.fullmatch(pat, name).group(1)) if pat else 0.0
        gid, kick = kicks[event]
    except (KeyError, AttributeError, ValueError, TypeError):
        return None
    if abs(kick - row["kick_ts"]) > 60:
        return None
    return dict(ticker=row["ticker"], series=s, game_id=gid, yes_sub_title=name, floor_strike=k - .5 if s in nfl_v2.PROP else k, kick_ts=kick, old=row["model"])


def read_scan(now):
    """(scan time, contracts), or a reason why the newest scan cannot be used."""
    try:
        o = json.loads(OPPS.read_text())
        age = now - o["ts"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return None, f"no readable scan ({type(e).__name__})"
    if not -5 <= age <= SCAN_MAX:
        return None, f"the scan is {age / 60:.0f} minutes old"
    kicks = kickoffs()
    q = [contract(r, kicks) for r in o["rows"]]
    if bad := sum(x is None for x in q):
        say(bad, "scan rows skipped: unknown title, game or kickoff")
    return (o["ts"], [x for x in q if x]), ""


def inputs_age(now):
    """Age in seconds of the oldest file version 2 reads for this season. None if one is missing."""
    try:
        return max(now - (RAW / f).stat().st_mtime for f in INPUTS)
    except OSError:
        return None


def freshen():
    """Refresh starters, injuries and stats when more than a day old. Never at the same time as a scan, which writes the same files."""
    a = inputs_age(time.time())
    if a is not None and a <= INPUT_MAX:
        return
    if subprocess.run(["/usr/bin/pgrep", "-f", r"kalshiquant\.scan"], capture_output=True).returncode == 0:
        return say("inputs are old, but a scan is refreshing them")
    try:
        scan.refresh()
        say("inputs refreshed")
    except Exception as e:
        say("input refresh failed:", type(e).__name__, str(e)[:120])


def starters(gids):
    """The quarterbacks version 2 assumes, and whether the schedule named them or the latest starter was carried forward."""
    raw = nfl_v2.load_games(reserved=True)
    g, names = nfl_v2.fill_starters(raw), {}
    for s in ("home", "away"):
        names |= dict(zip(raw[s + "_qb_id"].dropna(), raw[s + "_qb_name"][raw[s + "_qb_id"].notna()]))
    text, out = lambda x: x if isinstance(x, str) else None, {}
    for i, r in g[g.game_id.isin(gids)].iterrows():
        out[r.game_id] = {f"{s}_{k}": v for s in ("home", "away") for k, v in (
            ("qb_id", text(r[s + "_qb_id"])), ("qb", text(names.get(r[s + "_qb_id"]))), ("qb_from", "schedule" if text(raw.loc[i, s + "_qb_id"]) else "last starter"))}
    return out


def version():
    """Changes if the version 2 code or its frozen data changes, so mixed versions can be told apart."""
    z = json.loads(nfl_v2.REPORT.read_text())["frozen"]
    return hashlib.sha256(Path(nfl_v2.__file__).read_bytes() + json.dumps(z, sort_keys=True).encode()).hexdigest()[:12]


def forecast(rows):
    """Version 2 chances with the starters and input age that went into them. Runs again if a file changes underneath it."""
    stamp = lambda: [(RAW / f).stat().st_mtime_ns if (RAW / f).exists() else 0 for f in INPUTS]
    for _ in range(3):
        before, ts, age = stamp(), time.time(), inputs_age(time.time())
        qb, z = starters({r["game_id"] for r in rows}), nfl_v2.chances(pd.DataFrame(rows))
        if stamp() == before:
            break
    else:
        raise RuntimeError("the input files keep changing")
    v2 = dict(zip(z.ticker, z.v2))
    return [r | dict(v2=float(v) if (v := v2[r["ticker"]]) == v else None, v2_ts=ts, inputs_age=age, model=version(), **qb[r["game_id"]]) for r in rows]


class Log:
    """What has been saved. A contract is saved once per snapshot, also after a restart."""
    def __init__(self, path):
        self.path, self.done = Path(path), set()
        for x in self.path.read_text().splitlines() if self.path.exists() else []:
            try:
                e = json.loads(x)
                self.done.add((e["ticker"], e["snapshot"]))
            except (ValueError, KeyError, TypeError):
                pass  # a line cut off by a crash was never a full record

    def full(self):
        if self.path.exists() and self.path.stat().st_size > CAP:
            return "the log has reached 100 MB"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return "less than 20 GB of disk is free" if shutil.disk_usage(self.path.parent).free < FREE else ""

    def add(self, rows):
        rows = [r for r in rows if (r["ticker"], r["snapshot"]) not in self.done]
        if rows:
            append(self.path, rows, sync=True)
            self.done |= {(r["ticker"], r["snapshot"]) for r in rows}
        return len(rows)


def client():
    q = Quotes()
    q.lim.rate = q.lim.hi = RATE
    return q


def quoted(api, rows, keep):
    """Yields batches of rows with their quote. A failed request loses only its own batch, which stays due.
    keep(row, time) decides again after the quote arrives, because kickoff may have passed."""
    for i in range(0, len(rows), BATCH):
        if stop.is_set():
            return
        part = rows[i:i + BATCH]
        try:
            books = api.books([r["ticker"] for r in part])
        except Exception as e:
            say("quotes failed:", type(e).__name__, str(e)[:120])
            continue
        got = time.time()
        yield [r | dict(bid=b["bid"], ask=b["ask"], bid_n=b["bid_n"], ask_n=b["ask_n"], quote_ts=b["ts"]) for r in part
               if (b := books.get(r["ticker"])) and keep(r, b["ts"]) and got < r["kick_ts"]]


def step(api, log):
    """Save every snapshot due now. Returns (rows saved, reason if something due was not saved)."""
    now = time.time()
    got, why = read_scan(now)
    if not got:
        return 0, why
    find = lambda s: [r | dict(snapshot=w) for r in s[1] if (w := window(r["kick_ts"], now)) and (r["ticker"], w) not in log.done]
    if not find(got):
        return 0, ""
    if why := log.full():
        return 0, why
    freshen()
    rows = [r | dict(old_ts=got[0]) for r in find(got)]
    rows, n = forecast(rows), 0
    for part in quoted(api, rows, lambda r, t: window(r["kick_ts"], t) == r["snapshot"] and t - r["old_ts"] <= SCAN_MAX):
        n += log.add(part)
    left = len(rows) - n
    return n, f"{left} due contracts had no quote in time" if left else ""


def rehearse(api):
    """Everything a snapshot does, for the next kickoff, without saving."""
    got, why = read_scan(time.time())
    if not got:
        return why
    if not (ahead := [r for r in got[1] if r["kick_ts"] > time.time()]):
        return "no contract ahead"
    k = min(r["kick_ts"] for r in ahead)
    rows = forecast([r | dict(old_ts=got[0], snapshot="rehearsal") for r in ahead if r["kick_ts"] == k])
    return [r for part in quoted(api, rows, lambda r, t: t < r["kick_ts"]) for r in part]


def once():
    n, why = step(api := client(), Log(LOG))
    if n or why:
        return say(n, "rows saved.", why)
    z = rehearse(api)
    if isinstance(z, str):
        return say("Nothing due, and no rehearsal:", z)
    say(f"Nothing due. Rehearsal for the next kickoff, not saved: {len(z)} contracts, {sum(r['v2'] is None for r in z)} without a version 2 chance.")
    for r in {r["series"]: r for r in reversed(z)}.values():
        print(json.dumps(r))


def run():
    api, log, last = client(), Log(LOG), ""
    say("logging to", LOG, "with", len(log.done), "rows so far")
    while not stop.is_set():
        try:
            n, why = step(api, log)
        except Exception as e:  # keep going, but show it
            n, why = 0, f"{type(e).__name__}: {str(e)[:200]}"
        if n:
            say(n, "rows saved")
        if why and why != last:
            say(why)
        last = why
        stop.wait(PAUSE)


def main(cmd):
    if cmd == "stop":
        return print("stopping" if pid.stop(PID, "nfl_track") else "not running")
    if not pid.claim(PID, "nfl_track"):  # one writer at a time, `once` included
        sys.exit("Already running.")
    try:
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *_: stop.set())
        once() if cmd == "once" else run()
    finally:
        pid.release(PID)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("run", "stop", "once"):
        sys.exit(__doc__)
    main(sys.argv[1])
