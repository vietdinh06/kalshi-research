# Model validation
1. Write the plan in `EXPERIMENT_LOG.md` and commit it before joining prices to outcomes.
2. Fit on the oldest games, choose on later ones, and score the newest ones once. The final scoring commands refuse a second run.
3. Compare every forecast with the Kalshi midpoint. Beating a simple average is not enough.
4. Trade at the ask with exact fees. Resample whole games for intervals.
5. A market type passes only if the lower end of its held-out return interval is above zero.
6. Check data quality on the fit period only. Record changes to the plan before scoring.

Known weaknesses: closing sportsbook lines are used as NFL features; displayed size is not in the history, so $50 fills are assumed;
players without an offensive snap have no NFL forecast.
