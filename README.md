# Kalshi research desk

Can public data beat the prices on [Kalshi](https://kalshi.com), a US prediction market, after fees? This project builds forecasting models for sports, crypto, weather and gas prices, tests them on data they have never seen, and tracks them live with play money on a local dashboard.

It is a research tool. It uses no account or API key, and it contains no code that can place an order.

**Status, 2026-12-29:** no strategy has shown a proven edge. Three showed a profit in testing that could still be luck, and they are being followed on new data.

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

    site["Local dashboard<br/>FastAPI, 127.0.0.1 only"]

    kalshi --> research
    domain --> research
    kalshi --> live
    domain --> live
    feeds --> news
    reports --> forecasts
    reports --> verdicts
    live --> site
```

Research and live use are kept apart. Each rule is scored once on held-out data, and the live programs then apply it unchanged. The NFL models are refitted as new games arrive, as they were in the test. Results of live play-money bets never change a verdict. More detail: [architecture](docs/ARCHITECTURE.md).

**Built with:** Python 3.13, LightGBM, scikit-learn, pandas, FastAPI, SQLite and Parquet. The dashboard is one HTML page with no front-end framework.

## Results

Each test fixes its rules first, then scores held-out data once, using real bid and ask prices and exact fees.

| Market | Held-out bets | Return after fees | Range | Passed |
|---|--:|--:|--:|---|
| NFL (7 market types) | 2,458 | -4.3% | -11.0% to +2.9% | No |
| NBA, NHL, college basketball, soccer (20 types) | 595 | -2.6% | -14.0% to +9.2% | No |
| Bitcoin, up or down in 15 minutes | 174 | +11.3% | -12.5% to +45.2% | No |
| Ethereum, up or down in 15 minutes | 466 | -11.8% | -26.5% to +4.9% | No |
| Bitcoin and Ethereum price levels, hourly and 5 PM | 174 | -3.0% | -22.5% to +20.5% | No |
| Daily US gas prices | 76 | -0.6% | -17.0% to +15.8% | No |
| Daily high temperatures, 20 cities | 10 | -4.8% | -46.6% to +33.1% | No |

A result passes only if its whole range is above zero. Ranges are 95% for sports, 97.5% for the 15-minute markets and 99% for price levels, gas and temperatures. The temperature rule almost never found a bet, so its return says little.

A separate scan of about 148,000 open markets, repeated 25 times over 80 minutes, looked for prices that contradict each other. None left a profit after fees.

### Forecast accuracy

The models beat simple baselines but not the market:

| Forecast | Model | Baseline | Market |
|---|--:|--:|--:|
| Starting quarterbacks' passing yards, average miss | 58.5 | 63.7 (recent player average) | not compared |
| NFL winners picked correctly, 419 games | 63.7% | 52.3% (always the home team) | 66.8% (closing sportsbook line) |
| NFL contracts one hour before kickoff, AUC | 0.776 | not compared | 0.791 (Kalshi price) |
| Bitcoin 15-minute direction, AUC | 0.853 | not compared | 0.863 (Kalshi price) |

The NFL rows are the retuned version 2, on games that played no part in building it. A retuned crypto formula showed no confirmed gain. Full tables, ranges and caveats: [accuracy metrics](docs/METRICS.md).

## How a result is judged

1. The plan is written down and committed before prices are compared with outcomes.
2. Models are fitted on the oldest data, chosen on later data, and scored once on the newest. The scoring commands refuse a second run.
3. Every forecast is compared with Kalshi's own price, not only with a simple average.
4. Simulated trades pay the quoted offer plus fees, and ranges come from resampling whole games or time blocks.
5. Failures and mistakes stay in the [experiment log](docs/EXPERIMENT_LOG.md).

## Dashboard

Runs at http://127.0.0.1:8765 and is reachable only from the computer it runs on.

| Tab | Shows | State |
|---|---|---|
| Trades | A verdict on each contract, and a box to check any Kalshi contract | Live |
| NFL | Likeliest winners, all games, and trades ranked by chance or value, with price charts | Live |
| Crypto | Bitcoin and Ethereum forecasts against Kalshi's price | Live |
| Weather | Predicted highs by city against Kalshi's odds | Live. The model lost to Kalshi, so where they differ, trust Kalshi |
| Trading desks | A play-money account and chart for each type of market: NFL, crypto, other sports, weather, crypto price levels, gas prices | Live |
| News | Stories and sentiment for whatever is being tracked | Live. Background only; labels are sometimes wrong |
| Progress, Signals, Backtest, Repo audit | Build log, raw model output, test results, code reviewed | Live |

Verdicts and the 15-minute crypto forecasts use live order-book prices.

### What the verdicts mean

- **Good:** the formula made money on at least 100 held-out bets and in every extra check recorded, and the live price still shows the tested edge after fees. Unless it fully passed its test, it is marked "not proven".
- **Unproven:** a formula likes it, but that formula lost money in testing, or a risk limit blocks the trade.
- **Bad:** expected to lose money after fees.
- **Unknown:** the price is old or data is missing.

Bitcoin 15-minute, NFL receiving yards and NBA spreads can currently be rated good, all marked "not proven". That bar was set after the results were known, and these are the best few of about 30 rules tried, so luck could explain them.

A likely winner is not automatically a good bet. A team with a 91.5% chance at 92¢ must win 93% of the time to break even on one contract, because the fee is rounded up to 1¢.

## Quick start

Needs Python 3.13. Developed on macOS, and the tests also run on Ubuntu. Desktop alerts work only on macOS.

```bash
python3.13 -m venv .venv
.venv/bin/pip install --only-binary=:all: -r requirements.lock
.venv/bin/python -m kalshiquant.fetch_nfl      # public NFL data
.venv/bin/python -m pytest -q tests
.venv/bin/python -m kalshiquant.server         # dashboard
```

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
| `kalshiquant.news run` / `stop` | Collects and scores news |
| `kalshiquant.record` / `record stop` | Records order books for later tests |
| `kalshiquant.crypto_live run` / `stop` | Logs crypto forecasts before each result is known |
| `kalshiquant.metrics` | Recalculates the accuracy figures |

Background programs do not restart after a reboot.

## Repository layout

| Path | Holds |
|---|---|
| `kalshiquant/` | Data collection, models, tests of each market, live programs and the web server |
| `web/` | The dashboard page |
| `reports/` | Final results and frozen model settings |
| `tests/` | Automated tests, including checks for look-ahead and order-placing code |
| `docs/` | Plans, results, design and reviews |
| `data/` | Downloads, recordings and live state; created locally, never committed |

## Safety

- The Kalshi client can only read public market data. No login or key is used.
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
| [Risk policy](docs/RISK_POLICY.md) | Limits on the strict paper account |
| [Research](docs/RESEARCH.md) and [roadmap](docs/ROADMAP.md) | Sources and what comes next |
| [Repository audit](docs/REPOSITORY_AUDIT.md) | Outside code that was reviewed, and why none of it runs here |
| [Agent team](docs/AGENTS.md) | How development work is divided among AI coding agents |

NFL data comes from [nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0). This is a research project, not affiliated with Kalshi and not financial advice.
