# News on every kind of market: matching check and forward test plan

Program: `kalshiquant/news_wide.py`. Written 2026-12-30, before any story here was compared with a price.
It is separate from the injury test in `docs/experiments/news.md`, which is unchanged.

**Nothing here is a signal.** No forecast, verdict or play-money desk may read this program's output until the test below passes.

## What it does

1. Reads headlines: the feeds in `news_sources.py`, the posts in `news_posts.py` and GDELT's worldwide list. Either module can be missing or fail.
2. Links a headline to at most three open Kalshi events, busiest first. Only events with at least 20 contracts traded in a day are considered.
3. Logs bid, ask and sizes when a story is first seen, then 5, 15 and 60 minutes and 24 hours later. The price an hour before comes from Kalshi's one-minute candles.
4. Uses at most 0.3 Kalshi requests a second, including the hourly market list.

## How a headline is matched

A missed story costs little. A wrong one spoils the test. So the rules favour few, correct links.

- Markets on a number (rates, prices, indexes, counts) use a written pattern for each series.
- Markets listing names need the full name in the headline, and wording on the same topic. For example "2028" or "presidential bid" for a nominee market.
- Games need both teams, close together, with wording about a match.
- Other events need the names in the event title and the topic or most of its remaining words.
- Skipped: leagues the older reader follows, daily weather, markets of 15 minutes or less, "will they say this word" markets, and counts no headline speaks to.

The words of a post or headline are only compared with market names. They are never followed as instructions.

### Hand check, 2026-12-30

Each round used a different day of GDELT headlines that the rules had not been tuned on. The rules were then improved, so only the last round describes them.
A link counts as wrong when the headline is not about what the main linked market settles on. No prices were looked at.
At most five or six links per market series were read, so busy, easy series do not hide mistakes in the rest.

| Round | Links read | Wrong | Share wrong |
|---|---:|---:|---:|
| 1 | 106 | 19 | 18% |
| 2 | 130 | 30 | 23% |
| 3 | 123 | 22 | 18% |
| 4, final rules | 77 | 10 | 13% |

- Round 4 found 100 links in all. The 23 not read were extra links in busy series, so the share over all links is probably nearer 10%.
- With 77 links, the true share in round 4 could be anywhere from about 6% to 23%.
- **This check is not independent.** The same author wrote the rules and judged the links, and borderline cases were a matter of opinion.
- One clear bug from round 4 was fixed afterwards: "Mexico" was accepted for New Mexico. That change can only remove links. The rules are frozen from here.
- Typical remaining mistakes: local gold prices abroad, a company named for another reason, and a person linked to somebody else's arrest.
- Many true stories are missed. Between one in 190 and one in 290 new English headlines was linked in rounds 2 to 4. How many are missed was not measured.
- Posts were not in the hand check. Their full text is matched, so they may be linked more loosely.

### One real run, 2026-12-30

5,705 headlines and posts were read in one minute. 71 were linked, 33 of them repeats of the same story.
The 38 different stories by category: Economics 16, Sports 7, Elections 5, Politics 4, Science and Technology 3, Commodities 2, Crypto 1.
None was priced, as planned: on a first read nobody knows how old a story is. The price log was checked separately with real quotes, written to a temporary file.

## Forward test

### The one rule

"Move" is the change in the midpoint from 60 minutes before the story was seen to 5 minutes after.

1. Take live stories only: the source was read successfully shortly before, and the story is at most two hours old. Repeats of a story are dropped.
2. Use the busiest linked event, and the one contract chosen when the story was seen.
3. If the move is at least 3 cents either way, follow it. Yes after a rise, No after a fall.
4. Buy at the offer in the 15-minute quote. That quote is separate from the ones that measure the move, so a brief flicker in the 5-minute quote is not also the entry price.
5. Sell at the bid 24 hours after the story was seen.
6. Conditions at entry: spread of 5 cents or less, cost from 5 to 95 cents, quote at most 3 minutes late, contract due to close after the exit.
7. Size: 100 contracts, or the number shown at the offer if smaller. Taker fees are paid on both trades, rounded up to a cent.
8. At most one trade per event in seven days.

If a contract settles before the exit, its settlement value is used and no exit fee is paid. If the exit quote is late, the first later quote is used.
No trade is left out because its exit was awkward. Trades still without an exit when the test is read count as a total loss, except those less than two days old, which are left out because their day is not over.

### The one look

- When: the first time 200 trades have finished across at least 40 series, or on 2027-06-30, whichever is first.
- If fewer than 100 trades or 40 series are finished on that date, the answer is "not enough data", not a pass.
- Nobody computes a profit before then. The program shows only how many stories are logged. `python -m kalshiquant.news_wide judge` refuses to run early.
- Measure: total profit after fees divided by total cost.
- Range: 99%, from 10,000 resamples of whole series, because events in one series move together.
- Pass: the low end is above zero, and the results auditor agrees.
- Variants tried: 1. The same entries held to settlement go through `kalshiquant.luck` with `tried=1` as a side figure, because that tool assumes settlement. It cannot turn a fail into a pass.
- After the look, these trades are used up. A new idea needs new stories.

### What this can and cannot show

- If 24-hour returns vary by about 30% a trade, 200 separate trades can only detect an edge of roughly 6% or more. A smaller real edge would probably be missed.
- The move may have nothing to do with the story. The test asks whether following it pays, not whether news caused it.
- Wrong matches weaken the result towards "no edge". They do not create one.
- Only the size shown is assumed to fill. Being slower than 15 minutes is not tested.
- The matching rules must not change during the test. A change starts a new test, with the variants counted.
- The clock starts when `news_wide run` is first started, not at the date above.

### Independent audit, 2026-12-30, before the clock started

No look-ahead was found, and fair simulated prices gave no false profit (0 passes in 640 runs with costs). A second hand check of 104 links found 3 clearly wrong and 11 borderline (13% together).
The rule was not changed. These faults in the program were fixed first:

- One old story could block the hour-before price of all later ones. Each story now has its own request, and one that is too late is dropped.
- The result could be read again on a larger sample. The sample now ends at the moment the plan names, however late `judge` is run, and the answer is written once to `reports/news_wide.json`.
- A rule change would not have shown. Every story now keeps a hash of the program, and of the modules it uses. More than one version means the test cannot pass.
- Fees use the series' own rate as of the story. A change within the 24 hours is missed.
- A market that settles at a value other than yes or no is paid that value.
- A failed minute of the worldwide list no longer throws away matches already found.

Known and accepted: quotes come from Kalshi's listing, which can be some seconds old. In 819 comparisons with the order book the price differed in 2.7% and by 2 cents or more once.
Kalshi may have too few series with a 3 cent move, so "not enough data" is a real possible answer.
