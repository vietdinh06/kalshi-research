# Sports desk: rules fixed on 2026-12-29, before the first live signal

Play money and public prices only. Code: `kalshiquant/sports_desk.py`. This desk replays the price-only rule from the other-sports test
(`docs/EXPERIMENT_LOG.md`, `reports/sports.json`) on live games. It adds no new idea.

**Expect losses.** The rule made 595 held-out trades and returned -2.6% (-14.0% to +9.2%). No type passed.

## Which types are covered
Decided from the fit period only (games expiring before 2026-12-08). A type is covered when both hold:
1. it has at least 100 usable fit contracts, the test's own minimum;
2. its fitted curve could ever make the test's rule bet: at some ask from 3 to 97 cents, with the narrowest normal spread (1 cent), the
   expected value after fees is above 1 cent.

Covered (9): NBA winner, spread, total; NHL assists, goals, total; Premier League winner, spread, total.

Left out because the curve can never bet, so leaving them out changes no bet: NBA points, rebounds, assists, threes; NHL winner, spread, points;
all college basketball types. Too few fit games: Premier League both-teams-to-score and Champions League winner.
College basketball therefore has no signals on this desk.

The choice was not made on held-out results: the covered types include the worst in the test (NHL total -33.7%, Premier League spread -15.9%).
But the held-out table had already been seen when this rule was written, so it is not a blind choice.

## Forecast
- Chance = logistic recalibration of the Kalshi midpoint in log-odds, one intercept and slope per type, exactly as in the test.
- Coefficients are in `reports/sports_frozen.json`, fitted on 2026-12-29 from games expiring before 2026-12-08. The later games were not added,
  so live forecasts use the same numbers the test scored. The file is never overwritten by the code.

## Timing
- Start = the earliest listed expiry over the game's contracts, minus 3 hours. The winner market plus the covered types are read. In the test data
  that gave the same start as reading every type, in all 738 NBA, NHL and Premier League games. The winner market alone was wrong once.
- Decision time is one hour before that start, as in the test. Signals are offered for the 10 minutes after it, so a call every 5 minutes cannot miss it.
- No signal if the winner market is missing or not active, if the start falls on another US Eastern date than the one in the ticker, or once the game
  has started. The start is worked out again from the fresh quotes.

## Contracts and quotes
- Same sample as the test: at most 4 spread and 4 total contracts per game and 1 per player and stat, by ticker hash, among contracts opened
  before the decision time.
- Same quote limits: bid above 0, offer below $1, spread at most 10 cents. Anything else gives no row.

## For the account that bets these rows
- The test's rule: buy at the offer when expected value after fees is above 1 cent (`edge` in the output), price 3 to 97 cents, one bet per `group`
  (game and type, or player and stat), largest expected value first. `event` is the game.
- The test staked a flat $50. Any other stake or cut-off makes the live result a different experiment.

## Known differences from the test
- The test read the last hourly quote at or before the decision time, so up to an hour older. Live quotes are taken 60 to 50 minutes before the start.
- The test dropped games whose winner settled too early for the assumed start. That cannot be known in advance.
- Test expiry times were read after the games. If Kalshi changes them during a game, live start times could differ. Not checked yet.

## Expected volume
The same rule made 595 bets in the 21-day test, about 28 a day (3 to 53 on days with bets), over about 13 games a day. The Premier League curves
rest on only about 40 fit games, move the price the most (up to 14 cents in a preview) and so would get the largest stakes under Kelly sizing.

## Rule changes
None.
