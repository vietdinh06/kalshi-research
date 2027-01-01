# Handoff

Working notes that carry decisions and next steps between development sessions. Read this first in a new session. Update it at every milestone. The live snapshot below it is automatic.

## Goals
- The most accurate Kalshi prediction system possible, profitable after fees, starting with the NFL, then other sports and markets.
- Honest chronological tests, outside code audited first, paper trading only. Recommending no trades is a valid result.
- A local dashboard with timestamped progress, results and live model output: http://127.0.0.1:8765
- GitHub is used for pushes and free checks only. Nothing that costs money.
- Commit and push freely. Never open or commit a key file.
- The repository should read well to an outside audience: neutral wording, no personal or machine-specific details in tracked files.
- Keep the computer awake while programs run. Make slow commands finish sooner by running independent parts in parallel.

## Decisions already made
- No code from the reviewed repositories is installed or run. See `docs/REPOSITORY_AUDIT.md`.
- Test plan was fixed before looking at prices: `docs/EXPERIMENT_LOG.md`. Fit 2025, validate 2026 weeks 1-9, score week 10 onward once.
- History is a hash-based random sample because Kalshi allows about 4 historical requests a second.
- LightGBM's CVE-2026-92786 is accepted: it needs a malicious model file, and no LightGBM model file is ever loaded.

## Findings so far
- NFL backtest is finished and the held-out weeks are used up. No market type passed. 2,458 held-out trades returned -4.3% (-11.0% to +2.9%).
- Our models were less accurate than the Kalshi midpoint in all seven types. Details and flaws: `docs/EXPERIMENT_LOG.md`.
- Receiving yards made +4.5% in both periods, but neither range excludes zero. Test it only on games after 2026-12-29.
- The strict paper account makes no trades because nothing fully passed.
- `evaluate --final` refuses to run again while `reports/results.json` is final. Do not remove that lock.
- Other sports (22 types, price only) are finished too: no type passed, 595 held-out trades returned -2.6% (-14.0% to +9.2%).
  `kalshiquant.sports final` is locked. Games through 2026-12-29 are used up for these ideas.
- Crypto 15-minute up/down (BTC, ETH) finished: neither passed. BTC rule +11.3% (-12.5% to +45.2%), ETH -11.8%. Final scoring is locked.

## Agent team and live programs (2026-12-29)
- Work is split across subagents with defined jobs. Roles, file ownership and contracts: `docs/AGENTS.md`.
- Trade verdicts are live on the Trades tab (`kalshiquant.verdict run`). The bar for good was lowered on 2026-12-29 by owner decision, after the results were known. Good now needs a positive return on 100+ held-out bets plus the recorded extra checks: BTC 15-minute, NFL receiving yards (last 3 hours before kickoff) and NBA spreads (about one hour before the start, needs `desks run`). All are marked "not proven". Risk limits and the strict paper account are unchanged.
- Metrics cover the retuned models too. Quote 8.1% for passing yards (starters), never 21.9%. Anything that quotes them must match `docs/METRICS.md`.
- Finished, no edge: `crypto_levels`, `economics`, `consistency` (`docs/experiments/`), `weather` (`docs/EXPERIMENT_LOG.md`). `crypto_v2` is frozen, its gain was not confirmed, and it will only be logged beside v1. `nfl_v2` is frozen: better than the old model, worse than Kalshi in all seven types, used for no bets; `nfl_track` logs it beside v1 and Kalshi. Do not edit `nfl_v2.py` or its report's frozen part, or the count restarts. Show only counts from that log until its one look at 440 games. Any pass must survive the results-auditor.
- Cached quotes: `/markets*` prices lag about 8 to 20 seconds. `verdict.py` and `crypto_live.py` read `/markets/orderbooks`. Crypto rows with `src="book"` are the forward test, and its 1,000-bet count starts at the first one; untagged rows are scored apart. The scanner and several desks still read listing prices, but play-money fills use the order book.
- News watchlist (idea from market-pulse-ai): `kalshiquant/news.py` and a News tab. Background information only until its own forward test.
- Trading desks: one play-money account per market type, `docs/AGENTS.md`. Seven run in `kalshiquant.desks`: NFL, crypto, sports, weather, weather_v2 (added 2026-12-30), crypto_levels, economics. Restart `desks` whenever a desk module changes.
- Twenty outside repositories were reviewed for ideas (`docs/repos/`), none used. The scorecard, luck test and look-ahead check are our own code.
- AI assistant (`kalshiquant/ai/`, `.venv-ai`, design in `docs/experiments/ai.md`): document search, MCP server (`.mcp.json`) and LangGraph analyst. The analyst has never been run against the real Claude API; each question is billed, so ask the owner first. After editing indexed documents, rerun `kalshiquant.ai.search eval` and update the README table.
- README style, owner's choice: explain how things are built, the methods and their metrics. No table of betting results; those stay in the experiment log. This replaces the "results table" mentioned in `CLAUDE.md`.
- Weather version 2 (`weather_v2`, `docs/experiments/weather_v2.md`) is frozen in `reports/weather_v2.json`: better than version 1 by 4.2% (evening) and 8.4% (morning) on validation, still worse than Kalshi by 5.5% and 7.3%. Fitted without NAM guidance, which NOAA ended on 2026-11-03. Used for no real or strict paper bets; since 2026-12-30 a separate play-money account, `weather_v2` (`weather_v2_desk.py`), bets it alone past 5 cents, by owner request and expected to lose. Its live log is judged once after 60 market days. Do not edit `weather_v2.py`: its hash marks every logged row. Weather.com is not used: its terms bar automated copying and machine-learning use without written permission.
- Development tools and why each was accepted or refused: `docs/TOOLING_REVIEW.md`.
- Data sources: recent Coinbase candles are cached for 5 minutes per address and can be partial, so the crypto levels desk builds the last 3 minutes from trades. Iowa Environmental Mesonet stops answering for minutes after several full downloads in an hour: do not work around it or rehearse weather repeatedly.
- Reserved, never score early: NFL 2026 week 10 on (already used once), crypto windows from 2026-12-16, weather 2026-10-01 to 12-28. News, non-sports markets 2026-09-01 to 12-15: unread, reserved for one new idea.
- Status 2026-12-31 02:40 CST: all nine programs running on mains power, GitHub checks passing for d488635. No good trades. First weather version 2 decision is due at 15:00 UTC. NFL version 2: the provider restated old statistics, which moved the retrained player forecasts, so the training rows are now saved in `data/nfl_v2/train.parquet` (spare in `data/nfl_v2_backup/`, never rebuild) and the live count restarted with version code 709a28ccb830 before any last-hour row existed. A failed scan is now retried after 2 minutes. At about 18:05 CST check that `data/state/opportunities.json` is under 30 minutes old for the 18:15 to 18:25 NFL snapshot.
- Self-tuning maker rule (`kalshiquant/maker.py`): audited, scored once on 2026-12-30, **not passed**. Worst-case fills +4.5% (-1.4% to +10.3%), first in line +7.2% (+3.9% to +10.4%), which is a ceiling. Taking the price lost 3.7% over all bets. Its September and October 2026 data is used up. Lead worth following: learned resting orders on player props and game lines during play, tested on live order books.
- The first weather version 2 evening forecast (2026-12-30 15:00 CST) saved 120 contracts in 20 cities with all eight sources.
- The first weather version 2 morning forecast (2026-12-31 09:00 CST) saved 120 contracts in 20 cities, but Iowa Environmental Mesonet refused connections from 08:02 to 08:47: station readings (`obs`), `gfs` and `lav` were missing everywhere and `pfm` in Austin, Philadelphia, San Antonio and Seattle. Missing sources got no weight, as the plan says, and each row lists what it had. The first four play-money weather bets came from this weaker forecast. The 15:00 CST forecast the same day had all eight sources in all 20 cities. If mornings keep losing the station readings, a new version with one spaced extra attempt is worth planning; it restarts the live log. The planned scoring stays as written and uses every row; a split by missing sources is description only.
- The first last-hour NFL snapshot (2026-12-31 18:16 CST, BAL at CIN) saved 362 contracts under version 709a28ccb830. Count only, no score until 440 games. That evening the receiving-yards rule marked NO on a Ravens rookie receiver as good while a teammate's absence had made him a full-time player: the model uses past usage and does not see such role changes. The rule was not changed.
- Missed: the weather version 2 morning forecast of 2027-01-01 and the 15:00 CST one the same day. The computer was on battery with the lid closed and slept on and off overnight. Never fill a missed forecast in afterwards. The other programs had gaps of up to about 80 minutes. `caffeinate -i` now also runs, which stops idle sleep on battery while the lid is open; a closed lid on battery still sleeps.

- MCP tools since 2026-12-30: `find_markets` (all open events, list shared by `kalshiquant/markets.py`, refreshed hourly on demand in `data/state/markets.json`) and `market_prices` (live). A session must reconnect the server to see new tools.
- News for every market type, owner's request 2026-12-30: `news_wide.py`, `news_sources.py` (40 feeds) and `news_posts.py` (77 Bluesky accounts, Hacker News), audited twice, started 2026-12-30 evening. **Frozen: do not edit these three, `news.py`, `markets.py` or `fees.py` while it runs; every story keeps a hash of them, and more than one hash means the test cannot pass.** Scored once by `news_wide judge` at 200 trades in 40 series or on 2027-06-30. Feeds no forecast, verdict or desk. No page on the dashboard yet.
- `news_history.py`: the same question on past data, audited twice, choosing period scored once on 2026-12-31: **failed**, -9.9% after costs over 998 trades (99% range -12.1% to -7.7%), slightly negative even before costs, and no better than equal moves without news. Final period (2026-09-01 to 12-15) deliberately not downloaded or scored: keep it for a new idea. Do not edit its plan file or code without a new plan.

## Running in the background
- `kalshiquant.record`: order books to `data/live`. Stops itself at 5 GB or under 20 GB free. On macOS, a `caffeinate -s` tied to it keeps the computer awake on mains power. That guard has no effect on battery: closing the lid there puts every program to sleep, as happened several times between 2026-12-30 20:55 and 2026-12-31 02:37 CST. They resume on their own, but quotes and bets due in the gap are late or missing.
- `kalshiquant.crypto_live run`: forward test of the frozen crypto formulas. Never trades.
- `kalshiquant.verdict run`: trade verdicts, re-quotes NFL and rescans every 30 minutes. Notifies only for good trades.
- `kalshiquant.desks run`: seven play-money accounts; NFL and crypto started 2026-12-29 12:55, under the old `sim run`. `data/sim/*.jsonl` is the record; never edit it.
- `kalshiquant.nfl_track run`: NFL side-by-side log, first snapshot 2026-12-30 19:15 CST. Needs `verdict run`.
- `kalshiquant.news run`: news reader, started 2026-12-29. Its one test is judged once at 150 games (`docs/experiments/news.md`). FinBERT's license is non-commercial.
- `kalshiquant.news_wide run`: news and posts for every market type, prices at 0, 5, 15, 60 minutes and 24 hours. At most 0.3 Kalshi requests a second.
- `kalshiquant.weather_v2 run`: temperature log for versions 1, 2 and Kalshi, `data/live/weather_v2.jsonl`.
- `kalshiquant.server`: dashboard. None of these restart after a reboot. Commands are in `CLAUDE.md`; logs are in `data/state/*.log`.

## Next steps
1. Check that all nine are running. If not, restart them with `nohup ... >> data/state/<name>.log 2>&1 &`.
2. About 2027-01-12: write the resting-order plan in the experiment log, then test it on the recordings plus public trades.
   The 3-second book recordings cannot give an exact queue position, so score a worst and a best case, let only the worst case pass, and drop block trades (`docs/repos/engines.md`).
3. Crypto forward test: judge once per coin at 1,000 bets. At 1,000 bets only a true edge of about 8-9% is reliably detectable, so a miss does not prove there is none. Do not change `reports/crypto_frozen.json`.
4. Test the NFL receiving-yards rule unchanged on games after 2026-12-29.
5. Weather version 2: both first forecasts are checked (see above). Count how many mornings lack `obs` in `data/live/weather_v2.jsonl`. Fix nothing in `weather_v2.py` without accepting that the log restarts.
6. Open, needs the owner's answer: a paid try of the analyst with the real Claude API; a license file; the author email in commits if the repository is ever made public.
7. Security review done (`docs/SECURITY_REVIEW.md`); size caps on downloads and a hashed lock file remain.
