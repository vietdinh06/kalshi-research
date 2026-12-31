# Experiment log

## Plan fixed on 2026-12-29, before any price was compared with any outcome

- **Decision time:** one hour before kickoff. Quote = last hourly candle that ended by then, at most 24 h old.
- **Usable quote:** 0 < bid < ask < 1 and spread of at most 10 cents. Markets opened after kickoff are excluded.
- **Fit:** 2025 season. **Validation:** 2026 weeks 1-9. **Final test:** 2026 week 10 onward, scored once.
- **Forecasts compared:** market midpoint; recalibrated midpoint (logistic in log-odds); model alone; midpoint + model.
- **Trades:** taker only. Buy YES at the ask or NO at 1 - bid when expected value after the exact Kalshi fee exceeds
  a threshold of 2, 4 or 6 cents. At most one contract per player and stat, or per game and market type.
  Flat $50 stake. No fills at the midpoint.
- **Choice:** the variant with the best validation return, needing at least 100 validation trades.
- **Uncertainty:** 95% intervals from resampling whole games, because contracts within a game move together.
- **Pass rule:** a market type may produce paper trades only if, on the final test, the lower end of the interval
  for its return is above zero. Otherwise the system says "No trade".
- **Known limitation:** candles show the top quote, not its size, so $50 fills are assumed.

## Results

### Validation, 2026 weeks 1-9 (7 market types x 3 forecasts x 3 thresholds = 63 variants tried)
- No forecast beat the Kalshi midpoint on Brier score with a 95% interval above zero. The models alone were worse by 2.6% to 8.4%.
- No variant had a return interval above zero. The best were receptions, model alone, over 6 cents: +7.6% [-5.4%, +20.2%],
  and receiving yards, model alone, over 4 cents: +4.5% [-7.6%, +16.9%].
- Without its best week, the receiving yards profit turns into a loss and the receptions profit falls from $2,565 to $784.

### Audit, written before the final weeks were scored
- Settlements agree with NFL statistics on all 17,835 matched prop contracts outside the final weeks. No game is in two periods.
  Quotes are at least one hour old at kickoff. Trades pay the ask plus exact fees. Intervals resample games.
- Flaw, favours the model: the features use the sportsbook spread and total from the schedule file, which are closing lines
  and may be set after the one-hour decision time.
- Flaw, probably favours the model: contracts on players without an offensive snap have no forecast, so they are left out. A live trader
  could not know that. About 2.4% of prop contracts have no forecast; about 1% settled at a fraction. The rest are mostly name mismatches.
- With seven market types tested, one false pass is possible by luck (up to about 16% if there is no edge anywhere).
- Status: validation gives no evidence of an edge. The final test is run anyway, once, as planned.

### Final test, 2026 week 10 onward, scored once on 2026-12-29
| Market | Rule chosen in validation | Trades | Net | Return (95% range) | Passed |
|---|---|---|---|---|---|
| Game winner | model alone, over 2c | 69 | -$382 | -10.6% (-43.8% to +24.9%) | no |
| Spread | model alone, over 2c | 101 | -$543 | -10.3% (-40.5% to +28.9%) | no |
| Total points | model alone, over 2c | 89 | +$40 | +0.9% (-29.6% to +34.1%) | no |
| Receptions | model alone, over 6c | 640 | -$3,713 | -11.1% (-21.6% to -0.1%) | no |
| Receiving yards | model alone, over 4c | 903 | +$2,134 | +4.5% (-6.8% to +16.2%) | no |
| Rushing yards | model alone, over 2c | 549 | -$2,228 | -7.8% (-23.1% to +7.7%) | no |
| Passing yards | model alone, over 6c | 107 | -$850 | -15.2% (-44.3% to +17.7%) | no |
| All | | 2,458 | -$5,543 | -4.3% (-11.0% to +2.9%) | no |

- The model alone had a worse Brier score than the Kalshi midpoint in all seven types. Price + model never beat the midpoint with
  an interval above zero (best: spread, +0.8%, -1.4% to +3.0%).
- Receiving yards returned +4.5% in both validation and the final test. Neither interval excludes zero, and it is the best of seven,
  so it is a lead to test on new weeks, not an edge.
- Decision: no trades in any market type. The final weeks are used up; `evaluate --final` now refuses to run again.

### First live scan, 2026-12-29
- The price + model blend puts negative weight on the team ratings (spread -0.49), so its "fair value" moved away from both the price
  and the model. Signals now show the Kalshi midpoint as best estimate for any type that failed, with the model beside it.

## Other sports: plan fixed on 2026-12-29, before prices were compared with outcomes
Question: are Kalshi prices outside the NFL biased by enough to beat fees and the spread, using price alone?
- **Markets:** 25 types across NBA, NHL, college basketball (men, women), college football, Premier League and Champions League.
  Settled 2026-11-11 to 2026-12-29. Sampled by ticker hash: at most 4 spread and 4 total contracts per game, 1 per player and stat,
  every other type in full.
- **Decision time:** four hours before Kalshi's listed expiry, which is about one hour before the start (expiry is start + 3 h; trading
  volume rises from then on). Last hourly candle ending by then, at most 6 h old. Same quote limits as the NFL test.
- **Fit:** games expiring before 2026-12-08. **Test:** 2026-12-08 onward, scored once.
- **One rule, nothing to choose:** logistic recalibration of the midpoint in log-odds, fitted separately per type. Buy at the ask (or
  one minus the bid) when expected value after fees is above 1 cent. One contract per game and type, or per player and stat. $50 flat.
- **Pass rule:** lower end of the game-resampled return interval above zero, with the 5% error rate split across the 25 types
  (0.1% tail each side), and at least 100 test trades. The pooled result is reported with an ordinary 95% interval.
- **Known limits:** seven weeks of data; displayed size unknown; types share games, so they are not independent.
- **Amendment, before any test outcome was examined:** a data check on the fit period found that some types list a later expiry than
  others for the same game (up to 3 h), so some "pre-game" quotes were in-play. The start is now taken from the game's earliest expiry.
  Games whose winner settled under 1.5 h after that start are dropped, as the start must be wrong. College football is excluded because its
  expiry does not identify kickoff. That leaves 22 types; the error rate is still split across 25.

### Other sports: final test, 2026-12-08 onward, scored once on 2026-12-29
- No type passed. All 595 trades across 278 games: -$788, -2.6% (-14.0% to +9.2%). Two types had too few fit games (KXEPLBTTS, KXUCLGAME).
- In 12 of the 20 scored types the rule found nothing worth more than 1 cent after fees, so it made no trades.
- Best results: NBA winner +14.3% (-29.2% to +60.9%, 74 trades) and NBA spread +10.4% (-9.0% to +30.8%, 124 trades). Both ranges include a loss.
- NBA rebounds: recalibration reduced error by 0.40% (0.18% to 0.63%), but that is too small to cover fees. One such result in 20 can be luck.
- Data check before scoring: 67,632 usable quotes, no quote after the decision time, no game in both periods. Full table: `reports/sports.json`.

## Crypto up/down, 15 minutes: plan fixed on 2026-12-29, before prices or formulas were compared with outcomes
Markets: KXBTC15M and KXETH15M. YES pays if the index average over the last minute is at least the average over the minute before the
window opened (the strike, known at the open). About 4,360 windows each from 2026-11-13.
- **Formula.** P(up) = F( (ln(S/K) - b) / (sigma * sqrt(tau - 40)) ), with S the Coinbase price, K the strike, tau seconds left (at least 60).
  The 40 comes from settling on a 60 s average: the average of a random walk over its last 60 s has variance (tau - 60) + 60/3.
  b is the recent gap between Coinbase and past strikes. F is a normal curve recalibrated on fit data, which allows fat tails.
- **Volatility.** HAR regression (Corsi 2009) in logs: squared one-minute returns over 15 min, 1 h, 6 h and 24 h, plus time of day and weekend.
- **Forecasts compared:** Kalshi midpoint; recalibrated midpoint; formula alone; midpoint + formula; midpoint + formula + recent
  5, 15 and 60 minute returns scaled by volatility (momentum or reversal).
- **Decision times:** 2, 5, 8, 11 and 13 minutes after the open. At most one trade per coin and window: the first time the rule fires.
- **Trades:** taker, at the quoted ask or one minus the bid, exact fee, $50 flat, spread at most 5 cents, price 3 to 97 cents.
  Thresholds 1, 2 and 4 cents of expected value after fees.
- **Periods:** fit before 2026-12-06, validation 2026-12-06 to 12-15, final test 2026-12-16 to 2026-12-29 12:00 UTC, scored once.
- **Choice:** per coin, the variant with the best lower 95% bound in validation, with at least 100 trades.
- **Uncertainty:** resample six-hour blocks, because nearby windows share volatility and drift.
- **Pass rule:** lower end of the final return interval above zero with the 5% error split over the two coins, and still above zero return
  when the fill is taken one minute after the signal. A pass allows paper trading only.
- **Known limits:** Coinbase stands in for the settlement index; both quotes are read at the same minute mark, which assumes no delay.

### Crypto validation, 2026-12-06 to 12-15 (4 forecasts x 3 thresholds x 2 coins = 24 variants)
- Data check on the fit period: every settlement agrees with the next window's strike, no irregular windows. Coinbase differs from the
  strike by about 2.4 basis points around its recent average, which is noise the formula cannot remove.
- No forecast beat the Kalshi midpoint. The formula alone was 0.5% (BTC) and 1.0% (ETH) worse on Brier score.
- No variant with 100 trades had an interval above zero. Chosen by the rule: BTC price + formula + momentum over 4 cents
  (+7.7%, -7.3% to +23.6%) and ETH formula alone over 4 cents (+9.5%, -8.0% to +27.7%).

### Crypto final test, 2026-12-16 to 12-29, scored once on 2026-12-29
| Coin | Chosen rule | Bets | Net | Return (97.5% range) | One minute late | Passed |
|---|---|---|---|---|---|---|
| BTC | price + formula + momentum, over 4c | 174 | +$1,015 | +11.3% (-12.5% to +45.2%) | +2.7% | no |
| ETH | formula alone, over 4c | 466 | -$2,859 | -11.8% (-26.5% to +4.9%) | -19.5% | no |

- No forecast beat the Kalshi midpoint. The formula alone was 3.5% (BTC) and 4.3% (ETH) worse on Brier score.
- **Data fault found after scoring:** Coinbase history has a 128-minute gap from 2026-12-19 16:05 to 18:13 UTC (first written as starting at 18:13; corrected the same day) and the backtest carried a stale price
  through it. The score above stands. After-the-fact check without the affected day: formula 0.3% (BTC) and 0.4% (ETH) worse than Kalshi,
  BTC rule +20.9% (-8.4% to +56.9%, 137 bets), ETH rule -8.7% (-25.1% to +8.1%). Neither would have passed.

### Crypto forward test, fixed 2026-12-29 before any of its results
- Coefficients are frozen in `reports/crypto_frozen.json` (trained to 2026-12-29 12:00 UTC, without the faulty day). `crypto_live` logs each
  forecast with the live quote before the result is known. Forecasts are skipped when an exchange minute is missing.
- The same two rules are scored as hypothetical bets, at the live quote, capped by the size on offer. They are not paper trades.
- Judged once per coin at 1,000 bets, with a 97.5% interval. BTC is the lead (positive in validation and the final test); ETH is not.
  The website shows a running total, which must not be used to stop early or change the rule.

### Resting-order test: data collection started 2026-12-29
- The recorder saves books; Kalshi keeps public trades, which will show when a resting order would have filled.
- Rules will be written here before the recordings are compared with outcomes. Earliest useful date: about 2027-01-12.

## Daily high temperature: plan fixed on 2026-12-29, before any price or forecast was compared with an outcome
Question: does a forecast from public weather-model data beat Kalshi after fees?
- **Markets:** 20 US cities (`KXHIGH` NY, CHI, AUS, MIA, DEN, LAX, PHIL, and T-prefixed SFO, SEA, PHX, HOU, DC, DAL, BOS, ATL, LV, MIN, NOLA,
  OKC, SATX). Each city and day is one event of about six contracts. They settle on the station's daily climate report maximum; from
  2026-08-14 the rules name The Weather Company as the source, with the same stations. The day is midnight to midnight local standard time.
- **Settlement check, done:** station maxima from NOAA's regional climate centers (ACIS) equal Kalshi's settlement value on 97.3% to 100% of days
  in each city since 2025 (Houston lowest, from a run of days in July 2026 that ACIS now shows 2 to 4 degrees lower). Bets are scored on Kalshi's own settlement.
- **Forecast source:** National Blend of Models text bulletins (NBS) in NOAA's public archive, by run: daytime maximum and its spread. The lead time is
  part of the file. The archive's file time shows when each bulletin was posted (sampled: 37 to 92 minutes after the run). Any bulletin
  posted after the decision time is dropped. Open-Meteo's stitched history was not used.
- **No observations:** the Iowa archive of hourly observations stopped accepting connections during setup, so same-day temperatures are not used.
- **Decision times:** evening = 21:00 UTC the day before, with the 18 UTC run. Morning = 15:00 UTC on the day, with the 12 UTC run.
- **Model:** maximum = bulletin value + correction. Correction: ridge regression (penalty 10) on city and on the average miss of the last 30 known days
  (up to two days before the market day). Spread: ridge on city and log of the bulletin's spread. Shape: the smoothed pooled distribution of past
  scaled misses. Refitted each month on earlier days only, from 2025-06-01. Contract chances are sums over whole degrees.
- **Forecasts compared:** Kalshi midpoint; recalibrated midpoint; model alone; price + model (logistic on both in log-odds, all cities pooled).
- **Quotes:** last hourly candle ending by the decision time, at most 3 h old, 0 < bid < ask < 1, spread at most 10 cents, price 3 to 97 cents.
- **Trades:** taker at the ask or one minus the bid, exact fee, $50 flat, at most one contract per event (highest expected value).
- **Periods:** price fit 2026-02-11 to 09-30 (every third day, ten cities a day chosen by hash, 780 events). For validation only, it is split at
  2026-07-01. **Final test:** 2026-10-01 to 12-28, all 20 cities, 89 days, scored once with the fit from all earlier days.
- **Primary rule, the only one that can pass:** evening, price + model, expected value over 2 cents. The other 11 combinations of two times, three
  forecasts and two thresholds (2 and 4 cents) are exploratory.
- **Uncertainty:** resample whole days, because cities share weather. **Pass rule:** at least 100 bets, lower end of the 99% interval for the
  final return above zero, and a positive return when filled one hour later. A pass allows paper trading only, after an audit.
- **Known limits:** displayed size is unknown; the bulletin's maximum covers roughly 7 a.m. to 1 a.m., so highs set just after midnight are missed;
  hourly candles hide moves within the hour.

- **Fix made before scoring:** the project's look-ahead check found that the step joining weather quotes to decision times crashed on the
  one-hour-later price. Fixed and tested on made-up quotes before any validation or final score. The plan is unchanged.

## Crypto price levels, hourly and 5 PM: scored 2026-12-29, not passed
Plan, amendments and full result: `docs/experiments/crypto_levels.md`. 174 held-out bets returned -3.0% (99% range -22.5% to +20.5%).
Forecast error was level with Kalshi's (0.1% better, -0.9% to +1.1%). The rule bet far less often than planned, so a small edge cannot be ruled out.

## Daily gas prices: scored 2026-12-29, not passed
Plan and full result: `docs/experiments/economics.md`. 76 held-out bets returned -0.6% (99% range -17.0% to +15.8%), and it missed the 100-bet minimum.
Error was 1.8% worse than Kalshi's. The forecast alone made +29.6% in validation and lost 57% in the final test. Other economic series have too few releases.

## Crypto formula version 2, 2026-12-29: gain not confirmed
16 logged variants, one chosen (number 14: high-low and fast volatility, no built-in direction). On 6 to 15 December, scored once, it beat the old formula by
+0.18% in log loss (-0.17% to +0.51%), and was worse than Kalshi's price by 0.59% (-1.17% to -0.01%). It will be logged beside the old one on future windows only.
Details: `docs/experiments/crypto_v2.md`.

## Contradictory Kalshi prices, 2026-12-29: none after fees
25 sweeps in 80 minutes over about 148,000 active markets. 2 proven candidates in the listing, 0 profitable in live books. Each group was seen once every
192 seconds on one afternoon, so contradictions lasting seconds were mostly missed. Details: `docs/experiments/consistency.md`.

## Cached Kalshi quotes, found 2026-12-29
`/markets` and `/markets/{ticker}` serve prices roughly 8 to 20 seconds old (small sample). `/markets/orderbooks` does not. The crypto forward test logged cached
quotes from its start, so its rows up to the fix are kept but judged separately. Play-money fills always used the order book.

### High temperature validation, fit to 2026-06-30, scored on 2026-07-01 to 09-30 (12 combinations)
- Data: 23,039 bulletins, 2,560 events with prices. Bulletins posted after their decision time were dropped before anything else.
- No forecast beat the Kalshi midpoint. The model alone was 10.1% (evening) and 17.1% (morning) worse on Brier score; price + model was 0.7% worse
  (evening) and level (morning).
- Primary rule: 68 bets, -14.5% (99% range -39.6% to +13.9%), one hour late -13.9%. No combination had an interval above zero.
- A chance-of-luck figure from `kalshiquant.luck` was added to the report before the final run. It is not part of the pass rule.
- Validation gives no evidence of an edge. The final test is run anyway, once, unchanged.

### High temperature final test, 2026-10-01 to 12-28, scored once on 2026-12-29
| Decision | Forecast | Brier score against Kalshi (95% range) | Bets over 2c | Net | Return (95% range) | One hour late |
|---|---|---|---|---|---|---|
| Evening | **price + model (primary)** | +0.05% (-0.16% to +0.27%) | 10 | -$24 | -4.8% (99%: -46.6% to +33.1%) | -2.5% |
| Evening | recalibrated price | +0.09% (-0.14% to +0.33%) | 0 | | | |
| Evening | model alone | -29.5% (-33.0% to -26.2%) | 1,776 | -$9,952 | -10.8% (-18.7% to -2.3%) | -11.1% |
| Morning | price + model | -0.04% (-0.10% to +0.03%) | 0 | | | |
| Morning | recalibrated price | -0.11% (-0.17% to -0.05%) | 0 | | | |
| Morning | model alone | -42.0% (-47.1% to -37.2%) | 1,747 | -$21,236 | -23.3% (-30.5% to -15.6%) | -25.3% |

- **Not passed.** The primary rule made 10 bets, needed 100, and lost money. Luck alone does as well or better (p = 0.999, 12 combinations counted).
- 1,780 events on 89 days, all 20 cities. Over 4 cents, the primary forecast made one bet and the model alone lost 10.7% and 23.4%.
- The weather model by itself loses money clearly. Fitted on earlier days, the blend put so little weight on it that it almost never bets.
- **Checked after scoring because the gap looked large:** settlements match the station maxima on 99.97% of contracts, the bulletin's typical miss
  (about 2.6 degrees in the evening) is the same as in earlier months, and the model's middle-range chances match how often they happened. No fault found.
  Its extreme chances were too confident: contracts it gave over 60% averaged 88% (evening) but won 39% of the time (33 contracts).
- **Weakest point:** one free source and no same-day temperatures. Kalshi traders see newer models and live readings, above all in the morning.

## NFL model version 2, 2026-12-29: better than version 1, worse than Kalshi
23 team and 17 player variants, chosen before 2025 and 2026 weeks 1 to 9 were scored once. More accurate than version 1 in all seven market types on contracts Kalshi listed,
but only total points clearly so (+2.6%, +0.6% to +4.4%). Less accurate than Kalshi's midpoint in all seven; the range includes zero only for total points
(-1.1%, -3.5% to +1.1%). No betting rule was tested. Weeks 10 on were not used. Details: `docs/experiments/nfl_v2.md`.

## News forward test, plan fixed 2026-12-29 before stories were compared with prices
Primary rule: trade a team's winner contract on the first clear injury or suspension story, close 60 minutes later, all fees and spreads paid. Judged once, at 150 games, with a 99% interval.
Only stories first seen after 2026-12-29 22:36 UTC count. The rule that always logs the winner contract was added at about 22:52 UTC. Details: `docs/experiments/news.md`.

### High temperature live desk, frozen 2026-12-29 after the final test (play money and the Weather page only)
- `reports/weather_frozen.json`: the test's model refitted on all days to 2026-12-28, as its monthly schedule requires for January, with the price step
  of the final test. `kalshiquant/weather_desk.py` never refits.
- Signals: the tested price + model chance, only in the first 15 minutes after 21:00 UTC (day before, 18 UTC run) and 15:00 UTC (the day, 12 UTC run).
  The test's own rule made 10 bets in 89 days, so the play-money account will rarely bet.
- The Weather page shows the model alone beside Kalshi's price. Live readings are used only to rule out ranges already passed, which was not tested.
  After 5 p.m. local standard time no chances are shown, because the high has probably happened.
- Side-by-side check on 2026-12-26 to 12-28: bulletins, posting times, recent misses, centre and spread are identical in all 120 city decisions.
  With the test's prices, the final chance differs by at most 0.05 points on 465 contracts, from the January refit.

## Crypto forward test moved to live order-book prices, 2026-12-29 about 17:15 CST
Formulas and rule unchanged. Rows before the change have no `src` and are judged separately; windows with both kinds are excluded. Version 2 is logged for comparison only:
judge `formula v2` against `formula alone` on the same rows by log loss in six-hour blocks, once, 8 weeks after logging starts.

## NFL side-by-side log, plan fixed 2026-12-29 before its first game
Old model, version 2 and Kalshi, saved at the same moment before each kickoff. One primary comparison: total points, version 2 against Kalshi, last-hour snapshot, resampled by game, one look at 440 games.
That takes until about the middle of the 2028 season. Accuracy only, no betting rule. Details: `docs/experiments/nfl_v2.md`.

## Bar for calling a trade good lowered, 2026-12-29 about 18:20 CST, by owner decision
Old bar: whole held-out range above zero plus an independent check. New bar: at least 100 held-out bets, positive return, and positive in validation (NFL, crypto) and one minute late (crypto) where the report records them.
**This was chosen after seeing every result, so it is not a test and proves nothing.** Clearing it: BTC 15-minute (+11.3%, -12.5 to +45.2), NFL receiving yards (+4.5%, -6.8 to +16.2),
NBA spread (+10.4%, -9.0 to +30.8; its report has no validation period). They are the best of about 30 rules tried. Rules, thresholds, risk limits, locked reports and the strict paper account are unchanged.
Judge the new bar only on calls made after this time, in `data/live/verdicts.jsonl`.

## Metrics extended to the retuned models, 2026-12-29
Describes already-scored periods only; selects nothing. Old figures reproduced exactly. Passing yards first showed 21.9% below the baseline; 8.1% among starting quarterbacks, because the baseline does not know who starts. Report the 8.1%.

## Weather version 2: plan fixed on 2026-12-30 UTC, before any new source was compared with outcomes
- Adds the European model, local National Weather Service forecasts, NOAA station guidance, three global models and same-day station readings to version 1's single source.
  16 variants, chosen on 2026-04-01 to 06-30, validated on 2026-07-01 to 09-30 (days version 1 has already seen). Version 1's final period is not used.
- The fair test is a live log beside version 1 and Kalshi, judged once after 60 market days. No bets. Full plan: `docs/experiments/weather_v2.md`.
- **Result:** all sources together won the tuning, plus station readings in the morning. On the validation contracts version 2's Brier score was better than version 1's by 4.7% (evening)
  and 8.0% (morning), and **still worse than Kalshi's midpoint by 4.9% (1.6% to 8.1%) and 7.8% (1.8% to 14.1%)**. No edge. NOAA's hourly guidance and the European model helped most;
  the local office forecasts and older guidance added almost nothing beyond the others. No bets were scored, so there is no luck figure; 16 variants were tried.
- **Refitted before any live row:** NOAA ended NAM guidance on 2026-11-03. The running model is fitted without it, same variants and dates: 4.2% and 8.4% better than version 1, 5.5% and 7.3% worse than Kalshi.
- **Fixed before scoring:** about 1% of local office highs were read onto the wrong day.

## Self-tuning maker rule: plan fixed on 2026-12-30, before any of these trades were compared with outcomes
Question: can resting orders beat Kalshi's prices where taking the listed price could not? Every finished test here took the listed price and paid the
taker fee. Published work on 300,000 Kalshi contracts finds that makers lose far less than takers, and that cheap contracts are overpriced
([Bürgi, Deng and Whelan](https://www.ucd.ie/economics/t4media/WP2025_19.pdf)). This tests it on newer data, with a rule that re-tunes itself.

- **Data:** Kalshi's public trade records, which name the taker's side. A random (hash-based) daily sample of settled markets in 14 families that charge
  makers no fee: nine MLB types, SOL, XRP and DOGE 15-minute, WTI oil, and daily high temperature in 20 cities. The first 13 were never compared with outcomes
  here. Temperature uses only days up to 2026-09-30; its locked final period is not touched. Block trades are dropped.
- **Periods by closing date:** learning 2026-05-01 to 07-31; check of the pipeline 08-01 to 08-31; final 09-01 to 10-31, scored once.
- **Cells:** family x maker's side (yes, no) x maker's price (2-10, 10-30, 30-50, 50-70, 70-90, 90-98 cents) x phase. Phase is known in advance: before or
  after the scheduled start (MLB), and time to the scheduled close (others).
- **Self-tuning:** every Monday 00:00 UTC, average profit per cell is re-estimated from markets already settled, pulled toward the overall average by how noisy
  it is, and the rule quotes the next week only in cells with at least 50 events whose estimate is above zero by one standard error. Nothing is chosen by hand.
- **Fills, two assumptions.** Average case: a share of every trade in the cell. Worst case: filled only when a trade goes through our price within 10 minutes,
  which is what the back of the queue gets. The worst case is used for learning too, and it is the one that must pass.
- **One bet** is 100 contracts per market and cell at the average fill price. Three variants: maker worst case (primary), maker average case, and the same
  self-tuning applied to takers with fees.
- **Pass:** at least 100 final bets, 95% range of the return above zero (resampling whole days), and luck below 5% after counting three variants. A pass would
  still need a forward test on live order books, because trade records cannot show our own effect on the queue.

### Self-tuning maker rule: August pipeline check, 2026-12-30, and one bug fixed before the final period was looked at
- **Bug:** a bet's price was the average fill over a market's whole stay in a price range. A price that falls through the range then gets later, cheaper
  fills it could not have waited for. On simulated fair prices this showed about +4 cents a contract in the cheap ranges and -5 in the dear ones, and the
  self-tuning picked exactly those. August showed a false +12.8% in the worst case.
- **Fix:** one order per range at its first fill. Simulated fair prices now show zero for average fills and a loss for worst-case fills. A test keeps it so.
- **August after the fix** (chosen by the rule; range from resampling days):

| Variant | Bets | Return | All cells, no choosing |
|---|---|---|---|
| Maker, worst case (primary) | 1,378 | +0.4% (-5.9% to +6.8%) | -0.2% (-1.1% to +0.8%) |
| Maker, average case | 5,781 | +4.0% (+0.5% to +7.3%), luck 5.3% | +3.3% (+2.6% to +4.0%) |
| Taker with fees | 19 | -4.5% | -5.4% (-6.0% to -4.8%) |

- Nothing else in the plan changed. The rule, cells and pass mark are as fixed before the data was compared.

### Self-tuning maker rule: audit and corrections, 2026-12-30, still before the final period was looked at
An independent audit reproduced every August number above and found these faults. All are fixed; the cells, the tuning and the pass mark are unchanged.
- One large order can hit several bids at the same moment. The code took them in stored order; a real one fills the highest bid first. Tested.
- 8% of average-case bets were chosen with results that arrived after their fill. The choice now uses the week of the fill.
- Luck now counts bets on one game, or one time slot, as moving together.
- Kalshi halved MLB taker fees from 2026-08-07 to 2026-12-14. The taker variant now uses that. No maker fee was found for any of the 14 families.
- **The average case is not achievable as it stands.** It is the first fill in each price range, so it assumes being first in line. Later fills earned
  less, and in the audit a trader joining after the first trade lost 2.5% (-3.7% to -1.3%). It is a ceiling, not an estimate.

| August, corrected | Bets | Return | All cells, no choosing |
|---|---|---|---|
| Maker, worst case (primary) | 761 | -3.9% (-10.7% to +3.6%) | -1.2% (-2.1% to -0.2%) |
| Maker, first in line | 4,670 | +2.7% (-1.0% to +6.3%), luck 45% | +2.5% (+1.8% to +3.2%) |
| Taker with fees | 25 | -3.8% | -4.2% (-4.9% to -3.6%) |

- August gives no evidence that the primary rule works. The final is scored anyway, once, unchanged.

### Self-tuning maker rule: final test, 2026-09-01 to 10-31, scored once on 2026-12-30: not passed
| Variant | Bets | Return (95% range) | Luck, three variants counted | All cells, no choosing |
|---|---|---|---|---|
| **Maker, worst case (primary)** | 2,086 | +4.5% (-1.4% to +10.3%) | 37% | -1.0% (-1.7% to -0.3%) |
| Maker, first in line (a ceiling) | 7,635 | +7.2% (+3.9% to +10.4%) | 2.7% | +2.1% (+1.5% to +2.8%) |
| Taker with fees | 199 | -4.3% (-7.6% to -0.9%) | 99.9% | -3.7% (-4.3% to -3.0%) |

- **Not passed.** The primary range includes zero and luck explains it 37% of the time. In August the same rule lost 3.9%.
- The first-in-line figure cannot count as an edge: it assumes the best place in the queue, and the audit showed later fills earning less.
- What it does show: choosing cells from past results beat not choosing, in the worst case (+4.5% against -1.0%) and first in line (+7.2% against +2.1%).
  The gain came from baseball. The coin families lost or were flat in the worst case.
- Next: whether a real order would be filled can only be learned from live order books. Baseball is out of season, so any follow-up needs markets that
  are trading now, a new plan and new data. September and October 2026 of these families are used up.

### Weather version 2 play-money account, rule fixed 2026-12-30 before its first bet
- By owner request, a separate account bets version 2's own chance when it beats the price by more than 5 cents after fees, in the 15 minutes after each
  decision (21:00 and 15:00 UTC). Half Kelly, at most 2% of the account per city and day. Fills use the live order book.
- Expected to lose: on validation version 2 had more error than Kalshi's price. This is a display, not a test, and it changes nothing in the forecast log.

### News on every kind of market, forward test fixed 2026-12-30 before its first priced story
- Rule: if the midpoint moves at least 3 cents from 60 minutes before a story to 5 minutes after, follow it: buy at the 15-minute offer, sell at the bid after 24 hours, taker fees on both.
- Read once, at 200 finished trades in 40 series or on 2027-06-30. Pass: low end of a 99% range, resampled by series, above zero. Variants tried: 1.
- Audited before the start: no look-ahead, no false profit on fair simulated prices, faults fixed. Links wrong or doubtful: 13%. Details: `docs/experiments/news_wide.md`.

### News on past data, choosing period scored 2026-12-31: failed
- Question: after a burst of headlines about an event, does a price that has just moved at least 3 cents keep moving by more than the costs? Plan, corrections and two audits came before any
  result: `docs/experiments/news_history.md`. Code and plan committed as 1240bc5 before scoring. Output: `reports/news_history_choose.json`.
- Primary rule, 4 July to 30 August 2026: 998 trades, 356 events, 240 series. Return after costs -9.9% (99% range -12.1% to -7.7%).
- Before spread and fees the trades lost 0.7 cents a contract, and costs took about 5 more. So this is not a good signal eaten by fees: there was no follow-through to begin with.
- Against equal moves with no news (1,680 trades, -10.9%): +0.2 cents a contract (95% range -0.9 to +1.4), so no difference was found.
- The other three variants also lost: exit after 4 hours -9.6%, moves of 5 cents or more -10.7%, betting against the move -9.2%. Variants tried: 4. Luck figures 0.999 and 1.0.
- Decision: the final period (1 September to 15 December 2026) is not scored and its prices were not downloaded. The rule can no longer pass, because a pass needs a positive choosing period,
  and unread data is worth more to a new idea. It stays reserved for one.
- Limits: about a third of the matches were on the wrong subject, the headline list runs minutes behind the news, and only politics, elections, economics, entertainment and science were covered.
  It does not rule out faster reading, or judging what a story means instead of following the price.
- The live test in `docs/experiments/news_wide.md` uses a similar rule and goes on unchanged. This result makes a pass there less likely.
