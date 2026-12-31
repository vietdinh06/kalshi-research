# Kalshi research desk

A forecasting and research platform for [Kalshi](https://kalshi.com), a US prediction market. It models NFL games and player stats, crypto, weather and other markets, checks each model against the live market price, and runs everything on a local dashboard with play money.

It is a research tool. The forecasting code uses no account or API key, and nothing in it can place an order. No strategy here has shown a proven profit; the [experiment log](docs/EXPERIMENT_LOG.md) records every test.

## Architecture

```mermaid
flowchart TB
    subgraph sources["Public data, read-only"]
        direction LR
        kalshi["Kalshi API<br/>prices, order books, results"]
        domain["Sports, crypto, weather<br/>and fuel price data"]
        feeds["News feeds"]
    end

    subgraph research["Research: once per idea"]
        direction LR
        models["Features<br/>and models"] --> test["Chronological test<br/>one held-out run"] --> reports[("Locked reports and<br/>tested rules")]
    end

    subgraph live["Live: always running"]
        direction LR
        forecasts["Live forecasts"] --> verdicts["Trade verdicts<br/>edge, fees, risk limits"]
        forecasts --> desks["Six play-money desks"]
        forecasts --> scorecard["Scorecard<br/>our forecasts vs Kalshi"]
        news["News tracker"]
    end

    subgraph ai["AI assistant: optional, read-only"]
        direction LR
        search["Document search<br/>keywords + embeddings"] --> tools["Read-only tools"]
        tools --> mcp["MCP server"]
        tools --> agent["LangGraph analyst<br/>Claude + number check"]
    end

    site["Local dashboard<br/>FastAPI, 127.0.0.1 only"]

    kalshi --> research
    domain --> research
    kalshi --> live
    domain --> live
    feeds --> news
    reports --> forecasts
    reports --> verdicts
    live --> site
    reports --> ai
    live --> ai
```

Research and live use are kept apart. Each rule is scored once on held-out data, and the live programs then apply it unchanged. The NFL models are refitted as new games arrive, as they were in the test. Results of live play-money bets never change a verdict. More detail: [architecture](docs/ARCHITECTURE.md).

**Built with:** Python 3.13, LightGBM, scikit-learn, pandas, FastAPI, SQLite and Parquet, with LangGraph, LangChain, the Model Context Protocol, ONNX Runtime and Claude in the optional assistant. News sentiment uses FinBERT. The dashboard is one HTML page with no front-end framework.

## How it is built

### NFL player stats
- **Model:** one LightGBM regressor per stat (Tweedie loss, which suits counts and yards with many zeros).
- **Inputs:** recent form as exponentially weighted averages, snap and target shares, opponent strength, who is starting at quarterback, and injured teammates. Every input uses earlier games only.
- **From forecast to probability:** the chance of beating a line comes from past out-of-sample forecasts of similar size, so no bell curve is assumed.
- **Training:** walk-forward. Models are refitted every four weeks on past games. 17 variants were compared on older seasons before one scoring run on 2025 to 2026 week 9.
- **Explanations:** exact tree SHAP values show what drives each forecast.

| Stat | Player-games | Average miss | Player's recent average | Improvement (95% range) | Largest inputs by SHAP share |
|---|--:|--:|--:|--:|---|
| Passing yards, starters | 825 | 58.5 | 63.7 | 8.1% (5.1 to 11.2) | is the starter, recent completions, recent yards |
| Rushing yards | 7,453 | 7.98 | 8.49 | 6.0% (4.7 to 7.4) | recent carries, recent yards, share of team carries |
| Receptions | 9,009 | 1.15 | 1.20 | 4.5% (3.7 to 5.3) | recent receptions, recent targets, snaps last game |
| Receiving yards | 9,009 | 14.76 | 15.36 | 3.9% (3.2 to 4.7) | recent yards, recent targets, snaps last game |

### NFL winners, spreads and totals
- **Model:** weekly ridge-regression ratings of each team's attack and defense, with recent games weighted more and a separate quarterback effect. Past misses give the spread of outcomes.
- **Metrics:** 63.7% of winners picked over 419 games, against 52.3% for always picking the home team and 66.8% for the closing sportsbook line.
- **Across all seven NFL market types:** AUC 0.776 on 18,322 contracts one hour before kickoff, against 0.791 for Kalshi's price. Average calibration gap: 1.4 points.

### Crypto
- **Model:** the closed-form chance that a random walk ends above the strike, adjusted because contracts settle on a 60-second average.
- **Volatility:** a HAR regression on 15-minute, 1-hour, 6-hour and 24-hour price movement, plus time of day. The hourly and daily price-level models add option-implied volatility and fat-tailed moves.
- **Metrics, 15-minute direction:** AUC 0.853 for Bitcoin and 0.856 for Ethereum on 12,511 forecasts, against 0.863 and 0.867 for Kalshi's price. Average calibration gap: 2.0 and 2.3 points.

### Weather
- **Version 1:** NOAA's National Blend forecast for 20 cities, corrected for each station's recent misses with ridge regression. Past misses give the chance of each temperature range.
- **Version 2:** adds the European model (ECMWF), local National Weather Service office forecasts, NOAA station guidance, and the German, Canadian and US global models. In the morning it also reads that day's station temperatures, so a high already reached becomes a floor. Ridge regression weighs each source.
- **Training:** every source counts only from the time it was published. 16 combinations were compared on April to June, and the chosen one was then checked on July to September.
- **Metrics on July to September,** days that version 1 had already been checked on. Lower is better:

| | Version 1 | Version 2 | Kalshi's price |
|---|--:|--:|--:|
| Evening before: Brier score, 1,708 contracts | 0.136 | 0.130 | 0.123 |
| Morning of: Brier score, 1,355 contracts | 0.157 | 0.144 | 0.134 |
| Evening before: typical miss | 1.86°F | 1.69°F | |
| Morning of: typical miss | 1.68°F | 1.39°F | |

- **Live test:** version 2 is logged beside version 1 and Kalshi's price, and will be judged once after 60 days of markets. It places no bets.

### Other sports and gas prices
- **Other sports:** logistic recalibration of the market price for NBA, NHL, college basketball and soccer.
- **Gas prices:** ridge regression on past prices and a gasoline fund, blended with the market price.

### News

A second reader covers every kind of open Kalshi market: elections, economics, entertainment, technology and more.
- **Sources:** GDELT's worldwide headline list, 40 official and publisher feeds, 77 confirmed newsroom and agency accounts on Bluesky, and Hacker News. The terms of each were checked first.
- **Matching:** written rules link a headline to a market, favouring few, correct links. Two hand checks each found 13% wrong or doubtful (10 of 77 and 14 of 104).
- **Forward test, fixed in advance:** when a price moves at least 3 cents around a story, follow the move for 24 hours, with all fees and spreads paid. It is scored once, and no forecast or bet uses the news before that.
- **Test on past data:** 58 days of headlines matched to minute-by-minute bids and offers. Trades that follow a news burst are compared with equal price moves that had no news. Ranges resample whole market series, events and days, and the most cautious one counts. The plan was written and the code audited twice before any result was computed.

The first reader follows sports and crypto in more detail.
Reads public feeds, matches stories to tracked teams and coins, labels injuries and suspensions by rule, and scores financial headlines with FinBERT. It is background information until its own test on future games is complete.

### AI research assistant
- **Search:** 40 hand-written questions over the project's own documents. Half chose the method and the other half scored it. The chosen method merges BM25 keyword ranking with bge-small embeddings, which run locally on ONNX Runtime. Embeddings alone did slightly better on the scoring half, but the choice was made on the other half.

| Search method, 20 scoring questions | Right passage in the top 5 | Mean reciprocal rank |
|---|--:|--:|
| TF-IDF | 60% | 0.28 |
| BM25 | 50% | 0.32 |
| BM25, headings weighted | 55% | 0.36 |
| Embeddings | 80% | 0.51 |
| **BM25 + embeddings (used)** | 80% | 0.43 |

- **MCP server:** gives any MCP client, such as Claude Code, seven read-only tools: search every open Kalshi market by plain words, read live prices with the order book and latest trades, search the documents, list current trade verdicts, check one contract, read a test report, and see play-money results.
- **LangGraph analyst:** Claude looks things up with the same tools and writes an answer. A checking step then compares every number of 10 or more, every decimal, percentage and dollar amount with what the tools returned. An unsupported number is sent back once, then flagged to the reader. The checker is tested with a stand-in model; answer quality with Claude has not been measured yet.
- The assistant explains results. It feeds no forecast, verdict or bet.

Full tables and caveats: [accuracy metrics](docs/METRICS.md) and [assistant design](docs/experiments/ai.md).

## How models are evaluated

1. **Plan first.** Rules are written down and committed before prices are compared with outcomes.
2. **Split by time.** Fit on the oldest data, choose on later data, score once on the newest. The scoring commands refuse a second run.
3. **Compare with the market.** Every forecast is measured against Kalshi's own price as well as a simple baseline.
4. **Real costs.** Simulated trades pay the quoted offer plus exact fees.
5. **Honest ranges.** Intervals resample whole games, days or time blocks, and a luck test counts every variant tried.
6. **Leak checks.** Automated tests change future data and fail if any past forecast moves.
7. **No-edge simulation.** The resting-order study is also run on simulated fair prices, where any profit it reports is a scoring error.

The data behind this: 2.8 million price candles, 56,538 priced NFL contracts, 8,710 crypto windows and 7.6 million public trades.

## Dashboard

Runs at http://127.0.0.1:8765 and is reachable only from the computer it runs on.

| Tab | Shows | State |
|---|---|---|
| Trades | A verdict on each contract, and a box to check any Kalshi contract | Live |
| NFL | Likeliest winners, all games, and trades ranked by chance or value, with price charts | Live |
| Crypto | Bitcoin and Ethereum forecasts against Kalshi's price | Live |
| Weather | Predicted highs by city against Kalshi's odds | Live. Kalshi's price has been the more accurate of the two |
| Trading desks | A play-money account and chart for each type of market: NFL, crypto, other sports, weather (two versions), crypto price levels, gas prices | Live |
| News | Stories and sentiment for whatever is being tracked | Live. Background only; labels are sometimes wrong |
| Progress, Signals, Backtest, Repo audit | Build log, raw model output, test results, code reviewed | Live |

Verdicts and the 15-minute crypto forecasts use live order-book prices.

### How a trade is rated

Each contract is priced by the model, then compared with the live order book after fees and risk limits.

- **Good:** the formula made money on at least 100 held-out bets and in every extra check recorded, and the live price still shows the tested edge. Anything short of a full pass is marked "not proven", which today is all of them.
- **Unproven:** a formula likes it, but that formula has not cleared the bar, or a risk limit blocks the trade.
- **Bad:** expected to lose money after fees.
- **Unknown:** the price is old or data is missing.

## Quick start

Needs Python 3.13. Developed on macOS, and the tests also run on Ubuntu. Desktop alerts work only on macOS.

```bash
python3.13 -m venv .venv
.venv/bin/pip install --only-binary=:all: -r requirements.lock
.venv/bin/python -m kalshiquant.fetch_nfl      # public NFL data
.venv/bin/python -m pytest -q tests
.venv/bin/python -m kalshiquant.server         # dashboard
```

Optional AI assistant, in its own environment:

```bash
python3.13 -m venv .venv-ai
.venv-ai/bin/pip install --only-binary=:all: -r requirements-ai.lock
.venv-ai/bin/python -m kalshiquant.ai.embed                  # local search model, 133 MB
.venv-ai/bin/python -m kalshiquant.ai.search "how is weather tested"
.venv-ai/bin/python -m kalshiquant.ai.mcp_server             # tools for an MCP client
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
.venv-ai/bin/python -m kalshiquant.ai.analyst "Is the weather model any good?"   # billed by Anthropic per question
```

`.mcp.json` registers the server for Claude Code, which asks before using it. Only the analyst sends anything out: the question and the looked-up project data go to Anthropic.

Downloaded data is not in the repository, so most tabs start empty. Kalshi limits how fast price history can be downloaded, and the full NFL history takes about two hours.

## Commands

Run each with `.venv/bin/python -m`.

| Command | Does |
|---|---|
| `kalshiquant.server` | Dashboard |
| `kalshiquant.verdict run` / `stop` | Keeps the verdicts up to date and sends alerts for good trades |
| `kalshiquant.verdict check TICKER yes` | Checks one contract; add a price such as `0.55` if you like |
| `kalshiquant.scan` | Prices open NFL contracts once |
| `kalshiquant.desks run` / `stop` | Runs the play-money accounts, which bet without having passed a test |
| `kalshiquant.scorecard once` | Grades every forecast against Kalshi's price |
| `kalshiquant.nfl_track run` / `stop` | Logs old, new and Kalshi NFL chances before each kickoff |
| `kalshiquant.weather_v2 run` / `stop` | Logs old, new and Kalshi temperature chances twice a day |
| `kalshiquant.news run` / `stop` | Collects and scores news |
| `kalshiquant.news_wide run` / `stop` | Collects news and posts for every kind of market, with prices around each story |
| `kalshiquant.news_history check` / `choose` | Checks the past-data news test for missing downloads / scores its first period |
| `kalshiquant.record` / `record stop` | Records order books for later tests |
| `kalshiquant.crypto_live run` / `stop` | Logs crypto forecasts before each result is known |
| `kalshiquant.metrics` | Recalculates the accuracy figures |
| `kalshiquant.maker fetch` / `check` / `final` | Studies resting orders on public trades, with cells re-chosen weekly from settled markets only |
| `kalshiquant.explain` | Recalculates which inputs drive the NFL forecasts |

Background programs do not restart after a reboot.

## Repository layout

| Path | Holds |
|---|---|
| `kalshiquant/` | Data collection, models, tests of each market, live programs and the web server |
| `kalshiquant/ai/` | Document search, read-only tools, MCP server and LangGraph analyst |
| `web/` | The dashboard page |
| `reports/` | Final results and frozen model settings |
| `tests/` | Automated tests, including checks for look-ahead and order-placing code |
| `docs/` | Plans, results, design and reviews |
| `data/` | Downloads, recordings and live state; created locally, never committed |

## Safety

- The Kalshi client can only read public market data. No Kalshi login or key is used.
- A test fails if order-placing code is added anywhere in `kalshiquant/`.
- Live trading is out of scope. It would need explicit approval and a separate security review.
- Reviews have found no critical problems, which is not proof of safety. Open items are in the [security review](docs/SECURITY_REVIEW.md).

## Documentation

| Read | For |
|---|---|
| [Experiment log](docs/EXPERIMENT_LOG.md) and [newer experiments](docs/experiments/) | Every plan and result |
| [Architecture](docs/ARCHITECTURE.md) and [data dictionary](docs/DATA_DICTIONARY.md) | How the parts fit together |
| [Accuracy metrics](docs/METRICS.md) | How good the forecasts are |
| [Model validation](docs/MODEL_VALIDATION.md) | How the tests are judged |
| [AI assistant](docs/experiments/ai.md) | Design, search scores and limits |
| [Risk policy](docs/RISK_POLICY.md) | Limits on the strict paper account |
| [Research](docs/RESEARCH.md) and [roadmap](docs/ROADMAP.md) | Sources and what comes next |
| [Repository audit](docs/REPOSITORY_AUDIT.md) | Outside code that was reviewed, and why none of it runs here |
| [Agent team](docs/AGENTS.md) | How development work is divided among AI coding agents |

NFL data comes from [nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0). This is a research project, not affiliated with Kalshi and not financial advice.
