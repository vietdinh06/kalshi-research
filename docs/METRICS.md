# Accuracy metrics, 2026-12-30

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

## Retuned NFL model (version 2), 2025 to 2026 week 9
Scored only on games that played no part in building it. Same player-games for all three columns.

| Stat | Player-games | Version 2 miss | Old model | Baseline | Lower than baseline | Lower than old |
|---|--:|--:|--:|--:|--:|--:|
| Passing yards, starting quarterbacks | 825 | 58.5 | 62.6 | 63.7 | 8.1% (5.1 to 11.2) | 6.6% (3.8 to 9.5) |
| Rushing yards | 7,453 | 7.98 | 8.10 | 8.49 | 6.0% (4.7 to 7.4) | 1.5% (0.6 to 2.2) |
| Receptions | 9,009 | 1.15 | 1.16 | 1.20 | 4.5% (3.7 to 5.3) | 1.2% (0.7 to 1.8) |
| Receiving yards | 9,009 | 14.76 | 14.91 | 15.36 | 3.9% (3.2 to 4.7) | 1.0% (0.4 to 1.6) |

Counting backup quarterbacks, passing yards look 21.9% better than the baseline. Do not quote that: version 2 is told who starts and the baseline is not.

- **Winners, 419 games:** version 2 63.7%, old ratings 61.3%, home team 52.3%, closing sportsbook line 66.8%.
- **Chances on 18,322 Kalshi contracts, one hour before kickoff:** AUC 0.776 against Kalshi's 0.791. Brier error 0.8% lower than the old model (0.2 to 1.4) and 3.2% higher than Kalshi (2.3 to 4.1). Calibration gap 1.4 points.

### What drives the version 2 player forecasts
Exact tree SHAP values from LightGBM, for models fitted before 2025 and explained on the player-games above (all quarterbacks, not only starters). Rerun with `python -m kalshiquant.explain`.
Share means the part of all movement away from the average forecast that one input causes. It shows what the model uses, not what causes the result.

| Stat | Player-games | Largest inputs |
|---|--:|---|
| Receptions | 9,009 | `receptions_s` 20%, `targets_s` 11%, `offense_pct_1` 10%, `tgt_sh_s` 5%, `tgt_rk` 4%, `receptions_l` 4% |
| Receiving yards | 9,009 | `receiving_yards_s` 14%, `targets_s` 10%, `offense_pct_1` 9%, `tgt_sh_s` 7%, `al_recyds` 5%, `receiving_yards_l` 5% |
| Rushing yards | 7,453 | `carries_l` 16%, `rushing_yards_s` 12%, `car_sh_l` 10%, `carries_s` 9%, `car_sh_s` 8%, `rushing_yards_l` 7% |
| Passing yards | 1,017 | `starter` 43%, `completions_s` 9%, `passing_yards_s` 7%, `qstarts` 4%, `offense_pct_s` 4%, `qb_same` 3% |

Endings: `_s` and `_l` are shorter and longer recent averages, `_1` is the last game, `_sh` a share of the team. `starter` leads for passing yards because the model is told who starts.

## Retuned crypto formula, December 6 to 15
AUC 0.863 for Bitcoin and 0.873 for Ethereum, on 4,750 forecasts each. The old formula scored the same to three decimals on those days, so this is an easier period, not a better model.

## Daily high temperature, 20 cities, validation 2026-07-01 to 09-30
Lower is better. Ranges are 95%, from resampling days. Version 1 had been checked on these days before, so this is not a held-out test. Version 2 was chosen on April to June. Figures are for the running model, fitted without NAM guidance, which NOAA ended in November.

| | Evening before | Morning of |
|---|--:|--:|
| Contracts, sampled days | 1,708, 31 | 1,355, 30 |
| Brier score, version 1 | 0.1359 | 0.1573 |
| Brier score, version 2 | 0.1302 | 0.1442 |
| Brier score, Kalshi's midpoint | 0.1235 | 0.1343 |
| Version 2 against version 1 | 4.2% better (1.7 to 6.6) | 8.4% better (4.9 to 11.8) |
| Version 2 against Kalshi | 5.5% worse (2.1 to 9.0) | 7.3% worse (1.6 to 13.4) |
| Typical miss, version 1 to version 2 | 1.86 to 1.69°F | 1.68 to 1.39°F |

All 16 variants: `docs/experiments/weather_v2.md`.

## Limits
- These measure forecasts, not profit. No model has beaten Kalshi's price, and no strategy has passed its profit test. The lower bar for calling a trade good does not change that.
- Version 2 uses the real starting quarterback, which is public about 90 minutes before kickoff.
- The first player model uses the closing sportsbook line as an input, which comes slightly later than a bet an hour before kickoff.
- The crypto period includes the Coinbase gap described in the experiment log.
- These periods were seen before this page was written, so the figures describe the models and are not a new test.
