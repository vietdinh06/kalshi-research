# Agent team

Development work is divided among AI coding agents with fixed roles. The main agent plans, hands out work, checks results, commits, pushes and reports to the project owner. Each helper owns the files listed and edits nothing else.

| Agent | Job | Owns |
|---|---|---|
| trade-verdict | Says whether a trade is good, unproven or bad, and alerts on good ones | `kalshiquant/verdict.py`, `tests/test_verdict.py`, `data/state/verdicts.json`, `data/live/verdicts.jsonl` |
| trade-verdict (also) | NFL ranking and price history for charts | `kalshiquant/board.py`, `tests/test_board.py` |
| paper-sim | One play-money account per trading desk | `kalshiquant/desks.py`, `kalshiquant/sim.py`, `tests/test_desks.py`, `tests/test_sim.py`, `docs/experiments/sim.md`, `data/sim/`, `data/state/sim.json` |
| sports-desk | Live play-money signals for NBA, NHL and English soccer | `kalshiquant/sports_desk.py`, `tests/test_sports_desk.py`, `docs/experiments/sports_desk.md`, `reports/sports_frozen.json` |
| scorecard | Grades every desk's forecasts against Kalshi's price | `kalshiquant/scorecard.py`, `tests/test_scorecard.py`, `data/state/scorecard.json`, `data/state/scorecard_settled.json` |
| nfl-tuning | Makes the NFL forecasts more accurate | `kalshiquant/nfl_v2.py`, `tests/test_nfl_v2.py`, `docs/experiments/nfl_v2.md`, `reports/nfl_v2.json`, `data/nfl_v2/` |
| crypto-tuning | Makes the BTC and ETH forecasts more accurate | `kalshiquant/crypto_v2.py`, `tests/test_crypto_v2.py`, `docs/experiments/crypto_v2.md`, `reports/crypto_v2.json`, `data/crypto_v2/` |
| test-tools | Look-ahead check and luck test for research | `kalshiquant/luck.py`, `tests/test_luck.py`, `tests/test_lookahead.py` |
| repo-review (two) | Reads outside repositories for ideas and risks, never runs them | `docs/repos/<group>.md` |
| dashboard | The website | `web/`, `kalshiquant/server.py`, `tests/test_server.py` |
| news-signals | News watchlist, sentiment and its test | `kalshiquant/news.py`, `tests/test_news.py`, `docs/experiments/news.md`, `data/news/`, `data/watchlist.json`, `data/state/news.json` |
| news-signals | News and posts for every market type, frozen forward test | `kalshiquant/news_wide.py`, `news_sources.py`, `news_posts.py`, their tests and `docs/experiments/news_*.md`, `data/news_wide/`, `data/state/news_wide.json` |
| market-research | Tests one new market family at a time | its own `kalshiquant/<market>.py`, `tests/test_<market>.py`, `reports/<market>.json`, `data/<market>/` and `docs/experiments/<market>.md` |
| security-reviewer | Looks for security problems, reports only | `docs/SECURITY_REVIEW.md` |
| results-auditor | Tries to prove a result or verdict wrong, reports only | nothing |

## Rules for every agent
- Follow `CLAUDE.md`. Never open, print, copy or commit any key file. No order-placing code. No real money.
- Never edit `kalshiquant/risk.py`, `reports/crypto_frozen.json`, `kalshiquant/crypto_live.py`, `kalshiquant/record.py` or a finished report. Never rerun a locked final test.
- Do not stop or restart the running recorder, crypto_live, server or keep-awake processes. The main agent does restarts.
- All of these share one Kalshi rate limit. New downloads stay within the budget in the table below and back off on HTTP 429.
- Independent slow steps run in parallel, but leave at least half the CPU cores free. No new packages without asking the main agent.
- The main agent keeps `README.md` current. Say in your report if a result, command or tab in it has changed.
- Do not push. Only market-research may commit, and only its own files by name (plans must be committed before outcomes are seen).
- Need a change in someone else's file? Say so in the report.
- Report back in under 300 words: what was done, what was checked with real output, what failed or was not checked.

## Verdict contract (between trade-verdict and dashboard)
`verdict.check(ticker, side, price=None) -> row`. `side` is `yes` or `no`; `price` is dollars paid per contract for that side, default the live offer. Raises `ValueError` with a plain message on bad input or unknown ticker.

Row: `qty` (contracts these numbers are for; 1 for a manual check)`, ticker, title, group ("NFL", "Crypto", ...), side, price, fair, fee` (per contract at that quantity)`, ev` (dollars per contract after fee)`, ev_pct` (ev / (price + fee))`, verdict, reason` (one plain sentence)`, evidence` (how this market type did in testing, one sentence)`, proven` (true or false)`, max_stake` (dollars from `risk.size`, 0 unless good)`, ts` (quote time)`, closes`. Numbers may be null when unknown.

Verdicts:
- `good` (bar lowered on 2026-12-29 by owner decision, after the results were known): at least 100 held-out bets with a positive return, also positive in validation (NFL, crypto) and one minute late (crypto); the edge after fees beats the tested threshold, the quote is fresh and the risk limits allow it. `proven` is true only for a full pass with an independent check in `reports/approved.json`. Always show "not proven" otherwise. The strict paper account still needs `proven`.
- `unproven`: the frozen test rule would bet but the type does not clear the bar, or a limit blocks the trade. Never call this good.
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
| Live sports desk | `sports_desk` | 0.3 |

- Testing more ideas makes a lucky pass more likely. Each new topic names one primary rule in advance, and passes only if the lower end of its 99% interval is above zero. Everything else is exploratory and cannot pass.
- A pass also has to survive the results-auditor before any verdict may say proven.
- Check `git status` before committing, and commit only your own files by name (`git commit -m ... -- <files>`). If git reports a lock, wait and retry; never delete the lock.

## News contract (between news-signals and dashboard)
`data/state/news.json`: `{ts, headline, sources: [{name, ok, ts}], items: [item...], feed: [article...], test: {logged, since, text}}`
- item: `name, group ("Crypto", "NFL", ...), why` (one phrase: why it is tracked)`, pinned, articles_24h, score` (-1 to 1, null if none)`, delta` (change against the previous period, null if too little news)`, signal ("more positive", "more negative", "steady", "too little news"), latest (article or null), history: [{ts, score, n}], markets: [ticker...]`
- article: `title, url, source, ts` (published)`, seen` (when we first saw it)`, items: [name...], score, label ("positive", "neutral", "negative", or an event such as "injury: out")`

Functions: `news.watch_add(name, aliases)`, `news.watch_remove(name)` (unpins it, or hides an automatic one), `news.watch_list()`. They raise `ValueError` with a plain message.
Website: `GET /api/watchlist`, `POST /api/watchlist` with JSON `{action: "add" or "remove", name, aliases}`. `/api/state` gains `news`.

News never says buy or sell, and never changes a verdict, until it passes its own test.

## NFL ranking and chart contract (between trade-verdict and dashboard)
`board.nfl() -> {ts, picks: [pick...], games: [game...]}`, built from `opportunities.json` and the latest verdicts, no network.
- pick: one per contract side worth ranking: `rank_key` fields `chance` (best estimate that this side wins, after the test result: the Kalshi midpoint while the type has not passed)`, price, fee, breakeven` (price + fee)`, ev, win` (profit if right)`, lose` (cost if wrong)`, model` (our own estimate for that side, comparison only)`, verdict, title, plain` (for example "Buffalo beats Miami")`, series, side, ticker, game_id, kick_ts`
- game: `game_id, title, kick_ts, home, away, teams: [{name, abbr, ticker, chance, price, model}]`, favorite first

`board.history(ticker, days) -> {ticker, title, points: [{ts, bid, ask, mid, volume}], ts}`. `days` is 1, 7 or 30. Validated like `verdict.check`, cached for at least 60 seconds, missing quotes are gaps and never filled in.

Website: `/api/state` gains `nfl`; `GET /api/history?ticker=&days=` follows the same protections and errors as `/api/check`.

The likeliest winner and the best value are different things. Wherever chance is shown, show the break-even chance beside it.

## Paper simulation contract (between paper-sim and dashboard)
Play money is invested in each market type separately, with its own chart and P&L. By design there are no guardrails, because it is play money. The limits in `kalshiquant/risk.py` therefore do not apply to these accounts. They still apply to verdicts and to the older strict paper account. Nothing here can place a real order.

`data/state/sim.json`: `{ts, accounts: {nfl: account, crypto: account}}`
- account: `name, rule` (plain sentence)`, start` (5000)`, started, cash, equity, pnl, pnl_pct, realized, unrealized, fees, bets, wins, losses, staked, worst_drop, busts, note, curve: [{ts, equity}], open: [bet...], closed: [bet...]` (last 200)
- bet: `id, ts, ticker, title, plain, side, qty, price, fee, cost, chance` (our formula's estimate)`, market_chance` (Kalshi midpoint then)`, why, closes, mark, value, outcome, net, settled_ts`

Open bets are valued at the price they could be sold for now. Every bet and settlement is also appended to `data/sim/<account>.jsonl`, which is the record; `sim.json` is rebuilt from it.

## Trading desks
Each desk is a program for one market family with its own play-money account. Desks are ordinary code, not chat agents, so they run all day at no cost and can be tested. Each starts at $5,000 when it goes live, never with backtest results.

| Desk | Signal from | Owner of the signal |
|---|---|---|
| `nfl` | our NFL model | paper-sim |
| `crypto` | frozen 15-minute formulas | paper-sim |
| `weather` | daily high temperature model | market-research (weather) |
| `weather_v2` | version 2's forecast alone, from its live log; expected to lose | market-research (weather) |
| `crypto_levels` | hourly and daily price levels | market-research (crypto_levels) |
| `economics` | gas prices and releases | market-research (economics) |
| `sports` | rules chosen in the other-sports test | sports-desk |

A desk module is named `<desk>_desk.py` (NFL and crypto are inside `desks.py`). It offers `signals() -> {ts, name, rule, note, every, rows: [row...]}` and only reads public data:
- row: `ticker, title, plain, chance` (that YES wins)`, bid, ask, quote_ts, forecast_ts, event` (bets sharing one outcome)`, closes, why`
- `every`: seconds between calls. Rows that cannot be forecast are left out, never guessed.

Verdict request budget: about 18 a minute, plus 2 per tick when re-quoting. Its prices come from the order book, never `/markets`.

`kalshiquant/desks.py` (paper-sim) runs all desks in one process, keeps a failure in one from stopping the others, and saves `data/state/desk_<name>.json`. `kalshiquant/sim.py` sizes, fills, settles and values every account the same way. `sim.json` `accounts` then has one entry per live desk, so readers must loop over it and not assume two.

A desk may trade play money without having passed a test. Its note must say what its test showed. Desk results never change a verdict. Only a pass plus the audit and approval can make one proven.

Weather page data, `data/state/weather.json`: `{ts, note, cities: [{city, station, day, forecast_high, low80, high80, observed_so_far, updated, bins: [{ticker, label, chance, market_chance, bid, ask}], history: [{ts, forecast_high}]}], accuracy}`.

## Scorecard contract
`desks.py` appends every signal row to `data/live/desk_<name>.jsonl` before the outcome is known, at most once per ticker and `forecast_ts`, whether or not a bet follows.
`data/state/scorecard.json`: `{ts, desks: {<name>: {forecasts, events, our_error, kalshi_error, advantage, advantage_lo, advantage_hi, bets, roi, roi_lo, roi_hi, move_after: {"5", "15", "60"}, bets_needed, text}}}`
- Errors are Brier scores on settled forecasts, resampled by event. `advantage` is the share by which our error is below Kalshi's (negative means worse). `move_after` is the average change of the midpoint in our favour, in dollars, that many minutes after a bet.
- `bets_needed`: rough number of independent bets to detect a true 5% return. `text`: one plain sentence, such as "Too early to tell: 14 of about 2,500 bets".

## Model tuning
The 20 reviewed repositories are a source of ideas for tuning our models, not proof that they work. Use `docs/repos/*.md` and the pinned, unexecuted copies as a source of ideas, and write our own code.
- Tune on accuracy, using only data the project has not reserved. NFL: games before 2026 week 10. Crypto: windows before 2026-12-16. Data after those dates has been used for a final score and may not guide any choice.
- Log every variant tried, including the ones that failed. More variants means more lucky winners.
- A tuned model is a new version. It never replaces the frozen forward test or the running play-money rules without a decision by the main agent, and it is judged on games and windows that happen after it is frozen.
- Beating our old model is useful. Only beating Kalshi's price on new data counts as an edge.
