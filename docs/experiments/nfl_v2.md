# NFL model, version 2: plan fixed on 2026-12-29, before any comparison was run

Goal: a more accurate NFL forecast than `features.py`, `props.py` and `teams.py`. Accuracy is judged on real results, so no price is needed.
Beating the old model is useful. Only beating Kalshi's price on new games would be an edge, and this work cannot show that.

## Periods
| Block | Games | Use |
|---|---|---|
| History | 1999 on for scores, 2019 on for players | Training only, always earlier than the week forecast |
| Development, teams | 2010 to 2024 seasons (2021 to 2024 where a variant needs player statistics) | Diagnosis and every choice |
| Development, players | 2022 to 2024 seasons (2021 supplies the first out-of-sample forecasts) | Diagnosis and every choice |
| Confirmation | 2025 season and 2026 weeks 1 to 9 | Scored once, after the choice is final |
| Reserved | 2026 week 10 on | Outcomes removed by the research loader before anything else runs |

The confirmation block was used by the old project to fit and validate price rules, and its old-model error is already known. No choice here uses it.

## Forecasts scored
- **Teams:** home win; home margin over -16.5, -13.5, -9.5, -6.5, -3.5, -2.5, 2.5, 3.5, 6.5, 9.5, 13.5, 16.5; total over 33.5, 37.5, 41.5, 44.5, 47.5, 51.5, 55.5.
- **Players:** Kalshi's usual strikes. Receptions 2 to 8; receiving yards 15, 25, 40, 50, 60, 70, 80, 100; rushing yards 10, 25, 40, 50, 60, 70, 80, 100;
  passing yards 150 to 325 in steps of 25. A strike counts when it is 0.4 to 2.5 times the player's trailing average.
  Players resemble those Kalshi lists: trailing average of at least 1 reception, 8 receiving yards or 4 rushing yards; for passing, starting quarterbacks.
- **Primary measure:** Brier score, averaged over contracts. **Also shown:** log loss, calibration slope and intercept (logistic regression of the
  result on the forecast's log-odds; a slope above 1 means underconfident), and calibration by group.
- **Uncertainty:** paired resampling of whole weeks, 2,000 draws, same weeks for both models.

## Keep-or-drop loop
Change one thing, compare with the current best on development weeks, keep it only if the Brier score improves in at least 90% of the resamples;
otherwise the simpler version stays. The limits are **24 team variants and 20 player variants** (a player variant is run on all four statistics and
kept or dropped per statistic). Every variant is listed below, including failures. With this many tries, development gains will look better than they are.

## Ideas, simplest first
**Teams:** (1) stretch or shrink the ratings by a slope learned from earlier seasons; (2) memory length and shrinkage; (3) starting quarterback effect;
(4) changing home field, rest, division games, indoor stadiums; (5) ratings from expected points added instead of points; (6) spread of outcomes: recent
errors only, less smoothing; (7) average of the ratings that survive.
**Players:** (1) drop the sportsbook line; (2) own team forecast in its place; (3) starting quarterback flag and quality, and quarterback changes;
(4) latest snap, target and carry shares and their trend; (5) loss function and recency weights; (6) a second kind of model, averaged;
(7) spread of outcomes: more neighbours, position, volatility; (8) final recalibration.

## Rules
- **Sportsbook closing line:** a yardstick only, never an input. The old player models do use it, so the old score is flattered a little.
- **Starting quarterback:** `games.csv` holds the real starter for past games and the expected one for the coming week. The real one is public about
  90 minutes before kickoff, so it is fair at one hour before kickoff, but forecasts made days earlier can be wrong when it changes.
- **Actual weather** in `games.csv` is measured at the game, so it is not used.
- After the confirmation score: one comparison of old, new and Kalshi's midpoint on the existing one-hour dataset, 2025 and 2026 weeks 1 to 9.
- Then the version is frozen. It runs beside the old one and is judged on games after the freeze.
