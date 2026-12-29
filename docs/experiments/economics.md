# Economic releases and gas prices

## Plan fixed on 2026-12-29, before any price or forecast was compared with an outcome
Question: does a forecast from free public data beat the Kalshi price after fees?

### Feasibility (contract lists only)
One release is one independent event, whatever the number of strikes. A 99% interval on one bet per release, with a return spread of about
90% per bet, detects a true 20% edge with about 240 releases and a 10% edge with about 950 (80% power). At least 100 final releases are
required here, plus earlier ones to fit on.

| Series | Settled releases | Typical volume per release | Free point-in-time source | Decision |
|---|---|---|---|---|
| US gas, daily (KXAAAGASD) | 304, of which 279 consecutive days from 2026-03-26 | 185,000 | Kalshi's own earlier AAA settlements (time-stamped); fuel fund closes | **test** |
| US gas, weekly (KXAAAGASW) | 151, mostly one strike before 2026 | 41,000 | same | too few; same number as a daily release |
| US gas, monthly (KXAAAGASM) | 36 | 924,000 | same | too few |
| Weekly gas, EIA (KXGAS) | 109, ended 2023-09 | 5,400 | EIA | discontinued |
| Jobless claims | 71 from 2025-06, gap in the autumn 2025 shutdown | 23,000 | first releases (DOL, ALFRED) | too few |
| CPI / core CPI, monthly | 66 / 55 | 183,000 / 76,000 | Cleveland Fed nowcast (publication time not proven) | too few |
| CPI / core CPI, yearly | 48 / 47 | 168,000 / 44,000 | same | too few |
| Payrolls / unemployment | 45 / 65 | 219,000 / 37,000 | ALFRED first releases | too few |
| Fed rate / decision | 43 / 31 | 1,159,000 / 2,850,000 | futures-implied odds, not free with history | too few |

### Test: daily US gas price
- **Settlement:** AAA national average for regular on day D, strictly above the strike. AAA publishes once, in the early morning of day D. The market
  closes at 23:59 ET on D-1, before that.
- **Decision time:** 17:00 ET on D-1. Quote = last hourly candle ended by then, at most 3 h old. Late check: same bets at the 18:00 ET candle.
- **Inputs, all public by the decision time:** AAA values up to D-1, used only if Kalshi's settlement time stamp for that day is before the
  decision; closes of the gasoline fund UGA (16:00 ET) up to D-1. A fund is used instead of futures because it has no jump when contracts roll.
- **Forecast:** ridge regression (standardised, penalty 10) of the AAA change on day D. Inputs: change on D-1; mean change over D-2 to D-4 and D-5 to D-7;
  UGA log return summed over calendar days D-1, D-2 to D-3, D-4 to D-7 and D-8 to D-14; Sunday, Monday and Tuesday-Wednesday flags for D.
  Refitted for each day on earlier days only, at least 45. Error scale: exponentially weighted mean squared past forecast error, 14-day half-life.
  Shape: Student t, 5 degrees of freedom. Probabilities clipped to 1-99%.
- **Strikes:** the 9 nearest to a straight-line extrapolation, 2 x V(D-1) - V(D-2). This saves requests and uses only past values.
- **One primary rule, nothing to choose:** logistic blend of Kalshi midpoint and forecast (both in log-odds). Buy YES at the ask or NO at
  one minus the bid when expected value after the exact fee is above 2 cents. Price 5 to 95 cents, spread at most 10 cents. $50 flat on every
  qualifying strike.
- **Periods by release date:** forecast warm-up 2026-03-26 to 05-31; blend fit 06-01 to 08-15; validation 08-16 to 09-15 (a check of the
  pipeline, not a choice); final 09-16 to 12-29, scored once with the blend refitted on everything before it.
- **Uncertainty:** 99% intervals from resampling releases, and again from resampling calendar weeks, since nearby days share trends.
- **Pass rule:** lower end of both 99% intervals above zero, at least 100 bets over at least 50 releases, and a positive return one hour late.
- **Exploratory, cannot pass:** forecast alone; recalibrated price; best single strike per release.
- **Known limits:** displayed size unknown; about 105 final releases can only detect a large edge; UGA history comes from an unofficial Yahoo feed.
- **Sources that failed:** the Wayback Machine refused our requests as automated traffic and EIA returned 403, so neither is used.

## Validation, 2026-08-16 to 09-15, written before the final period was scored
- Download: all 1,908 chosen contracts, 212 releases, no quote later than the decision. Usable strikes with a two-sided quote: 684 chosen, 407 usable
  in the fit period; 279 and 147 in validation. Unusable ones are mostly far strikes with no bid or no offer.
- Before the final period the forecast's error on the AAA value was 1.06 cents (fit) and 1.32 cents (validation), against 1.32 and 1.68 for a straight-line
  extrapolation. In validation real errors were 1.7 times the predicted scale, so the forecast was overconfident.
- The blend gives the forecast almost no weight (0.06, against 1.22 on the Kalshi price).
- Primary rule: 45 bets on 27 releases, -0.3% (99%: -19.0% to +16.2% by release). Brier score 0.1% better than Kalshi (-5.0% to +7.1%), which is nothing.
- Forecast alone: 52% worse than Kalshi on Brier score, yet +29.6% on 78 bets (-37.1% to +116.9%). That mix is what luck looks like.
- Nothing was changed after this. The final test runs as planned.

## Final test, 2026-09-16 to 12-29, scored once on 2026-12-29: did not pass
| Rule | Bets | Releases | Net | Return (99%, by release) | 99%, by week | One hour late | Error against Kalshi (99%) |
|---|---|---|---|---|---|---|---|
| **Price + forecast (primary)** | 76 | 59 | -$23 | -0.6% (-17.0% to +15.8%) | -16.7% to +13.0% | +1.1% | 1.8% worse (7.3% worse to 4.1% better) |
| Forecast alone (exploratory) | 195 | 99 | -$5,831 | -57.0% (-75.2% to -34.1%) | -71.6% to -37.7% | -56.4% | 283% worse (440% to 178% worse) |
| Recalibrated price (exploratory) | 71 | 64 | +$78 | +2.2% (-12.3% to +14.1%) | -11.0% to +11.6% | +1.1% | 2.0% better (1.8% worse to 7.2% better) |

- 105 releases and 352 usable strikes. The primary rule also missed the 100-bet minimum. Best strike per release: -1.3% (-20.2% to +16.5%).
- **Why, checked after scoring:** the forecast did not break. Its error on the AAA value was 1.02 cents, in line with earlier periods, and better than the
  straight line (1.16). Kalshi was simply sharper: the value implied by its prices at 17:00 ET missed by about 0.24 cents, down from
  0.50 in the fit period, against 0.94 for our forecast on the same 98 days. Traders seem to have a near-live view of station prices.
- The forecast-alone profit in validation (+29.6%) turned into -57%. It was luck, as suspected.
- Decision: no trades. Releases through 2026-12-29 are used up for this idea; `kalshiquant.economics final` refuses to run again.

## Checks and limits
- Every one of 4,951 daily contracts agrees with its published AAA value and strike. Forty weekly and 9 monthly values were compared with the daily ones: all agree
  except the weekly for 2026-07-13 (3.876 against 3.872, unexplained; the daily value was used). Four values match AAA's own page.
- Every AAA value used was settled on Kalshi before the decision. The project's look-ahead test covers this market and passes.
- Median spread 24 hours before the close, strikes priced 5 to 95 cents, releases since 2026-11-23 only: weekly gas 2 cents (6 strikes), jobless claims 4 (26),
  payrolls 1 (15), CPI types 1 (2 to 3 each), unemployment 1 (4), core PCE 3 (3). Too few near strikes for monthly gas and the Fed.
- About 63% of chosen final-period strikes had no usable two-sided quote, so results cover contracts still in doubt at 17:00 ET.
- Not checked: size on offer at the quoted price; whether UGA history from Yahoo was ever altered; other decision times; state gas markets.

## When the other series could be tested
At about 200 releases (100 to fit, 100 to score), which still only detects a large edge:
jobless claims about mid-2029 (71 now, 52 a year); CPI about 2038 (66 now, 12 a year); payrolls about 2039; Fed decisions, at 8 a year, about 2047.
For claims, dated ALFRED vintages work without a key and matched Kalshi's settled number on the two releases checked (2026-06-04 and 2026-11-05).
