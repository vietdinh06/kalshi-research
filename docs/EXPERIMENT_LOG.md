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
