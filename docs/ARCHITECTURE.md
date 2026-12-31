# Architecture

Separate Python programs that share files. Research programs write locked reports, live programs read them and write JSON to `data/state`, and the web server only shows those files and looks up single contracts. The overview diagram is in the [README](../README.md#architecture).

## Research
Each market family follows the same path: download, build features from earlier data only, choose on a validation period, score held-out data once.

| Market | Modules | Method |
|---|---|---|
| NFL player stats | `features`, `props` | LightGBM forecasts the mean. The spread comes from past out-of-sample forecasts with a similar mean, so no bell curve is assumed |
| NFL teams | `teams` | Weekly ridge ratings of attack and defense, with recent games weighted more |
| NFL version 2 | `nfl_v2` | Retuned ratings and player models; logged beside version 1, used for no bets |
| Other sports | `sports` | Corrects Kalshi's price for bias seen in earlier games |
| Crypto, 15 minutes | `crypto`, `crypto_v2` | Volatility formula, optionally blended with Kalshi's price and recent momentum |
| Crypto price levels | `crypto_levels` | Volatility formula for hourly and 5 PM strikes |
| Weather | `weather`, `weather_v2` | Public temperature forecasts and their past misses, blended with Kalshi's price |
| Gas prices | `economics` | Fuel prices, blended with Kalshi's price |
| Resting orders | `maker` | Learns weekly, from settled markets, where resting orders have paid, with shrinkage toward the overall average; no forecast |
| Contradictory prices | `consistency` | Compares related contracts; no forecast |

For the NFL, `ingest` downloads contracts and prices, `dataset` joins the quote one hour before kickoff to the forecast and the result, and `evaluate` does the scoring.

## Live programs

```mermaid
flowchart LR
    scan["scan<br/>NFL forecasts"] --> verdict
    crypto["crypto_live<br/>15-minute forecasts"] --> verdict
    desks["desks<br/>six play-money accounts"] -->|"NBA signals"| verdict
    reports[("reports/")] --> verdict
    risk["risk<br/>fixed limits"] --> verdict["verdict<br/>good, unproven, bad"]
    crypto --> desks
    scan --> desks
    desks --> scorecard["scorecard<br/>forecasts vs Kalshi"]
    crypto --> scorecard
    verdict --> state[("data/state")]
    desks --> state
    scorecard --> state
    news["news"] --> state
    wide["news_wide"] --> state
    state --> server["server<br/>dashboard"]
```

- `verdict` starts a new NFL scan about every 30 minutes and reads prices from Kalshi's order book, because the regular price feed runs 8 to 20 seconds behind.
- `record` saves order books, and `nfl_track` logs NFL forecasts before kickoff. Both collect evidence for later tests and feed no verdict.
- The strict paper account (`paper`) trades only types that fully passed and were checked independently. None has.

## AI assistant
Optional, in its own environment (`.venv-ai`). `kalshiquant/ai/` reads documents, reports and `data/state`, and asks the dashboard for live checks. It writes only its own search cache and nothing depends on it. Design and limits: [AI assistant](experiments/ai.md).

## Storage
Parquet for history, SQLite for the strict paper account, append-only JSON lines for live forecasts and play-money bets, JSON for current state. No database server or containers: nothing here needs them yet.

## Threat model
| Risk | Control |
|---|---|
| Stolen exchange key | No code reads keys or sends orders. Key-like files are ignored by git |
| Malicious repository or package | No code from the reviewed trading repositories runs. Python packages come from pinned PyPI wheels |
| Poisoned data file | No pickles are loaded. The two outside models, FinBERT (safetensors) and bge-small (ONNX), are checked against recorded checksums |
| Dashboard exposure | Bound to 127.0.0.1, checks the host name, and inserts outside text without HTML |
| AI assistant misled by outside text | Its tools are read-only, contract titles are marked as data, and numbers without a source are flagged |
| Model gone wrong | Fixed limits in `risk.py`, a stale-price check, and a 10% drawdown halt on the strict account |

## Known limits
- Version 1 of the player models uses the closing sportsbook line, which is slightly later than the one-hour decision time.
- Historical prices have no depth, so backtest fills of $50 are assumed.
- Several desks still read the slower price feed for signals, although play-money fills use the order book.
