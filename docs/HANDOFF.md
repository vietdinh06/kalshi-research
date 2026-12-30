# Handoff

Read this first in a new or compacted chat. Update it at every milestone and before compaction. The live snapshot below it is automatic.

## What the user asked for
- The most accurate, profitable-after-fees Kalshi prediction system possible, starting with the NFL, then other sports and markets.
- Follow the pasted master prompt: audit repos, honest chronological tests, paper trading only, allowed to recommend no trades.
- A local website showing timestamped progress, results and live model output, kept up to date: http://127.0.0.1:8765
- A private GitHub repo for pushes and free checks only. Nothing that costs money, so no Claude review job.
- Commit and push freely. Never commit `viet.txt`. Do not open it.
- Keep the Mac awake overnight (caffeinate). Make slow commands finish sooner by running independent parts in parallel.

## Decisions already made
- No third-party repo code is installed or run. See `docs/REPOSITORY_AUDIT.md`.
- Test plan was fixed before looking at prices: `docs/EXPERIMENT_LOG.md`. Fit 2025, validate 2026 weeks 1-9, score week 10 onward once.
- History is a hash-based random sample because Kalshi allows about 4 historical requests a second.
- LightGBM's CVE-2026-92786 is accepted: it needs a malicious model file, and none are ever loaded.

## Findings so far
- NFL backtest is finished and the held-out weeks are used up. No market type passed. 2,458 held-out trades returned -4.3% (-11.0% to +2.9%).
- Our models were less accurate than the Kalshi midpoint in all seven types. Details and flaws: `docs/EXPERIMENT_LOG.md`.
- Receiving yards made +4.5% in both periods, but neither range excludes zero. Test it only on games after 2026-12-29.
- The live scanner works (1,256 contracts priced) and makes no trades because nothing passed.
- `evaluate --final` refuses to run again while `reports/results.json` is final. Do not remove that lock.

- Other sports (22 types, price only) are finished too: no type passed, 595 held-out trades returned -2.6% (-14.0% to +9.2%).
  `kalshiquant.sports final` is locked. Games through 2026-12-29 are used up for these ideas.

- Crypto 15-minute up/down (BTC, ETH) finished: neither passed. BTC rule +11.3% (-12.5% to +45.2%), ETH -11.8%. Final scoring is locked.
- 2026-12-29: the user approved the recorder and background running, and asked for crypto up/down markets with formulas from the web.

## Agent team (2026-12-29)
- The user asked for work to be split across subagents, more of them on market research, and to be told whether a trade is good or not. Roles, file ownership and contracts: `docs/AGENTS.md`.
- Trade verdicts are live on the Trades tab (`kalshiquant.verdict run`). On 2026-12-29 the user asked for a lower, more aggressive bar. Good now needs a positive return on 100+ held-out bets plus the recorded extra checks: BTC 15-minute, NFL receiving yards (last 3 hours before kickoff) and NBA spreads (about one hour before the start, needs `desks run`). All are marked "not proven". Risk limits and the strict paper account are unchanged.
- Metrics cover the retuned models too. Quote 8.1% for passing yards (starters), never 21.9%. `resume_metrics.txt` must match `docs/METRICS.md`.
- Finished, no edge: `crypto_levels`, `economics`, `consistency` (`docs/experiments/`), `weather` (`docs/EXPERIMENT_LOG.md`). `crypto_v2` is frozen, its gain was not confirmed, and it will only be logged beside v1. `nfl_v2` is frozen: better than the old model, worse than Kalshi in all seven types, used for no bets; `nfl_track` logs it beside v1 and Kalshi. Do not edit `nfl_v2.py` or its report's frozen part, or the count restarts. Show only counts from that log until its one look at 440 games. Any pass must survive the results-auditor.
- Cached quotes: `/markets*` prices lag about 8 to 20 seconds. `verdict.py` and `crypto_live.py` read `/markets/orderbooks`. Crypto rows with `src="book"` are the forward test, and its 1,000-bet count starts at the first one; untagged rows are scored apart. The scanner and several desks still read listing prices, but play-money fills use the order book.
- News watchlist (user request, inspired by market-pulse-ai) live: `kalshiquant/news.py` and a News tab. Background information only until its own forward test.
- Trading desks (user request): one play-money account per market type, `docs/AGENTS.md`. All six run in `kalshiquant.desks` since 2026-12-29 17:12: NFL, crypto, sports, weather, crypto_levels, economics. Restart `desks` whenever a desk module changes.
- The 20 repositories in the user's list: both groups reviewed (`docs/repos/`), none used. Building our own scorecard, luck test and look-ahead check from their ideas.
- `viet.txt` was moved unopened to `~/.kalshi-private/` with the user's approval. Never read it.

## Claude Code tools (user request, 2026-12-29)
- Installed for this project: RTK, Context Mode, Superpowers, Context7. ccusage runs on demand. Claude-Mem is held for the user's decision. Details: `docs/TOOLING_REVIEW.md`.
- `resume_metrics.txt` is the user's private resume file. Git ignores it.

## Running in the background (started by Claude, approved by the user)
- `kalshiquant.record`: order books to `data/live`. Stops itself at 5 GB or under 20 GB free. A `caffeinate -s` tied to it keeps the Mac awake on AC.
- `kalshiquant.crypto_live run`: forward test of the frozen crypto formulas. Never trades.
- `kalshiquant.verdict run`: trade verdicts, re-quotes NFL and rescans every 30 minutes. Notifies only for good trades.
- `kalshiquant.desks run`: six play-money accounts; NFL and crypto started 2026-12-29 12:55, under the old `sim run`. `data/sim/*.jsonl` is the record; never edit it.
- `kalshiquant.nfl_track run`: NFL side-by-side log, first snapshot 2026-12-30 19:15 CST. Needs `verdict run`.
- `kalshiquant.news run`: news reader, started 2026-12-29. Its one test is judged once at 150 games (`docs/experiments/news.md`). FinBERT's license is non-commercial.
- `kalshiquant.server`: website. None of these restart after a reboot. Commands are in `CLAUDE.md`; logs are in `data/state/*.log`.

## Next steps
1. Check that all five are running. If not, restart them with `nohup ... >> data/state/<name>.log 2>&1 &`.
2. About 2027-01-12: write the resting-order plan in the experiment log, then test it on the recordings plus public trades.
   The 3-second book recordings cannot give an exact queue position, so score a worst and a best case, let only the worst case pass, and drop block trades (`docs/repos/engines.md`).
3. Crypto forward test: judge once per coin at 1,000 bets. At 1,000 bets only a true edge of about 8-9% is reliably detectable, so a miss does not prove there is none. Do not change `reports/crypto_frozen.json`.
4. Test the NFL receiving-yards rule unchanged on games after 2026-12-29.
5. Security review done (`docs/SECURITY_REVIEW.md`); size caps on downloads and a hashed lock file remain.
