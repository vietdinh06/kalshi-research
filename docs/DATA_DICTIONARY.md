# Data dictionary
Everything is under `data/`, which is not in git. Prices are dollars per $1 contract; times are UTC seconds.

| File | One row per | Key columns |
|---|---|---|
| `kalshi/markets.parquet` | settled NFL contract | `ticker`, `series`, `game_id`, `kick_ts`, `floor_strike`, `settlement_value_dollars` |
| `kalshi/candles/*.parquet` | NFL contract and hour | `end_ts`, `bid`, `ask`, `last`, `volume`, `oi` (YES side, at the hour's close) |
| `features.parquet` | NFL player and game | rolling averages of earlier games only; `future` marks unplayed games |
| `wf_<stat>.parquet` | NFL player and game | `mu`: forecast mean from a model fitted on earlier games |
| `dataset_1h.parquet` | NFL contract | quote one hour before kickoff, `mid`, `model`, `book` (sportsbook line), `y` (settlement) |
| `kalshi/other_markets.parquet` | settled contract, other sports | `expected_expiration_time`; the start is the game's earliest value minus 3 h |
| `kalshi/other_quotes.parquet` | contract, other sports | last quote at least one hour before the start |

`y` is 0 or 1, or a fraction when Kalshi voids a contract at a fair price. Sources: Kalshi public API; nflverse (CC-BY-4.0).
