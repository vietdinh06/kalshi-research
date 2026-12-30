# Crypto price levels (hourly and daily)

## Plan fixed on 2026-12-29, before any price or forecast was compared with an outcome
**Question:** does a published volatility model, informed by option-implied volatility, beat the Kalshi price after fees on "BTC/ETH above X"?

**Markets (read from the public API).** KXBTCD and KXETHD: "above X", one event an hour, opening one hour before it closes, and a 5 PM New York
event that opens a day or a week earlier. KXBTC and KXETH: price ranges at the same times. All settle on the average of the 60 one-second
CF Benchmarks index values before the hour. "Above" is strict and strikes end in .99 (BTC every $100; ETH every $5, earlier $20).

**What is already seen.** The 15-minute test used the price path from 2026-11-11 to 12-29, including its held-out days. The hourly markets in those
weeks settle on that same path, so they are not independent new evidence. The deciding period is therefore an older stretch that no test in
this project has used.

| Part | Dates | Use |
|---|---|---|
| Fit | 2025-07-08 to 2026-06-30 | Exchange prices and implied volatility only. No Kalshi prices |
| Final (primary) | events 2026-07-01 to 2026-11-10 New York time | Decides pass or fail, scored once |
| Recent | events 2026-11-24 to 2026-12-28 | Same rule, same path as the 15-minute test. Scored in the same run; can veto a pass, not grant one |

There is nothing to choose, so there is no validation period. This departs from fit, validation, final on purpose. The final period is older than
the recent one, but nothing is fitted or chosen on the recent one.

**Sample.** Chosen by SHA-256 of names, never by price, volume or outcome.
- Final: 9 hours a day (not 5 PM), one coin each, plus both coins' 5 PM event every day. Recent: every hourly and 5 PM event.
- One strike per event: the hash picks a target of -1, -0.5, +0.5 or +1 forecast standard deviations from the price at the first decision time;
  the nearest listed strike already open is used. One strike per event means many strikes cannot pose as many bets.

**Decision times.** Hourly events: 45 and 20 minutes before the close. 5 PM events: 4 hours and 1 hour before.

**Model.** P(above K) = 1 - F( (ln(K / S) + b) / (sigma * sqrt(tau - 40)) ).
- S: Coinbase close of the minute ending at the decision time. b: recent gap between Coinbase and the index, from 15-minute strikes known by then
  (exponential average, half-life 4 windows). tau: seconds left; the 40 is the averaging adjustment from the 15-minute test.
- sigma: HAR regression in logs (Corsi 2009) on 15 min, 1 h, 6 h and 24 h realized variance, time of day, weekend, and the log of Deribit's
  30-day implied volatility index (DVOL), last hourly value finished by then. One regression per coin and time left.
- F: the empirical distribution of standardized moves in the fit period, made symmetric, so tails are as fat as they were. No normal curve.
- Any exchange minute missing in the past 24 hours, no index gap within 2 hours, or no DVOL within 3 hours means no forecast.

**Prices.** One-minute candles, bid and ask at the close of exactly the decision minute; no carrying forward. Usable: 0 < bid < ask < 1, spread at most 5 cents.

**Single primary rule.** Model alone. At the first decision time where expected value after the 7% taker fee exceeds **4 cents**, buy YES at the
ask or NO at one minus the bid, price 3 to 97 cents. One bet per event, $50 flat, exact fee. BTC, ETH, hourly and 5 PM pooled.

**Uncertainty.** Resample New York settlement days, which keeps both coins and all hours of a day together. 99% interval, 10,000 draws.

**Pass rule, all four:** at least 100 bets in the final period; lower end of its 99% return interval above zero; return still above zero with every
fill one minute later; return above zero in the recent period. A pass would allow paper trading only, after the results-auditor.

**Accuracy.** Brier score against the Kalshi midpoint on every usable quote, 99% interval by day.

**Exploratory, cannot pass:** thresholds of 2 and 6 cents; each coin and event type alone; a price + model blend fitted on the final period and tried on the
recent one; ranges, recent period only, using the bucket that holds the same target.

**Checks before scoring, without joining outcomes to prices or forecasts:** settlements against our reading of the rules; quote coverage; missing data; no future data.

**Known limits.** Candles do not show size, so $50 fills are assumed. Coinbase stands in for the index. About 600 bets give a range of roughly
+/-12%, so a small real edge would not pass. Direct option-implied probabilities are left out: Deribit's trades are free but expire
at 08:00 UTC, not at these hours. DVOL is a 30-day measure and is assumed not to be revised.

### Amendments before any Kalshi price was downloaded
- Ranges are tested on hourly events only, to stay within the request budget.
- Before candles were joined to anything: 45 early-July ETH events were missed because the $20 strike grid runs 810, 830, not 800, 820. They were added by name.
  The other missing events do not exist (Kalshi maintenance, Thursday 2 to 5 AM).

### Data checks before scoring
- All 4,534 downloaded markets settled as our reading of the rules says. Every settlement value equals the 15-minute strike set at the same minute (4,532 compared).
- Quotes exist at 94% to 100% of decision times and 76% to 100% are usable. Most losses are one-sided prices late in the event. One market has no candles.
- No event is in both periods. Every sampled event has a forecast except 54 around the Coinbase outage, which ran from 2026-12-19 16:05 to 18:13 UTC.
- The fitted moves are about 13% wider than the volatility forecast alone suggests, with fat tails; the empirical distribution carries both.

## Results, scored once on 2026-12-29: not passed
Primary rule, over 4 cents. Ranges are 99%, resampled by day.

| Period | Events with a usable quote | Bets | Net | Return | One minute late | Model error against Kalshi |
|---|---|---|---|---|---|---|
| Final, 2026-07-01 to 11-10 | 1,423 | 174 on 97 days | -$269 | -3.0% (-22.5% to +20.5%) | -2.0% | 0.1% better (-0.9% to +1.1%) |
| Recent, 2026-11-24 to 12-28 | 1,583 | 228 on 35 days | +$1,529 | +12.9% (-29.3% to +58.2%) | +5.4% | 0.4% worse (-1.7% to +0.8%) |

- The model is about as accurate as the Kalshi price, not better. Where it disagreed enough to bet in the final period, it expected 69% wins, the price
  implied 62%, and 64% won. That is less than fees need.
- The rule fired far less often than planned: 174 final bets, not about 600. The range is about +/-21%, not +/-12%, so this test cannot rule out a small edge.

### Exploratory, cannot pass
| Variant | Bets | Return (99% range) |
|---|---|---|
| Final, over 2c | 479 | +1.2% (-13.5% to +18.1%) |
| Final, over 6c | 67 | -3.5% (-29.0% to +25.0%) |
| Final, BTC hourly | 80 | -5.5% (-38.5% to +37.5%) |
| Final, ETH hourly | 55 | -6.3% (-39.1% to +32.7%) |
| Final, BTC 5 PM | 26 | +7.9% (-18.8% to +28.1%) |
| Final, ETH 5 PM | 13 | +4.4% (-33.8% to +26.8%) |
| Recent, over 2c | 588 | +6.3% (-18.4% to +30.9%) |
| Recent, over 6c | 65 | +80.1% (-25.5% to +216.3%) |
| Recent, BTC hourly | 115 | -4.9% (-50.2% to +54.1%) |
| Recent, ETH hourly | 108 | +34.5% (-39.5% to +110.2%) |
| Recent, BTC 5 PM | 3 | -100% (too few days for a range) |
| Recent, ETH 5 PM | 2 | +35.0% (too few days for a range) |
| Recent, ranges, hourly | 46 | -38.7% (-75.5% to -3.9%) |
| Recent, price + model fitted on the final period | 10 | +2.2% (-41.7% to +32.2%) |

- In the final period the 5 PM events show the best accuracy (BTC 2.7% better than Kalshi, ETH 2.1%), but both ranges include zero and both were worse
  than Kalshi in the recent period. This is not a lead without new data.
- The recent profit comes from cheap ETH bets on a path already used by another test, and its range includes a large loss.

### Not checked
- Displayed size at the quote; $50 fills are assumed.
- Direct option-implied probabilities, and any strike other than the one sampled per event.
- Whether Deribit ever revised DVOL.
- July 1 to November 10 is now used up for these ideas, as are the recent weeks.

## Live desk: rules fixed on 2026-12-29, before its first signal
Play money only, by owner decision, although the test failed. Code: `kalshiquant/crypto_levels_desk.py`. Expect losses.

- **Model:** the one that was scored, saved in `reports/crypto_levels_frozen.json` (fitted on 2025-07-08 to 2026-06-30, no Kalshi prices). It is never refitted, and
  the desk calls the test's own functions for the volatility, index gap and forecast.
- **Times:** the test's: 45 and 20 minutes before an hourly close, 4 hours and 1 hour before the 5 PM close. The desk makes no requests in between.
- **Rule for the account:** more than 4 cents after fees, spread at most 5 cents, one bet per event.
- **No row** when an exchange minute is missing in the past day, DVOL is over 3 hours old, the index gap is over 2 hours old, the quote is one-sided or
  wide, or the answer would come more than 8 seconds after the decision minute.

### Differences from the test
- The test tried one strike per event, picked by hash from four distances (-1, -0.5, +0.5, +1 standard deviations). The desk offers all four, and the account takes
  the largest edge. That bets more often and favours the strikes where the model is most wrong, so its return is not a repeat of the test.
- Stakes are half Kelly, not a flat $50.
- Quotes are read about 2 to 6 seconds after the minute, from the order book, not at the minute.
- At :00 and :15 the 15-minute strike set at that same moment is not published in time, so the desk uses the ones before it. The test had it, which was slightly
  optimistic. The effect on a chance is under 0.5 cents in the check below.
- The last three minutes of prices are built from Coinbase trades, not candles. Live candles turned out to be missing or partial for a while after a minute ends,
  partly because Coinbase serves saved copies. A minute counts only when a later trade proves it is over, so an unfinished price is never used.

### Live inputs against the test's
- 12 recent decision minutes, 24 forecasts, 2026-12-27 to 12-28, inputs downloaded again the way the desk does: every chance equals the test's. Leaving out
  the newest strike moves a chance by at most 0.5 cents. No outcomes were used. Repeat with `python -m kalshiquant.crypto_levels_desk compare`.
