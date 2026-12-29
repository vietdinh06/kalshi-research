# Agent team

The main agent plans, hands out work, checks results, commits, pushes and talks to the user. Each helper owns the files listed and edits nothing else.

| Agent | Job | Owns |
|---|---|---|
| trade-verdict | Says whether a trade is good, unproven or bad, and alerts on good ones | `kalshiquant/verdict.py`, `tests/test_verdict.py`, `data/state/verdicts.json`, `data/live/verdicts.jsonl` |
| trade-verdict (also) | NFL ranking and price history for charts | `kalshiquant/board.py`, `tests/test_board.py` |
| paper-sim | Two aggressive play-money accounts, NFL and crypto | `kalshiquant/sim.py`, `tests/test_sim.py`, `docs/experiments/sim.md`, `data/sim/`, `data/state/sim.json` |
| dashboard | The website | `web/`, `kalshiquant/server.py`, `tests/test_server.py` |
| news-signals | News watchlist, sentiment and its test | `kalshiquant/news.py`, `tests/test_news.py`, `docs/experiments/news.md`, `data/news/`, `data/watchlist.json`, `data/state/news.json` |
| market-research | Tests one new market family at a time | its own `kalshiquant/<market>.py`, `tests/test_<market>.py`, `reports/<market>.json`, `data/<market>/` and `docs/experiments/<market>.md` |
| security-reviewer | Looks for security problems, reports only | `docs/SECURITY_REVIEW.md` |
| results-auditor | Tries to prove a result or verdict wrong, reports only | nothing |

## Rules for every agent
- Follow `CLAUDE.md`. Never open, print, copy or commit `viet.txt` or any key file. No order-placing code. No real money.
- Never edit `kalshiquant/risk.py`, `reports/crypto_frozen.json`, `kalshiquant/crypto_live.py`, `kalshiquant/record.py` or a finished report. Never rerun a locked final test.
- Do not stop or restart the running recorder, crypto_live, server or caffeinate processes. The main agent does restarts.
- All of these share one Kalshi rate limit. New downloads stay within the budget in the table below and back off on HTTP 429.
- Independent slow steps run in parallel, but leave at least half the CPU cores free. No new packages without asking the main agent.
- The main agent keeps `README.md` current. Say in your report if a result, command or tab in it has changed.
- Do not push. Only market-research may commit, and only its own files by name (plans must be committed before outcomes are seen).
- Need a change in someone else's file? Say so in the report.
- Report back in under 300 words: what was done, what was checked with real output, what failed or was not checked.

## Verdict contract (between trade-verdict and dashboard)
`verdict.check(ticker, side, price=None) -> row`. `side` is `yes` or `no`; `price` is dollars paid per contract for that side, default the live offer. Raises `ValueError` with a plain message on bad input or unknown ticker.

Row: `qty` (contracts these numbers are for; 1 for a manual check)`, ticker, title, group ("NFL", "Crypto", ...), side, price, fair, fee` (per contract at that quantity)`, ev` (dollars per contract after fee)`, ev_pct` (ev / (price + fee))`, verdict, reason` (one plain sentence)`, evidence` (how this market type did in testing, one sentence)`, max_stake` (dollars from `risk.size`, 0 unless good)`, ts` (quote time)`, closes`. Numbers may be null when unknown.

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
User request, 2026-12-29: simulate investing the paper money in NFL and crypto separately, from now on, with a chart and P&L each, and no guardrails because it is paper money. The limits in `kalshiquant/risk.py` therefore do not apply to these two accounts. They still apply to verdicts and to the older strict paper account. Nothing here can place a real order.

`data/state/sim.json`: `{ts, accounts: {nfl: account, crypto: account}}`
- account: `name, rule` (plain sentence)`, start` (5000)`, started, cash, equity, pnl, pnl_pct, realized, unrealized, fees, bets, wins, losses, staked, worst_drop, busts, note, curve: [{ts, equity}], open: [bet...], closed: [bet...]` (last 200)
- bet: `id, ts, ticker, title, plain, side, qty, price, fee, cost, chance` (our formula's estimate)`, market_chance` (Kalshi midpoint then)`, why, closes, mark, value, outcome, net, settled_ts`

Open bets are valued at the price they could be sold for now. Every bet and settlement is also appended to `data/sim/<account>.jsonl`, which is the record; `sim.json` is rebuilt from it.
