# Kalshi research desk

Tests whether public data can beat [Kalshi](https://kalshi.com) prices after fees, and shows the results on a local website. It uses paper money only and contains no code that can place an order.

**Status on 2026-12-29: no proven edge.** Three market types made money in testing and can now be rated good, each marked "not proven": Bitcoin 15-minute, NFL receiving yards and NBA spreads.

## Results so far

Every test sets its rules first, then scores held-out data once, using real bid and ask prices and fees.

| Market | Held-out bets | Return after fees | Range | Passed |
|---|--:|--:|--:|---|
| NFL (7 market types) | 2,458 | -4.3% | -11.0% to +2.9% | No |
| NBA, NHL, college basketball, soccer (20 types) | 595 | -2.6% | -14.0% to +9.2% | No |
| Bitcoin, up or down in 15 minutes | 174 | +11.3% | -12.5% to +45.2% | No |
| Ethereum, up or down in 15 minutes | 466 | -11.8% | -26.5% to +4.9% | No |
| Bitcoin and Ethereum price levels, hourly and 5 PM | 174 | -3.0% | -22.5% to +20.5% | No |
| Daily US gas prices | 76 | -0.6% | -17.0% to +15.8% | No |
| Daily high temperatures, 20 cities | 10 | -4.8% | -46.6% to +33.1% | No |

We also scanned about 148,000 open Kalshi markets, 25 times over 80 minutes, for prices that contradict each other. None left a profit after fees.

A result passes only if its whole range is above zero. That is stricter than the bar for calling a trade good, explained below. Ranges are 95% for sports, 97.5% for the 15-minute markets and 99% for price levels, gas and temperatures. The temperature rule almost never found a bet, so its return says little. Betting our weather model alone lost 10.8% over 1,776 evening bets.

A retuned NFL model was more accurate than the old one in all seven market types on held-out games, clearly so for total points. Kalshi's price was still more accurate in all seven, so it is not an edge. Details: [NFL version 2](docs/experiments/nfl_v2.md).

A retuned Bitcoin and Ethereum formula was only 0.18% more accurate than the old one on held-out data (range -0.17% to +0.51%), so the gain is not confirmed. Kalshi's price is still more accurate.

## The website

Runs at http://127.0.0.1:8765 and is reachable only from the same computer.

| Tab | Shows | State |
|---|---|---|
| Trades | A verdict on each contract, and a box to check any Kalshi contract | Live |
| NFL | Likeliest winners, all games, and trades ranked by chance or value, with price charts | Live |
| Crypto | Live Bitcoin and Ethereum forecasts against Kalshi's price | Live |
| Weather | Predicted highs by city against Kalshi's odds | Live. The model lost to Kalshi, so where they differ, trust Kalshi |
| Trading desks | A separate play-money account and chart for each type of market | Six desks running since 2026-12-29: NFL, crypto, other sports, weather, crypto price levels, gas prices |
| News | Stories and sentiment for whatever is being tracked | Live since 2026-12-29. Background only; labels are sometimes wrong |
| Progress, Signals, Backtest, Repo audit | Build log, raw model output, test results, code reviewed | Live |

Trade verdicts and crypto forecasts use live order-book prices. NFL prices refresh about once a minute.

What the verdicts mean:

- **Good:** the market type's formula made money on at least 100 held-out bets and in every extra check recorded, and the live price still shows the tested edge after fees. Unless the whole range was above zero, it is marked "not proven": these are the best few of about 30 rules tried, so luck could explain them.
- **Unproven:** a formula likes it, but that formula lost money in testing, or a risk limit blocks the trade. Not a reason to bet.
- **Bad:** expected to lose money after fees.
- **Unknown:** the price is old or data is missing.

A likely winner is not automatically a good bet. A team with a 91.5% chance at 92¢ has to win 93% of the time to break even on a single contract, because the fee is rounded up to 1¢. On a large order it is about 92.5%.

## Setup

Needs Python 3.13. Developed on macOS; good-trade alerts work only there.

```bash
python3.13 -m venv .venv
.venv/bin/pip install --only-binary=:all: -r requirements.lock
.venv/bin/python -m kalshiquant.fetch_nfl      # public NFL data
.venv/bin/python -m pytest -q tests
.venv/bin/python -m kalshiquant.server         # website
```

Downloaded data is not in the repository, so on a fresh copy most tabs start empty. Kalshi limits how fast price history can be downloaded; the NFL history took almost two hours.

## Commands

Run each with `.venv/bin/python -m`.

| Command | Does |
|---|---|
| `kalshiquant.server` | Website |
| `kalshiquant.verdict run` / `stop` | Keeps the verdicts up to date and sends alerts for good trades |
| `kalshiquant.verdict check TICKER yes` | Checks one contract; add a price such as `0.55` if you like |
| `kalshiquant.scan` | Prices open NFL contracts once |
| `kalshiquant.desks run` / `stop` | Runs the play-money accounts, which bet without having passed a test |
| `kalshiquant.scorecard once` | Grades every forecast against Kalshi's price |
| `kalshiquant.nfl_track run` / `stop` | Logs old, new and Kalshi NFL chances before each kickoff |
| `kalshiquant.news run` / `stop` | Collects and scores news for whatever is being tracked |
| `kalshiquant.record` / `record stop` | Records order books for later tests |
| `kalshiquant.crypto_live run` / `stop` | Logs crypto forecasts before each result is known |

Background programs do not restart after a reboot.

## Safety

- No account, API key or login is used. The Kalshi client can only read public market data.
- A test fails if order-placing code is added anywhere in `kalshiquant/`.
- Live trading would need the owner's approval and a separate security review.
- Reviews have found no critical problems, which is not proof of safety. Open items are in the [security review](docs/SECURITY_REVIEW.md).

## More detail

| Read | For |
|---|---|
| [Experiment log](docs/EXPERIMENT_LOG.md) and [newer experiments](docs/experiments/) | Every plan and result, including failures and mistakes |
| [Architecture](docs/ARCHITECTURE.md) and [data dictionary](docs/DATA_DICTIONARY.md) | How the parts fit together |
| [Accuracy metrics](docs/METRICS.md) | How good the forecasts are, next to simple baselines and Kalshi |
| [Model validation](docs/MODEL_VALIDATION.md) | How the tests are judged |
| [Risk policy](docs/RISK_POLICY.md) | Limits on the strict paper account |
| [Research](docs/RESEARCH.md) and [roadmap](docs/ROADMAP.md) | Sources and what comes next |
| [Repository audit](docs/REPOSITORY_AUDIT.md) | Outside code that was reviewed, and why none of it runs here |
| [Agent team](docs/AGENTS.md) | How the work is divided |

NFL data comes from [nflverse](https://github.com/nflverse/nflverse-data) (CC BY 4.0). This is a research project, not financial advice.
