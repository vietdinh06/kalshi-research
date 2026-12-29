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

## Log

### Diagnosis of the old formula (development, 120,170 forecasts, 12,017 windows a coin)
- It is already close to calibrated: calibration slope 0.98. By minute the favourite wins as often as stated, within 0.3 points.
- **Leans UP:** outcomes given 40 to 50% happened 42.3% of the time (45.1% stated), and most other groups also came in below. The fitted constant carries
  the last weeks' price direction forward. Overall shift -0.04 in log-odds.
- **Time of day:** too sure from 00 to 02 UTC (favourites said 78.1%, won 75.7%), not sure enough from 14 to 18 UTC (77.5% said, 78.6% won).
- **Volatility:** too sure in the most volatile fifth (79.8% said, 79.0% won), not sure enough in the calmest (75.6% said, 76.6% won).
- **Distance:** slightly too sure when 2 to 3 standard deviations away (99.2% said, 98.8% won). Fine elsewhere.

### Variants 0 to 11 (gain in log loss; positive is better)
| Variant | Log loss | Over old | Over number 1 (95% range) |
|---|---|---|---|
| 0 old | 0.44475 | | |
| 1 all history | 0.44463 | +0.03% | |
| 2 gap error | 0.44462 | +0.03% | +0.00% (-0.01% to +0.01%) |
| 3 student t | 0.44512 | -0.08% | -0.11% (-0.18% to -0.04%) |
| 4 high-low vol | 0.44396 | +0.18% | +0.15% (+0.07% to +0.22%) |
| 5 quarter-hour vol | 0.44429 | +0.10% | +0.08% (-0.00% to +0.16%) |
| 6 fast vol | 0.44450 | +0.06% | +0.03% (+0.00% to +0.05%) |
| 7 time left | 0.44482 | -0.02% | -0.04% (-0.08% to -0.01%) |
| 8 other coin | 0.44471 | +0.01% | -0.02% (-0.06% to +0.02%) |
| 9 momentum | 0.44452 | +0.05% | +0.02% (-0.06% to +0.10%) |
| 10 fitted gap | 0.44482 | -0.02% | -0.04% (-0.08% to -0.00%) |
| 11 bitstamp | 0.44469 | +0.01% | -0.01% (-0.04% to +0.01%) |

### Numbers 12 to 16, described before they were run
- 12, by the rule: high-low vol and fast vol together.
- 13, by the plan: number 12 averaged in log-odds with a small boosted-tree model.
- 14: number 12 with no built-in direction. The fitted constant is removed, because the diagnosis shows it carries old price direction forward.
- 15: number 14 plus the quarter-hour pattern, because the diagnosis shows errors by time of day and number 5 only just missed.
- 16: number 15 without fast vol, to see whether the smaller version is enough.

No further variants after these.

### Variants 12 to 16 (all 16 are now used)
| Variant | Log loss | Over old (95% range) | Over number 1 |
|---|---|---|---|
| 12 winners together | 0.44395 | +0.18% (+0.02% to +0.33%) | +0.15% |
| 13 with trees | 0.44395 | +0.18% (+0.02% to +0.34%) | +0.15% |
| 14 no direction | 0.44364 | +0.25% (+0.08% to +0.42%) | +0.22% |
| 15 no direction, quarter-hour | 0.44345 | +0.29% (+0.11% to +0.47%) | +0.27% |
| 16 number 15 without fast vol | 0.44346 | +0.29% (+0.11% to +0.47%) | +0.26% |

- Counting all 16 tries, luck alone gives a best variant this good about 0.1% to 0.4% of the time. The gain is probably real, and it is very small.
- **Chosen: number 14.** Number 15 scored lowest, but neither 14 nor 16 is clearly worse (14 trails 15 by 0.04%, range -0.03% to +0.12%), and the rule
  takes the simplest. Number 14 saves about 30 numbers a coin, 16 about 210.

### Fixed before the confirmation run
- Old and new are both fitted on data before 2026-12-06: the old one on 23 days, the new one on all history.
- Old against new is judged on every forecast in the block. Kalshi's price and the blend are compared on the rows with a usable quote.

### Confirmation, 2026-12-06 to 12-15, scored once on 2026-12-29: not confirmed
Every forecast in the block (9,500 in 1,900 windows):

| | Log loss | Brier | Calibration slope |
|---|---|---|---|
| Old | 0.44483 | 0.14846 | 1.03 |
| New | 0.44402 | 0.14818 | 1.00 |

New over old: +0.18% (-0.17% to +0.51%). The size matches development, but the range includes zero, so by the rule it is **not confirmed**.

Rows with a usable quote (9,309), against Kalshi's price (log loss 0.45039, Brier 0.15038):

| | Log loss | Gain over Kalshi | Brier gain over Kalshi |
|---|---|---|---|
| Old | 0.45389 | -0.78% (-1.44% to -0.16%) | -0.75% (-1.39% to -0.13%) |
| New | 0.45306 | -0.59% (-1.17% to -0.01%) | -0.55% (-1.14% to +0.05%) |
| Price + new (exploratory) | 0.45093 | -0.12% (-0.33% to +0.07%) | -0.16% (-0.39% to +0.06%) |

By coin, log loss, new against Kalshi: BTC -0.23% (-0.92% to +0.42%), ETH -0.97% (-1.84% to -0.08%).
**Kalshi's price is still the better forecast, and adding the formula to it did not help.**

### Frozen version and how to judge it
- `reports/crypto_v2.json`: number 14, refitted on everything before 2026-12-16. `crypto_v2.live(feed, minute, mid)` takes the feed of `crypto_live.py`.
- Judge "formula v2" against "formula alone" of version 1, on the same rows, by log loss with six-hour blocks. Pass: the 95% range is above zero.
- Length, fixed now: **8 weeks of windows after logging starts, scored once.** At this noise, a gain of 0.2% needs about 53 days for an 80% chance of showing.
- Also report both against Kalshi's price. Only beating that price would be an edge.
