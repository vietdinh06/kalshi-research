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
