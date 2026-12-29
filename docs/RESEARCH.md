# Research summary
Leads read before building, and how they held up here.

| Lead | Claim | What we found |
|---|---|---|
| "Makers and Takers" (Bürgi, Deng, Whelan) | Cheap contracts are overpriced; makers do better than takers; the bias is shrinking | Prices were close to calibrated in our samples. Makers were not tested |
| Oracle3 benchmark report | Recalibrating price cuts Brier score 3.8% across all categories | At most about 1% in any sports type we tested, and usually none |
| Kalshi sentiment predictor | No sentiment model beat momentum | Not repeated |

Our own results are in `EXPERIMENT_LOG.md`. In short: no edge found in 29 scored market types.

## Crypto up/down formulas
| Source | Idea | Use here |
|---|---|---|
| [Kalshi help](https://help.kalshi.com/en/articles/13823838-crypto-markets) | Settles on a 60-second index average against the average before the open | Payoff in the formula |
| Black-Scholes digital option | P(up) = N(distance / remaining volatility) | Core formula, with tau - 40 s for the averaging (our derivation) |
| Corsi 2009, HAR; [Bitcoin study](https://arxiv.org/pdf/1912.05228v3.pdf) | Volatility from short, medium and long averages | Volatility forecast |
| [Quarter-hour effect](https://arxiv.org/pdf/2607.09426) and [turn-of-the-candle](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10015199/) | Returns are partly predictable around 15-minute marks | Motivated the momentum terms; the effect itself was not tested |
| [Order-book study](https://arxiv.org/html/2602.00776v1) | Order-flow imbalance predicts very short moves | Not tested; books are now being recorded |

Only search summaries were read, not the full papers. Result: the formula nearly matches Kalshi's accuracy and does not beat it.
