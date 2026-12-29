---
name: backtest-audit
description: Audit a trading backtest in this project for leakage, overfitting and unrealistic fills. Use before accepting any reported profit.
---
Assume the profit is false until shown otherwise. Check, with evidence from the code:
1. Every feature was knowable at decision time (rolling values shifted; injury report final before kickoff; no closing sportsbook line).
2. Fit, validation and final weeks are in time order, and no game spans two of them.
3. Quotes come from candles that ended before the decision time.
4. Trades pay the ask, or one minus the bid, plus the exact fee. No midpoint fills.
5. Intervals resample whole games.
6. The number of variants tried is reported, and the final weeks were scored once.
7. Results hold without the best game and without the best week.
Return findings, their effect on the result, and PASS, FAIL or INSUFFICIENT EVIDENCE. Never change results to look better.
