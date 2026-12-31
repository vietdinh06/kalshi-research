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

---
# Development results (written before the confirmation block was scored)

## What was wrong with the old model
**Teams, 2010 to 2024 (4,078 games): clearly underconfident.**
- When its favorite was given 80% or more (83% on average), that team won 91%. Margins needed stretching by 1.19. Log-odds slope 1.27, where 1.0 is right.
- It ignores the quarterback. Teams changing quarterback did about 3 points worse than it expected.
- Totals had the opposite fault: too spread out (slope 0.80).
- It is not better or worse at one time of season: the margin slope was 1.18 to 1.21 in all four parts.

**Players, 2022 to 2024: not underconfident and only slightly low (0.3% to 1.4% on average), except passing yards.**
- Calibration slopes for receptions, receiving and rushing yards were 1.01 to 1.02. The fault there was missing information, not bias.
- Passing yards averaged 218 forecast against 229 real. For starters given under about 190 yards it said 152 and they threw 199, because it did not know who starts.
- Usage changes were noticed too slowly.

## Every variant tried
Gain is the cut in Brier score against the best version at that point. P is the share of resamples with a gain. "Kept" follows the 90% rule.

### Teams: 23 of 24 allowed
| # | Change | Winner | Spread | Total | Kept |
|---|---|---|---|---|---|
| 1 | Stretch by a slope learned earlier | +0.32% | +0.22% | +0.07% | yes |
| 2-8 | Memory of 60, 110, 200, 350 days with weak or strong shrinkage (7 versions) | -1.8% to +0.3% | -1.4% to +0.1% | -0.5% to +0.1% | none clear |
| 9 | Quarterback term, 200 days, penalty 15 | +0.91% | +0.62% | +0.45% | replaced by 10 |
| 10 | Quarterback term, 200 days, penalty 5 | +1.14% | +0.75% | +0.58% | yes |
| 11, 12 | Same with 110 or 350 days | +0.3%, +0.7% | +0.2%, +0.3% | +0.3%, +0.6% | no |
| 13 | How new each starter is | +0.35% | +0.19% | +0.27% | yes |
| 14 | 13 plus rest and short weeks | +0.37% | +0.20% | +0.20% | no, adds nothing to 13 |
| 15 | 13 plus home field, division, indoor, time of season | +0.32% | +0.12% | +0.59% | totals only |
| 16 | Points half replaced by box-score points | +0.51% | +0.17% | +0.21% | no |
| 17 | Average of 16 and the best | +0.38% (P .98) | +0.20% (P .92) | +0.18% (P .92) | yes |
| 18, 19 | Box score only, alone and averaged | -0.20%, +0.48% | -0.71%, +0.16% | -0.19%, +0.21% | no |
| 20 | Average of three memory lengths | 0.00% | +0.03% | +0.07% (P .99) | no: passed the rule for totals, left out as too small for its complexity |
| 21 | Past misses from the last 8 years only | +0.03% | +0.02% | +0.05% (P .92) | no, same reason |
| 22 | Less smoothing | +0.01% | +0.01% (P .99) | 0.00% | no, same reason |
| 23 | Past misses from similar forecasts | +0.02% | +0.13% (P .99) | +0.08% (P .89) | margins only |

Variants 16 to 19 were scored on 2021 to 2024 only.

### Players: 17 of 20 allowed
| # | Change | Receptions | Receiving yards | Rushing yards | Passing yards |
|---|---|---|---|---|---|
| 1 | Drop the sportsbook line | -0.15% | -0.17% | -0.01% | -1.39% |
| 2 | Our own team forecast instead | +0.11% | +0.17% | +0.13% | +0.55% |
| 3 | Starting quarterback | +0.07% | +0.15% | +0.21% | **+3.39%** |
| 4 | Shares, with team mates **who played** | +1.42% | +1.35% | +2.89% | +0.94% |
| 5 | Latest shares and trend | **+0.54%** | **+0.59%** | **+1.04%** | -0.31%, dropped |
| 6 | Team mates **expected** to play | **+0.35%** | **+0.26%** | **+0.31%** | +0.19%, dropped |
| 7 | Recent games count more | +0.03% | **+0.16%** | 0.00% | -0.27% |
| 8 | Heavier-tailed loss | -0.09% | -0.10% | -0.88% | -0.21% |
| 9 | Squared-error loss | -0.36% | -0.49% | -0.24% | -0.44% |
| 10 | Slower, smaller trees | -0.12% | -0.09% | -0.53% | **+0.84%** |
| 11 | A second kind of model (extra trees) | -0.66% | -0.50% | -1.01% | +0.52% |
| 12 | Average of both kinds | -0.07% | -0.01% | -0.10% | +0.60% |
| 13 | 1,500 similar past forecasts instead of 500 | **+0.16%** | +0.09% | +0.19% | -0.87% |
| 14 | Similar forecasts at the same position | +0.04% | +0.04% | +0.15% | |
| 15 | Average of 1,000 pooled and 500 same-position | +0.14% | **+0.12%** | **+0.22%** | |
| 16 | Past misses of starters only | | | | **+0.11%** (P .91) |
| 17 | Final recalibration | +0.02% | -0.02% | -0.02% | -0.06% |

Bold: in the final version. 1 is a rule, not a choice. 2 and 3 were carried forward together for all four, although for receptions neither reached 90%.
Variant 17 was compared with the version before 13 to 16. For receptions it reached P .91 there but was left out, because calibration was already right.

**A look-ahead fault was found and removed.** Variant 4 looked best, but counted only team mates who really took a snap. A backup quarterback with a snap
gives away an injury or a blowout. Variant 6 uses who was expected to play. About a third to half of the gain disappeared, so variant 4 was thrown out.

## Final version, chosen before the confirmation score
Teams: 1 + 10 + 13 + 15 (totals) + 17 + 23 (margins). Players: 2 + 3 for all; 5 + 6 for all but passing yards; 7 and 15 for receiving yards;
15 for rushing yards; 13 for receptions; 10 and 16 for passing yards. Code: `kalshiquant/nfl_v2.py`.

Development gain over the old model: winner +2.3% (0.6% to 3.9%), spread +1.4% (0.2% to 2.5%), total +1.6% (0.0% to 3.2%) on 2021 to 2024;
receptions +1.1%, receiving yards +1.3%, rushing yards +1.9%, passing yards +3.5% on 2022 to 2024, all ranges above zero.
These are the winners of many tries, so expect less on the confirmation block.

---
# Confirmation block, scored once on 2026-12-29
2025 season and 2026 weeks 1 to 9, 31 weeks. Brier score, lower is better; 95% ranges from resampling weeks. `confirm` now refuses to run again.

| Forecast | Contracts | Old | New | Gain | Calibration slope, old to new |
|---|---|---|---|---|---|
| Game winner | 419 | 0.2245 | 0.2214 | +1.4% (-0.8% to +3.5%) | 1.27 to 1.05 |
| Spread | 5,052 | 0.1711 | 0.1690 | +1.3% (-0.4% to +2.9%) | 1.03 to 1.02 |
| Total points | 2,947 | 0.2103 | 0.2054 | +2.4% (+0.3% to +4.4%) | 0.91 to 0.97 |
| Receptions | 25,262 | 0.1691 | 0.1672 | +1.1% (+0.6% to +1.6%) | 1.03 to 1.03 |
| Receiving yards | 26,086 | 0.1779 | 0.1769 | +0.6% (-0.1% to +1.1%) | 0.99 to 0.98 |
| Rushing yards | 12,008 | 0.1774 | 0.1743 | +1.8% (+0.8% to +2.6%) | 1.00 to 1.03 |
| Passing yards | 6,288 | 0.1777 | 0.1728 | +2.7% (+0.9% to +4.6%) | 0.96 to 1.02 |

Better in all seven. The range is above zero in four: total points, receptions, rushing yards and passing yards. Winner, spread and receiving yards point the same
way but are not certain. The old player models used the closing sportsbook line and the new ones do not, so those gains are if anything understated.

## Against Kalshi's price, one hour before kickoff, same block
| Market | Contracts | Games | Old | New | Kalshi | New against old | New against Kalshi |
|---|---|---|---|---|---|---|---|
| Game winner | 416 | 416 | 0.2249 | 0.2219 | 0.2132 | +1.4% (-0.7% to +3.5%) | -4.1% (-7.1% to -1.1%) |
| Spread | 2,035 | 415 | 0.1918 | 0.1891 | 0.1790 | +1.4% (-0.5% to +3.3%) | -5.6% (-8.3% to -3.2%) |
| Total points | 1,621 | 410 | 0.2060 | 0.2007 | 0.1985 | +2.6% (+0.6% to +4.4%) | -1.1% (-3.4% to +1.1%) |
| Receptions | 4,727 | 281 | 0.1635 | 0.1631 | 0.1593 | +0.3% (-0.7% to +1.1%) | -2.3% (-3.8% to -0.8%) |
| Receiving yards | 5,655 | 330 | 0.1860 | 0.1854 | 0.1800 | +0.3% (-0.7% to +1.2%) | -3.0% (-4.9% to -1.4%) |
| Rushing yards | 2,756 | 316 | 0.1787 | 0.1774 | 0.1705 | +0.7% (-0.4% to +1.8%) | -4.1% (-6.4% to -1.8%) |
| Passing yards | 1,112 | 323 | 0.1799 | 0.1764 | 0.1700 | +1.9% (-0.9% to +4.8%) | -3.8% (-7.4% to -0.7%) |

**The new version is still less accurate than Kalshi in all seven.** Only for total points does the range include a tie. On the contracts Kalshi really lists, only
total points is clearly better than the old model. There is no sign of an edge, and no betting rule was tested.

# Frozen version
- `nfl_v2.chances(rows)` adds `v2` and `v2_why` to rows with `series, game_id, yes_sub_title, floor_strike`. About 15 seconds for 1,800 contracts.
- Everything learned uses games before 2026 week 10. Settings and a fingerprint are in `reports/nfl_v2.json`; past forecasts are in `data/nfl_v2/past.parquet`.
  Trees are refitted from the same rows with the same seed, so no model file is loaded.
- First live look, 2026-12-29: Buffalo at Miami 87% (old 79%, Kalshi 91.5%). Baltimore at Cincinnati moved the wrong way: Baltimore 38% (old 31%, Kalshi 18.5%).
- **Weak spot:** the expected starter comes from `games.csv` and can be wrong. That day it named McCarthy for New York while Kalshi listed Winston.
  Yards of a quarterback not expected to start are left blank, but the team forecast would still use the wrong man.
- Inactive players not on the injury report, resting starters in week 18, and coaching changes are not handled.

# To judge on future games
Count only games after 2026-12-29, with both versions and the Kalshi price saved at the same moment before kickoff.
1. New against old on the same contracts, by week. The gains are 1% to 3%, so expect to need about a full season.
2. New against Kalshi. The lower end of the range must be above zero before anyone calls it an edge. The seven types are seven chances to be lucky.
3. Total points first, as the closest to Kalshi. That choice was made after seeing the table above, so only new games can support it.

---
# Judging plan for the forward log, fixed on 2026-12-29 before any logged game was played
Log: `data/live/nfl_track.jsonl`, written by `kalshiquant.nfl_track`. First game: 2026-12-31. This replaces the section "To judge on future games".

**Primary comparison, the only one that can support a claim:** new version against Kalshi's midpoint on **total points**, last-hour snapshot. It was picked
because it came closest to Kalshi in the 2025 and 2026 weeks 1 to 9 table above, so it was chosen after seeing earlier data. That is why only new games count.

**Measure:** share by which the new version's Brier score is below that of the midpoint, over all contracts. 95% range from 10,000 resamples of whole games, seed 11.
- **Better than Kalshi:** the lower end is above zero. **Worse:** the upper end is below zero. **Otherwise:** not shown either way.
- This is about accuracy only. No betting rule is tested, and no result here can turn a verdict to good.

**Size and timing: one look, once 440 different games with a usable total-points row have been settled.** Judged on every logged game up to the end of that week.
- On earlier data, one game's result varies enough that 440 games give an 80% chance of finding a true 3% advantage. A 2% advantage needs about 1,000 games.
- A season has about 285 games, so this will take until about the middle of the 2028 season. An earlier note here and in the report said about one season; that was too optimistic.
- Until then only counts may be shown: rows, games and gaps. No error or advantage from this log before the look, and no early stop. The look is not repeated.

**Secondary, reported at the same look, exploratory only:** new against Kalshi in the other six types; new against old in all seven; the 24-hour snapshot;
rows where the starter came from "last starter"; week 18 on its own. That is many comparisons, so some will look good by luck.

**Rows used**
- Old, new, bid and ask all present, spread of at most 10 cents, `inputs_age` of at most one day, and settled at 0 or 1. For winners, the home side only.
- One `model` value: the version running at the first logged game. If the code or frozen data changes, the new value starts a new count.
- Everything left out is counted and reported by reason. A wrong expected starter is **not** a reason: that error belongs to the model.

**Known limits:** the log holds only contracts the scanner priced (both sides quoted, at most 10 cents apart). The old chance can be up to 45 minutes older than the quote;
the new one is computed just before it. Weeks missed while the computer is off are gaps, not filled in later.

---
# Correction, 2026-12-31: training rows frozen, live count restarted
The judging plan above is unchanged: same settings, comparison, thresholds and 440 games. No outcome or live result was looked at.

- **Fault:** the trees were refitted at every run from the current nflverse files. This plan assumed old data stays the same, but the provider restated it. At the
  2026-12-31 05:08 CST refresh, `targets` differed from 29 December in at least 13 player-games and `receiving_air_yards` in at least 30, all in 2026 weeks 1 to 9.
  Nothing from after the cut leaked in: with all later statistics removed, every week 9 forecast was identical.
- **Size:** average change in the week 9 expected stat line was 2.0% for receptions, 3.4% for receiving yards, 5.3% for rushing yards and 0.4% for passing yards.
  Chances moved by 0.3 to 0.7 points on average, 6.6 at most. That is no more than a new random seed causes, but the version code did not change, so it did not name one model.
  Total points, winner and spread use no trees: total chances moved by at most 0.002 points.
- **Fix:** the exact training rows are saved in `data/nfl_v2/train.parquet`, with a second copy in `data/nfl_v2_backup/`. Both are outside git; their fingerprint is in
  `reports/nfl_v2.json`. Missing or changed rows stop the program, and nothing rebuilds them. The rows hold only games before 2026 week 10, week 9 check inputs included.
  They are the restated data of 31 December, so the week 9 check values are new. The first ones are kept in the report under `frozen_superseded_2026_12_31`.
- **Restart:** the version code changed from `8ca2278336b1` to `709a28ccb830`, and counting starts with the new one. The 329 rows already logged stay in the file under the old
  code and are not counted. They were all 24-hour snapshots of one game. **No last-hour row existed, so no primary game was lost.**
- **Still moves by design:** each player's recent form and each team's rating use the current files, including restated numbers, as they would for anyone forecasting that day.
