# Crypto 15-minute forecast, version 2

## Plan fixed on 2026-12-29, before any forecast was compared with an outcome for this work
**Question:** can a better formula forecast Kalshi's 15-minute BTC and ETH markets more accurately than `kalshiquant/crypto.py` does?
This is about accuracy. No bets are scored here.

**Reserved.** Windows closing after 2026-12-16 00:00 UTC, and coin prices from then on, are filtered out when files are read. The live recordings
(from 2026-12-29) are not used, apart from checking which fields exist.

**Data**
- Coinbase minutes from 2025-07-01 to 2026-12-15: `data/crypto_levels` and `data/crypto`, copied to `data/crypto_v2`.
- Kalshi strikes from 2026-06-28 (about 170 days, against 23 used before). A window's result is known without its price: it is UP when the next
  window's strike is at least its own. This is checked against the settlements we have from 2026-11-13. A window with a missing neighbour is dropped.
- Kalshi prices only from 2026-11-13.
- A missing Coinbase minute in the past 24 hours means no forecast. Nothing is carried forward.

**Periods**
| Part | Dates (UTC) | Use |
|---|---|---|
| Price history | 2025-07-08 on | Fits volatility only |
| First fit | 2026-06-28 to 07-31 | Fits the step from distance to chance |
| Development | 2026-08-01 to 12-05 | Every comparison. Each month is forecast with fits from earlier days only |
| Confirmation | windows closing after 2026-12-06 00:00, up to 12-16 00:00 | Scored once, for old, new and Kalshi's price |

The confirmation block was the validation period of the first test, so the old formula's score there is already known (0.5% and 1.0% worse than Kalshi).
No version 2 idea has been scored on it. It is short, so the real judge is windows after the freeze.
The development months overlap the final period of `crypto_levels.md`. Nothing here changes that frozen plan, but version 2 may not be called
independent evidence in those hourly markets.

**Forecasts scored:** 2, 5, 8, 11 and 13 minutes after the open, both coins pooled.

**Measures**
- Main: log loss, with chances limited to 0.3% to 99.7%. Also Brier score, and the calibration slope and intercept (1 and 0 are perfect).
- Ranges: 95%, resampling six-hour blocks. Both coins stay together in a block.
- Best of many: the same resampling asks how often the best of all variants would look this good if none were better than the old formula.
  (`kalshiquant/luck.py` tests bets, not forecasts, so it does not apply directly.)

**Diagnosis first,** old formula on development data: calibration by minute, hour of day, volatility level and distance from the strike.

**Variants: at most 16, each logged, whatever the result.** Old = the original recipe refitted each month on the 23 days before it.
1. Same recipe, all earlier history.

Each of these is added alone to number 1:
2. A fixed error for the gap between Coinbase and the index, so the uncertainty does not shrink to nothing near the close.
3. Student t curve in place of the normal curve with its cubic correction, one shape for all minutes.
4. Volatility from each minute's high and low as well as its close.
5. A finer time-of-day pattern for volatility: each quarter hour, separately for weekends.
6. Faster volatility after jumps: the last 5 minutes and the largest recent move.
7. Volatility forecast for the time actually left, not always for 15 minutes.
8. BTC leading ETH: the other coin's latest returns and volatility.
9. Momentum or reversal over 1, 5 and 15 minutes.
10. A fitted estimate of the exchange gap: weights on recent gaps, and the minute's average price beside its last price.
11. Coinbase and Bitstamp together, for price and gap (Bitstamp's free public minutes).

Then:

12. All single ideas whose range against number 1 is above zero, together.
13. Number 12 averaged in log-odds with a small boosted-tree model on the same inputs.
14. to 16. Kept for ideas that the diagnosis suggests, or for removing parts from number 12. Each is described here before it is run.

**Choice:** the lowest development log loss. A simpler version is taken instead when the range of the difference between the two includes zero.
The same version is used for both coins. An idea that needs a feed `crypto_live.py` does not have is reported, not frozen.

**Blend with the price.** One exploratory extra: Kalshi's price plus the chosen formula, in the same form as the old blend, fitted on
2026-11-13 to 12-05. It is scored in the confirmation run and cannot change the choice.

**Confirmation:** "confirmed" only if the range for the improvement in log loss over the old formula is above zero. Kalshi's price is scored on the
same rows (both quotes present, spread at most 5 cents). Only beating that price on new windows would be an edge.

**Freeze:** the chosen version is refitted once on everything before 2026-12-16 and saved in `reports/crypto_v2.json`.
