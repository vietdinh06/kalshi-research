# Play-money simulation: rules fixed on 2026-12-29, before the first bet

Separate $5,000 accounts, one per trading desk. NFL and crypto came first; the other desks are described under "More desks".
Play money and public prices only: nothing here can place a real order. The limits in `kalshiquant/risk.py` do not apply here, at the user's
request. Code: `kalshiquant/sim.py` (accounts and rules) and `kalshiquant/desks.py` (the program that runs them).

**Expect losses.** Neither formula passed its held-out test. The NFL model was less accurate than the Kalshi price and its test bets
returned -4.3% (-11.0% to +2.9%). The frozen crypto rules returned +11.3% for BTC (-12.5% to +45.2%) and -11.8% for ETH, with a stricter 4-cent
cut-off than the one used here. Nothing in this simulation can turn a verdict "good".

## Every bet
- Taker only: buy YES at the lowest YES offer, or NO at 1 minus the highest YES bid. Fee: `fees.py`, exact, rounded up to a cent.
- The fill price comes from the order-book endpoint, requested for that bet. Kalshi's market list is cached for up to 15 seconds, so it is not used
  for prices. If the request fails, is over 5 seconds old, or a side of the book is empty, there is no bet.
- Never more contracts than were displayed at that one price. Whole contracts only.
- Edge = our chance - price - fee per contract. It must be there at the price the forecast saw and again at the fresh quote, on the same side.
  The final check uses the exact fee for the number of contracts bought.
  The price paid must be 3 to 97 cents.
- One bet per contract, ever. No early selling; bets are held to settlement.

## NFL
- Chance: `model` in `opportunities.json`, at most 45 minutes old. Not the Kalshi price.
- Bet when the edge is over **5 cents** and the spread is at most 10 cents, from 8 days to 5 minutes before kickoff. Kickoff is the earlier
  of our schedule and Kalshi's expected end minus 3 hours.
- Left out: chances that are missing or outside 3% to 97%, a gap to Kalshi's midpoint over **25 cents** (more likely a benched or hurt player we do
  not know about than a bargain), and a bid or offer that moved over 5 cents since the scan (news the model has not seen).
- One bet per game on the result (winner or spread), one on total points, and one per player, largest edge first.
- Looked at every 5 minutes.

## Crypto
- Chance: the frozen forecast in `crypto_live.json`. BTC "price + formula + momentum", ETH "formula alone".
- Bet when the edge is over **2 cents** (the separate forward test keeps 4) and the spread is at most 5 cents, one bet per coin per window.
- Only at the tested minutes 2, 5, 8, 11 and 13, with a forecast at most 5 seconds old and within 20 seconds of the minute mark, because the forecast
  uses the coin's price at the mark. An old forecast against a new Kalshi price invents an edge exactly when the bet has got worse.
- Left out: a bid or offer more than 1 cent away from the one stored with the forecast, and a gap to the midpoint over 20 cents.
- Every bet records the forecast's age, the age of its inputs, and the bid and offer it saw.

## Stake for NFL and crypto
Half Kelly: 0.5 x (chance - cost) / (1 - cost) x equity, where cost is price plus fee. Then the smallest of these limits:

| | one bet | one shared outcome | everything open |
|---|---|---|---|
| NFL | 2.5% of equity | 7.5% per game | 90% |
| Crypto | 3% | 5% per 15-minute window, BTC and ETH together | 90% |

- A bet under a fifth of the one-bet limit is skipped, so leftovers do not become dust.
- Stakes are a share of current equity, so a loss makes the next stake smaller and never larger. Nothing looks at past wins or losses.

## More desks: rules fixed on 2026-12-29, before any of them had bet
An account opens with its own $5,000 the first time its desk answers, whatever the other accounts have done. "Every bet" and "Bookkeeping" apply to all.

| Desk | Edge over | Widest spread | Forecast and its quote at most | Stake | One bet | One event | Everything open |
|---|---|---|---|---|---|---|---|
| Sports | 1 cent | 10 cents | 3 minutes old | flat | 2% of equity | 8% | 90% |
| Weather | 2 cents | 10 cents | 15 minutes | half Kelly | 2% | 2% | 50% |
| Crypto price levels | 4 cents | 5 cents | 10 seconds | half Kelly | 3% | 5% | 50% |
| Economics | 2 cents | 10 cents | 15 minutes | half Kelly | 4% | 8% | 60% |

- Edge cut-offs are the ones each desk's own test names. Economics pays only 5 to 95 cents, also from its test.
- For all four: the bid and offer must be within 1 cent of the ones the forecast saw, and a gap to the midpoint over 25 cents is left out.
- One bet per `group` named by the desk, or per event if it names none, largest edge first. No bet after the event starts.
- **Sports is flat, not Kelly.** Its Premier League curves rest on about 40 games and show the largest edges, so Kelly would put the most money on the
  weakest evidence. A flat share also keeps the return comparable with its test, which staked the same amount on every bet.
- Weather has a low total because one front can move many cities at once. Crypto levels has one because BTC, ETH and neighbouring hours move together.

## Forecast logs
Every usable forecast goes to `data/live/desk_<name>.jsonl` before its outcome, bet or not, once per ticker and `forecast_ts`. A forecast whose chance and prices
moved less than half a cent since the last logged one is skipped for up to 6 hours, except for contracts with an open bet. A log stops at 100 MB,
or when the disk has under 20 GB free. NFL rows use the re-quote closest to the scan, within 5 minutes, because the scan does not save when it read each price.
NFL and crypto bets do not use these rows; they follow the rules above, unchanged.

## Bookkeeping
- `data/sim/<account>.jsonl` is append-only and holds starts, rules, bets, settlements, busts and chart points. Each line is saved to disk before it counts.
  A restart replays it. Duplicate bets and settlements are ignored.
- Open bets are valued at the current bid for their side. If the whole book is empty (closed or paused) the last value stands. If the quote request fails,
  no chart point is added.
- Settlement uses Kalshi's `settlement_value_dollars` once a market is finalized, including 50 cents for a tie and any other partial value. A market
  marked void without a value returns the price and fee; that is our assumption, not a published Kalshi rule.
- Under $50 of equity: a bust is recorded, and play money is added to bring equity back to $5,000. `pnl` is equity minus all play money ever put in, so
  a restart never hides a loss. Bets still open carry over.
- Chart: one point a minute for crypto, one every 5 minutes for NFL. The website copy keeps 6 hours in full, 15-minute points for 7 days, hourly for 30 days,
  then 6-hourly. Busts are always kept and the worst drop is computed from every point. No backtest results are ever added.

## Known limits
- Displayed size is assumed to be ours; real orders would sometimes lose the race, and big stakes would move later prices.
- Same-game and same-window bets share an outcome, so judge results by games and windows, not by the number of bets.

## Rule changes
None. Every change is listed here with its time, and `sim.py` also writes the new rules to both logs. Old results stay.
