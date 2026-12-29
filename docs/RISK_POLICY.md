# Risk policy
Enforced in `kalshiquant/risk.py`, paper trading only. These are ceilings, not spending targets.

| Limit | Value |
|---|---|
| Hypothetical bankroll | $5,000 |
| New risk per day | $100 |
| Per contract / per game | $25 / $50 |
| Total open risk | $500 |
| Halt | equity 10% below its peak |
| Sizing | quarter Kelly, at most 25% of displayed size |
| Oldest usable quote | 120 seconds |

- Stakes never grow after a loss. No martingale, no chasing.
- Only market types that passed a held-out test may trade. None has.
- There is no order-placing code. Live trading needs the owner's explicit approval and a separate security review.
