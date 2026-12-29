"""Handoff between chats. `save` snapshots live state before compaction; `load` prints everything a new chat needs."""
import json, subprocess, sys, time
from .config import ROOT, STATE

SNAP = STATE / "handoff_snapshot.md"


def sh(*a):
    return subprocess.run(a, cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip()


def alive(name):
    p = STATE / f"{name}.pid"
    pid = p.read_text().split()[-1] if p.exists() and p.read_text().split() else ""
    return f"running (pid {pid})" if pid and sh("ps", "-p", pid, "-o", "pid=") else "not running"


def js(name):
    p = STATE / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def save():
    log = (STATE / "log.jsonl").read_text().splitlines()[-8:] if (STATE / "log.jsonl").exists() else []
    r, i = js("results"), js("ingest")
    out = [f"## Live snapshot, {time.strftime('%Y-%m-%d %H:%M %Z')}", "",
           *[f"- {n}: {alive(n)}" for n in ("ingest", "server", "caffeinate")],
           f"- Price download: {i['done']:,} of {i['total']:,}" if i else "- Price download: no progress file",
           f"- Backtest: {r['verdict']} (final test scored: {r['final']})" if r else "- Backtest: not run",
           f"- Phases: {json.dumps(js('phases'))}", "", "Recent commits:", "```", sh("git", "log", "--oneline", "-6"), "```",
           "Uncommitted files:", "```", sh("git", "status", "--short") or "none", "```", "Latest build log entries:",
           *[f"- {x['title']}: {x['detail']}" for x in map(json.loads, log)]]
    SNAP.write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    save()
    if sys.argv[1:] == ["load"]:
        print((ROOT / "docs" / "HANDOFF.md").read_text() + "\n" + SNAP.read_text())
