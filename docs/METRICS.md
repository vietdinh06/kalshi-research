# Accuracy metrics, 2026-12-29

Rerun with `.venv/bin/python -m kalshiquant.metrics`. Output: `reports/metrics.json`. Every forecast was made by a model fitted only on earlier games or windows.
Brackets are 95% ranges, resampled by NFL week or by 6-hour block.

## NFL player forecasts, 2023 to 2026 week 9
Baseline: the player's recent weighted average, including every eligible player.

| Stat | Player-games | Average miss | Baseline | Lower by |
|---|--:|--:|--:|--:|
| Passing yards | 2,435 | 63.2 | 70.9 | 10.8% (8.4 to 13.1) |
| Rushing yards | 17,768 | 8.23 | 8.65 | 4.9% (4.2 to 5.6) |
| Receptions | 21,290 | 1.18 | 1.22 | 4.0% (3.6 to 4.5) |
| Receiving yards | 21,290 | 14.99 | 15.55 | 3.6% (3.1 to 4.1) |

## NFL winners, same period, 989 games
Team ratings 62.8%. Always picking the home team 54.2%. Closing sportsbook line 68.0%.

## Bitcoin and Ethereum, up or down in 15 minutes, Dec 16 to 29
The formula was fixed before this period. Decisions at minutes 2, 5, 8, 11 and 13 of each window.

| | Bitcoin | Ethereum |
|---|--:|--:|
| Forecasts / windows | 6,309 / 1,280 | 6,202 / 1,280 |
| AUC: ours / Kalshi price | 0.853 / 0.863 | 0.856 / 0.867 |
| Calibration gap: ours / Kalshi price | 2.0 / 1.7 points | 2.3 / 1.2 points |
| Brier error against a coin flip | 37% lower (33 to 41) | 38% lower (33 to 42) |
| Brier error against "which side is it on now" | 7.7% lower (3.2 to 10.7) | 8.5% lower (3.3 to 12.2) |
| Brier error against the Kalshi price | 3.5% higher (0.0 to 9.4) | 4.3% higher (0.1 to 11.7) |
| Right side: ours / side it is on now / Kalshi | 76.9% / 77.1% / 77.7% | 76.3% / 76.8% / 77.4% |

## Limits
- These measure forecasts, not profit. No model has beaten Kalshi's price, and no strategy has passed its profit test.
- The player model uses the closing sportsbook line as an input, which comes slightly later than a bet an hour before kickoff.
- The crypto period includes the Coinbase gap described in the experiment log.
- These periods were seen before this page was written, so the figures describe the models and are not a new test.
