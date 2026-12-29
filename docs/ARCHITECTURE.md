# Architecture

`ingest` (Kalshi public API) and nflverse files -> `features`, `props`, `teams` (forecasts) -> `dataset` (quote one hour before kickoff
joined to forecast and settlement) -> `evaluate` (validation, then one held-out run) -> `scan` (live prices) -> `risk` -> `paper` (SQLite).
`server` is a read-only local page over JSON files in `data/state`.

- **Player props:** LightGBM forecasts the mean from usage, opponent, injuries and the game line. The spread of outcomes comes from
  past out-of-sample forecasts with a similar mean, so no bell curve is assumed.
- **Teams:** weekly ridge ratings of attack and defence, with recent games weighted more.
- **Blend:** a logistic regression decides how much weight the model earns next to the Kalshi price.
- **Storage:** parquet for history, SQLite for the paper account. No Postgres, Docker or MLflow: nothing here needs them yet.

## Threat model
| Risk | Control |
|---|---|
| Stolen exchange key | No code reads keys or sends orders. Key-like files are git-ignored. |
| Malicious repository or package | No third-party repo code runs. Pinned PyPI wheels only. |
| Poisoned data file | Only CSV, parquet and JSON are parsed; no pickles or model files are loaded. |
| Dashboard exposure | Bound to 127.0.0.1, read-only, serves one page and one JSON route, text inserted without HTML. |
| Model gone wrong | Fixed limits in `risk.py`, stale-quote check, 10% drawdown halt, held-out pass rule. |

## Known limits
- The game line used to train prop models is the sportsbook closing line, which is slightly later than the one-hour decision time.
- Historical quotes have no depth, so backtest fills of $50 are assumed.
- Only the NFL is modeled. Everything else is unsupported and is not scanned.
