# Weather version 2: more forecast sources

Plan written 2026-12-30 (UTC), before any new source was compared with a temperature or a price. Version 1 is frozen and stays as it is.
**Question:** do more free forecast sources, and today's station readings, bring our high-temperature chances closer to the truth than version 1,
and closer than Kalshi's price? No betting rule is tested and version 2 never bets.

## Sources and when each counts as known
Decisions are version 1's: evening = 21:00 UTC the day before, morning = 15:00 UTC on the market day. A value is used only if its "known" time is at or before the decision.

| Source | What | Run used, evening / morning | Counted as known |
|---|---|---|---|
| `nbm` | NOAA National Blend text bulletin (version 1's only source) | 18 UTC / 12 UTC | the archive's own posting time |
| `ifs` | European Centre 9 km model, single runs from Open-Meteo | 12 UTC / 06 UTC | run + 8 h (seen live: 5 h 57 min; their docs: 4 to 6 h) |
| `pfm` | The local National Weather Service office's point forecast (Iowa Environmental Mesonet) | latest issued, at most 24 h old | issue time + 15 min |
| `gfs`, `nam` | NOAA station guidance (MOS) maximum | 12 and 12 UTC / 06 and 00 UTC | run + 6 h |
| `lav` | NOAA hourly station guidance (LAMP), highest hour of the day | 18 UTC / 12 UTC | run + 2 h |
| `icon`, `gem`, `gfsraw` | German, Canadian and US global models, Open-Meteo "previous runs" | by lead time | see below |
| `obs` | The station's own readings that day (morning only) | since local standard midnight | report time + 15 min |

- "Previous runs" gives, for each valid hour, a value predicted 24 x N hours earlier, not one run. An hour is used only with the smallest N for which valid time
  - 24 N h + 8 h is at or before the decision. The plain `temperature_2m` history is never used.
- Local offices do not forecast for Houston Hobby; the nearest point (Bush airport, about 35 km) stands in.
- The European archive before 2026-05-12 is described as "Cycle 49R1 hindcasts", so older values may differ slightly from what was published live.
- Weather.com is not used: its terms forbid it. Forecast data by Open-Meteo.com (CC BY 4.0).

## Model
- Each source's guess is corrected by its average miss at that station over the last 30 days known at the decision (up to two days before), shrunk by n / (n + 10).
- Maximum = corrected `nbm` + ridge regression (penalty 10) on the other sources' differences from it and on station. A missing source counts as no difference.
- Spread: ridge on station, log of the bulletin's spread and log of (0.5 + standard deviation among the sources). Shape: smoothed distribution of past scaled misses, as in version 1.
- `obs` (morning): the latest reading minus the `ifs` value for that hour, less its own recent average, as one more input. The highest reading so far is a floor: chance below it moves to it.
- Refitted at the start of each month on earlier days only.

## Periods
- Data from 2026-02-01 (morning: 2026-03-01). The free daily limit of the European source sets this start.
- **Tuning:** 2026-04-01 to 06-30. **Validation:** 2026-07-01 to 09-30, on version 1's sampled priced contracts. These validation days were already scored once by
  version 1, so they are validation numbers, not held-out ones.
- 2026-10-01 to 12-28 was version 1's final test. Version 2 is not scored, tuned or looked at there. Days from December are used live only as inputs to the recent-miss correction.

## Variants, all listed in advance
Evening (7): `nbm`; `nbm` plus one of {`ifs`}, {`pfm`}, {`gfs`,`nam`}, {`lav`}, {`icon`,`gem`,`gfsraw`}; and all. Morning (9): the same seven, `nbm` + `obs`, and all + `obs`.
Choice, separately for evening and morning: lowest ranked probability score over whole degrees in the tuning period, all cities and days, no prices involved.
Also reported, for information only: "all" with one group left out at a time.

## Validation report
Typical miss (mean absolute, degrees) and Brier score for version 1, version 2 and Kalshi's midpoint on the same contracts, 95% ranges by resampling whole days.
Then the model is refitted on all days to 2026-09-30 and frozen in `reports/weather_v2.json`.

## Live log, the only fair test
- `kalshiquant.weather_v2 run` saves version 1, version 2 and Kalshi's bid and offer for every open contract within 15 minutes after each decision time, before the result is known.
- Counts from the first full market day after freezing and starting. **Judged once, after 60 market days** with evening forecasts for at least 15 cities.
- **Primary comparison:** evening Brier score of version 2 against Kalshi's midpoint, on contracts with 0 < bid < offer < 1 and a spread up to 10 cents. Version 2 is
  "better than Kalshi" only if the lower end of the 99% range of its improvement, resampling days, is above zero.
- Secondary, 95% ranges, cannot change that answer: version 2 against version 1; the morning; typical miss.
- No changes and no early verdict in between. If a source stops, the forecast goes on without it and the row says which sources it used.

# Results, 2026-12-30

## Before any score
- Local office tables can start hours before they are issued. The first reader put about 1% of their highs on the wrong day. Found by comparing sources with each other,
  before any temperature was used; fixed, tested on a real table, and that source downloaded again.
- Station-days missing. Evening, of 4,840: `nbm` 20, `lav` 20, all others 0. Morning, of 4,280: `nbm` 40, `icon` 66, `gem` 52, `nam` 29, all others 0.
  Days without `nbm` have no forecast; any other gap counts as "no difference".

## Tuning, 2026-04-01 to 06-30: all 16 variants
Score = ranked probability score, lower is better. Gain is against `nbm` alone, with a 95% range from resampling days. 1,800 station-days each.

| Variant | Evening score | Miss, degrees | Gain | Morning score | Miss, degrees | Gain |
|---|---|---|---|---|---|---|
| `nbm` | 1.444 | 2.04 | | 1.283 | 1.82 | |
| + `ifs` | 1.383 | 1.94 | +4.3% (2.6 to 5.9) | 1.236 | 1.75 | +3.7% (0.6 to 6.6) |
| + `pfm` | 1.412 | 1.99 | +2.2% (1.3 to 3.2) | 1.240 | 1.76 | +3.4% (2.2 to 4.7) |
| + `gfs`, `nam` | 1.390 | 1.96 | +3.8% (2.8 to 4.8) | 1.228 | 1.73 | +4.3% (3.4 to 5.4) |
| + `lav` | 1.308 | 1.82 | +9.5% (7.4 to 11.7) | 1.129 | 1.60 | +12.0% (9.7 to 14.1) |
| + `icon`, `gem`, `gfsraw` | 1.373 | 1.93 | +4.9% (2.1 to 7.6) | 1.192 | 1.68 | +7.1% (3.6 to 10.6) |
| all | **1.233** | 1.73 | +14.6% (12.1 to 17.1) | 1.063 | 1.49 | +17.2% (13.7 to 20.6) |
| + `obs` | | | | 1.204 | 1.70 | +6.2% (4.2 to 8.3) |
| all + `obs` | | | | **1.009** | 1.42 | +21.4% (18.0 to 24.7) |

Chosen by the rule: **all** in the evening, **all + `obs`** in the morning.

Leaving one group out of the chosen variant (information only): the score gets worse by 3.9% evening and 4.7% morning without `lav`, by 1.9% and 5.7% without `ifs`,
and by 5.3% in the morning without `obs`. Without `pfm` or `gfs` + `nam` it changes by 0.5% or less, so they add almost nothing once the others are in. The three older global models
add 0.6% in the evening and make the morning 0.8% worse. The plan did not list that smaller variant, so it was not chosen.

## Validation, 2026-07-01 to 09-30, on the contracts version 1 was validated on (seen before, so not a held-out test)
| | Evening: 1,708 contracts, 310 events, 31 days | Morning: 1,355 contracts, 300 events, 30 days |
|---|---|---|
| Brier score, version 1 | 0.1359 (0.1330 to 0.1389) | 0.1573 (0.1528 to 0.1621) |
| Brier score, version 2 | 0.1295 (0.1256 to 0.1335) | 0.1448 (0.1384 to 0.1514) |
| Brier score, Kalshi's midpoint | 0.1235 (0.1183 to 0.1288) | 0.1343 (0.1250 to 0.1448) |
| Version 2 against version 1 | 4.7% better (1.9 to 7.4) | 8.0% better (4.2 to 11.6) |
| **Version 2 against Kalshi** | **4.9% worse (1.6 to 8.1 worse)** | **7.8% worse (1.8 to 14.1 worse)** |
| Typical miss, version 1 to version 2 | 1.86 to 1.65 degrees | 1.68 to 1.40 degrees |

**Version 2 is clearly better than version 1 and still worse than Kalshi's price.** It closes about half of the gap in the evening and a little over half in the morning.
There is no sign of an edge.

- `kalshiquant.luck` measures bets. No betting rule was planned or scored for version 2, so there is no luck figure. The number of variants tried is 16.
- Frozen in `reports/weather_v2.json`, fitted on all days to 2026-09-30. 2026-10-01 to 12-28 was not scored, tuned on or fitted.

## A source that no longer exists, found before the live log started
A rehearsal of the logger returned no NAM guidance on any day. NOAA ended it on 2026-11-03 (Service Change Notice 26-47), after the validation period. The running model
is therefore fitted on the same days with NAM left blank. The variants, the dates and the choice were not changed, and no live row had been written.

| Validation, version 2 without NAM | Evening | Morning |
|---|---|---|
| Brier score | 0.1302 (0.1266 to 0.1338) | 0.1442 (0.1381 to 0.1505) |
| Against version 1 | 4.2% better (1.7 to 6.6) | 8.4% better (4.9 to 11.8) |
| Against Kalshi | 5.5% worse (2.1 to 9.0 worse) | 7.3% worse (1.6 to 13.4 worse) |
| Typical miss | 1.69 degrees | 1.39 degrees |

Both sets of figures are in `reports/weather_v2.json`. This is the second look at the validation period, made because the source is gone and not to pick a better score.

## Independent audit, 2026-12-30, before the live log started
The auditor recomputed every Brier score from stored data and found no input used before it was published and nothing after 2026-09-30. Fixed before the first live row:
- An outage of one site could have held the logger up for hours. Every site now has a time limit and is left alone after two failures in a row. Tests simulate each site, and both, being down.
- The last look before a decision asks again for the hourly guidance and for whatever failed the first time.
- A rehearsal then failed because past highs were downloaded at the decision. They are now fetched beforehand, and saved ones are used if that fails.
- Each row now also records the reading gap and how many days are behind each source's correction.

Known and left as they are:
- Live version 1 uses its own frozen model, fitted to 2026-12-28, while version 2 stops at 2026-09-30. That slightly favours version 1 in the secondary comparison.
- The floor from station readings was above the final high on 7 of 4,239 mornings, six times by 1 degree and once by 3, all before July.
- Without `lav` the evening score would be 0.1345 and the morning 0.1474. No other single source moves either by more than about 0.001.
