# Agent team

The main agent plans, hands out work, checks results, commits, pushes and talks to the user. Each helper owns the files listed and edits nothing else.

| Agent | Job | Owns |
|---|---|---|
| trade-verdict | Says whether a trade is good, unproven or bad, and alerts on good ones | `kalshiquant/verdict.py`, `tests/test_verdict.py`, `data/state/verdicts.json`, `data/live/verdicts.jsonl` |
| dashboard | The website | `web/`, `kalshiquant/server.py`, `tests/test_server.py` |
| market-research | Tests one new market family at a time | its own `kalshiquant/<market>.py`, `tests/test_<market>.py`, `reports/<market>.json`, `data/<market>/` and `docs/experiments/<market>.md` |
| security-reviewer | Looks for security problems, reports only | `docs/SECURITY_REVIEW.md` |
| results-auditor | Tries to prove a result or verdict wrong, reports only | nothing |

## Rules for every agent
- Follow `CLAUDE.md`. Never open, print, copy or commit `viet.txt` or any key file. No order-placing code. No real money.
- Never edit `kalshiquant/risk.py`, `reports/crypto_frozen.json`, `kalshiquant/crypto_live.py`, `kalshiquant/record.py` or a finished report. Never rerun a locked final test.
- Do not stop or restart the running recorder, crypto_live, server or caffeinate processes. The main agent does restarts.
- All of these share one Kalshi rate limit. New downloads stay within the budget in the table below and back off on HTTP 429.
- Independent slow steps run in parallel, but leave at least half the CPU cores free. No new packages without asking the main agent.
- Do not push. Only market-research may commit, and only its own files by name (plans must be committed before outcomes are seen).
- Need a change in someone else's file? Say so in the report.
- Report back in under 300 words: what was done, what was checked with real output, what failed or was not checked.

## Verdict contract (between trade-verdict and dashboard)
`verdict.check(ticker, side, price=None) -> row`. `side` is `yes` or `no`; `price` is dollars paid per contract for that side, default the live offer. Raises `ValueError` with a plain message on bad input or unknown ticker.

Row: `ticker, title, group ("NFL", "Crypto", ...), side, price, fair, fee, ev` (dollars per contract after fee)`, ev_pct` (ev / (price + fee))`, verdict, reason` (one plain sentence)`, evidence` (how this market type did in testing, one sentence)`, max_stake` (dollars from `risk.size`, 0 unless good)`, ts` (quote time)`, closes`. Numbers may be null when unknown.

Verdicts:
- `good`: this market type passed its held-out test, the edge after fees beats that test's threshold, the quote is fresh and the risk limits allow it.
- `unproven`: the frozen test rule would bet, or the price beats our estimate, but the type has not passed. Never call this good.
- `bad`: expected to lose after fees.
- `unknown`: stale quote, missing data, closed market or no two-sided price.

`data/state/verdicts.json`: `{ts, headline, counts: {good, unproven, bad, unknown}, rows: [row...], recent: [row + {outcome, net}...]}`. `rows` holds every good and unproven one plus the live crypto windows and the least-bad others, at most 200; `counts` covers everything. `recent` is the last 50 good or unproven calls, with `outcome` (1 won, 0 lost, null pending) and `net` per contract.

Website: `GET /api/check?ticker=&side=&price=` returns a row, or HTTP 400 `{error}`. `/api/state` gains `verdicts`.

## Research running in parallel (from 2026-12-29)
| Topic | File name | Kalshi requests a second |
|---|---|---|
| Daily high temperature | `weather` (also owns `docs/EXPERIMENT_LOG.md` until it reports) | 1 |
| Hourly and daily crypto price levels | `crypto_levels` | 0.5 |
| Economic releases and gas prices | `economics` | 0.5 |
| Prices that contradict each other | `consistency` | 0.5 |

- Testing more ideas makes a lucky pass more likely. Each new topic names one primary rule in advance, and passes only if the lower end of its 99% interval is above zero. Everything else is exploratory and cannot pass.
- A pass also has to survive the results-auditor before any verdict may say good.
- Check `git status` before committing, and commit only your own files by name (`git commit -m ... -- <files>`). If git reports a lock, wait and retry; never delete the lock.
