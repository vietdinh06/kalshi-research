"""Build log and phase tracker shown on the dashboard.
usage: python -m kalshiquant.log "title" "detail" [phase=status ...]"""
import json, sys, time
from .config import STATE

PHASES = ["Research and repo audit", "Kalshi data", "NFL data and features", "Forecasting models",
          "Valuation and backtest", "Live paper trading", "Dashboard", "Other sports and markets", "Security review"]


def main():
    title, detail, *upd = sys.argv[1:]
    with (STATE / "log.jsonl").open("a") as f:
        f.write(json.dumps({"ts": time.time(), "title": title, "detail": detail}) + "\n")
    p = STATE / "phases.json"
    ph = json.loads(p.read_text()) if p.exists() else {n: "todo" for n in PHASES}
    for u in upd:
        i, s = u.split("=")
        assert s in ("todo", "active", "done", "blocked")
        ph[PHASES[int(i)]] = s
    p.write_text(json.dumps(ph))


if __name__ == "__main__":
    main()
