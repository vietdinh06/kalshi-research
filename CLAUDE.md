# Kalshi research platform

Research and paper trading only. There is no order-placing code, and `tests/test_core.py` fails if any is added.

## Rules
- Never read, print, copy or commit `viet.txt` (moved to `~/.kalshi-private/`) or any other key file. Nothing here needs credentials.
- Live trading needs the user's explicit approval and a separate security review.
- Never run or import code from the audited third-party repositories, and never load their pickle or joblib files.
- The held-out weeks (2026 week 10 on) have a single scoring run. Do not tune against them. New ideas need new data.
- New research must pass `tests/test_lookahead.py` and report `kalshiquant.luck` with the number of variants tried.
- Log every experiment in `docs/EXPERIMENT_LOG.md`, including failures.
- Risk limits live in `kalshiquant/risk.py`. Do not loosen them without being asked.

## Commands
- `.venv/bin/python -m pytest -q tests`
- `.venv/bin/python -m kalshiquant.server` dashboard at http://127.0.0.1:8765
- `.venv/bin/python -m kalshiquant.scan` one live scan and paper-account update
- `.venv/bin/python -m kalshiquant.ingest`, `.dataset`, `.evaluate` rebuild the backtest in that order
- `.venv/bin/python -m kalshiquant.record` and `.record stop`: order-book recorder (public data, no orders)
- `.venv/bin/python -m kalshiquant.crypto_live run` and `.crypto_live stop`: live BTC/ETH forecasts, never trades
- `.venv/bin/python -m kalshiquant.verdict check TICKER yes|no [PRICE]`, `.verdict run`, `.verdict stop`: is a trade good, unproven or bad
- `.venv/bin/python -m kalshiquant.desks run`, `.desks stop`: play-money desks. `data/sim/*.jsonl` is the only record of their bets: never edit or delete it
- `.venv/bin/python -m kalshiquant.log "title" "detail" [phase=status]` add to the dashboard log

## README
The user wants `README.md` kept current. Update its status date, results table, tab states and commands in the same commit as any change that affects them.

## Handoff
`docs/HANDOFF.md` carries decisions and next steps between chats. Update it at every milestone and whenever context is getting long.
Hooks save a live snapshot before compaction and load both into each new session.
