# Do prices keep moving after a news story? A test on past data

## Plan, fixed 2026-12-30 before any story was compared with any price
**Question.** When news coverage of a Kalshi event picks up and the price has just moved, does the price keep going the same way by more than the spread and fees? And does it do so more than
after an equal move with no news?

**What can be downloaded, checked first**
| Source | Finding |
|---|---|
| GDELT minute headline files (`WEB_URL` in `news.py`) | Available from 2026-07-01, about 8 files an hour, roughly 2 MB an hour. Each file carries the time it was published, 2 to 3 minutes after the minute in its name |
| GDELT article list (`gdeltv3/gal`) | Same idea, larger, back to at least October 2024. Not used here; a fallback for more history |
| Kalshi hourly and minute candles | Bid and ask are present for settled markets, old and recent, up to 4,900 candles a request. Candles in which nothing changed are left out |

**Markets.** Every series in Politics, Elections, Economics, Entertainment, and Science and Technology with at least 1,000 contracts ever traded, whether settled or still open, so that the choice
does not depend on how a market ended. Left out: series about sports, crypto or weather, and gasoline prices (used in the economics test).

**Periods, by entry time (UTC).** Warm-up 2026-07-01 to 07-03 (word frequencies and usual story counts only). Choosing 2026-07-04 to 08-30. Final 2026-09-01 to 12-15, scored once after an audit.
Every choosing-period position is closed by 08-31 24:00, so no price from the final period is used.

**When a story is known.** At the publication time of the GDELT file that lists it, never the article's own time. The program acts at the next whole minute at least 60 seconds later.

**Matching, by fixed rules without looking at prices.** English headlines only, old and index pages dropped as in `news.py`. Words are weighted by rarity in the warm-up headlines; a word is rare if fewer than
one headline in 300 has it. An event's title words are those shared by the titles of all its contracts, without general words such as "win" or "before". A headline matches an event if it holds
(a) at least two title words, one of them rare, with at least 80% of the title's weight, a weight of at least 11, and every name in the title (words written with a capital), or
(b) at least 40% of the title's weight and the rare name of one of its contracts. These limits were tightened twice on 2026-12-30 after reading matches from one warm-up day (2026-07-03), before any price was used.
The first version (60% and 30%) matched about half its headlines to a related but wrong subject. A last correction on 2026-12-30, also before any price: a party name alone no longer counts as a contract's name, because every Senate story matched every state's race. About 6 in 10 of 45 random matches are on the right subject (read by the agent that wrote the rules).

**Single primary rule.** At each GDELT publication, for each event:
1. **News:** matching headlines in the last 60 minutes number at least one, and at least three times the event's hourly average over the 72 hours before.
2. **Move:** a contract's midpoint changed by at least 3 cents in the 60 minutes up to the decision. If several did, take the largest move among those with a usable quote.
3. **Quote, one minute later:** spread at most 5 cents, the side bought costs 5 to 95 cents, open interest at least 1,000 contracts.
4. **Trade:** buy the side that rose, at the offer at the end of the next minute. Sell at that side's bid 24 hours later, or take the settlement if the market closes first. An empty bid counts as zero.
5. At most one trade per event in 24 hours.

**Fees.** Taker fee both ways for 100 contracts, rounded up to a cent, using each series' multiplier at that time from Kalshi's list of fee changes. No fee at settlement.

**No-news comparison.** The same steps 2 to 5, at the same clock times and in the same markets, where no headline matched in the last 6 hours.
To keep the download small, these come from a fixed random tenth of all event-days, chosen by a hash of the event's name and the date (decided before any price was compared). Trades are compared within groups of similar move (3-5, 5-10,
over 10 cents), price paid (under 20, 20-80, over 80 cents) and spread (up to 2, over 2 cents), weighted to the mix of news trades.

**Measures.** Profit after fees over cost, and cents per contract. Ranges resample whole series, which also joins the many events of one series; resampling by event and by day is reported too, and the widest range counts.

**Variants, four in all.** Primary; exit after 4 hours; moves of at least 5 cents; and betting against the move. Only the primary can pass. Luck is counted for four.
`kalshiquant.luck` assumes positions are held to the end, so it overstates luck for a one-day exit. A second figure flips the direction of each series' later price change at random.

**Minimum sample.** 150 news trades in 50 series. Fewer: inconclusive, whatever the result.

**Pass, on the final period only, all of these:** lower end of the 99% range of the return above zero; lower end of the 95% range of news minus no-news above zero; luck below 5% after four variants;
a positive choosing period; agreement of the results-auditor. Then a live forward test. If the choosing period loses money after fees, the final run can only confirm that.

**Known weak points.** The size shown at the quote is unknown, so 100 contracts may not fill. GDELT runs behind the news itself. Word matching makes mistakes, which weakens a true effect. Unmatched news makes the
comparison group partly a news group. An event named in thousands of headlines rarely counts as having more than usual.

## Corrections, 2026-12-31, after an independent audit of the code and before any result was seen
The text above is unchanged. Where the two differ, this section counts. No return had been computed for any period. The matching limits, thresholds, holding times and variants are the same.

1. **Missing quotes.** A missing offer had been read as $1.00 and a missing bid as $0, which made moves out of nothing. A trade now needs a real bid and a real offer an hour before, at the decision and at the fill.
   If one side is missing at the exit, the bid is also used as the middle price. The sale still gets the real bid, and an empty bid is zero.
2. **Completeness.** Scoring stops if any day of headlines, any part of the candles, or any needed job is missing.
3. **Job lists.** Each download keeps its job list and a hash of it. Parts from another list are refused. Newly needed prices go to a folder of their own, and nothing downloaded is replaced.
4. **Contracts that did not exist yet.** A match counts only if it also holds with the contracts open when the headline was published. This removed 36,701 of 202,950 matches in the choosing period (18%).
   The earlier headlines of a new event therefore no longer count towards its usual coverage.
5. **No news** means no matching headline in the last 6 hours, repeats included. Repeats are left out only when counting a burst and the usual number.
   Headlines from before the event had an open contract do not count, here or anywhere else (point 11).
6. **Final run.** Entries on 1 September to 15 December, prices to 17 December 00:00 UTC. Headlines from 28 August are matched again against the final period's contracts, because the usual count looks back 73 hours.
   The run needs a hash of the audited code and plan, checks completeness first, and is scored once.
7. **Luck.** Both must be below 5%: how often the best of the four variants, each with randomly flipped directions, does as well as the primary really did; and `kalshiquant.luck` on the primary's trades with four tries.
8. **Range.** "The widest range" becomes the lowest low end of the series, event and day ranges, for the return and for news minus no news.
9. **Made explicit.** The limit of one trade per event in 24 hours is separate for news and no news, so one event can have one of each. News trades with no similar no-news trade are left out of news minus no news,
   and their share is reported. The fill uses the same quote that accepted the trade, so a quote that vanished in between is not modelled. 17 events in the choosing period whose contracts share no usable title word can never match a headline and are left out of both sides;
   the same test is applied to the final period.
10. **Events no headline can match, extended (2026-12-31, before any result).** Under the fixed limits another 214 events in the choosing period can never match a headline, such as Senate control 2026 or the ADP jobs report.
    All 231 of 4,682 are now left out of both news and no news, decided from titles and contract names alone. The final period uses the same test on its own contracts. This replaces the count of 17 in point 9.
11. **What point 4 removed (2026-12-31, headlines only; reason corrected the same day).** 1,347 matches needed the name of a contract listed later, and 130 (4 events) fitted the title words only after a later contract
    with a shorter title was listed. Those would have used something not known at the time. The other 35,224 came before any contract of the event was open. They are known at the decision, so leaving them out is a simplification
    and not a look-ahead fix. Side effect in the choosing period: about 2,900 extra burst flags (1.0% of all) and about 2,000 quiet flags although a headline had matched before the event opened. The audited job list depends on this rule.
    It is now fixed and will not be changed after results are seen.
12. **Empty answers.** A needed contract or job that returned no candles is asked for again at Kalshi's other address (live or historical). Scoring stops if an empty job had trading inside, or if more than 1% of the needed
    contracts have no hourly candles, or no minute candles, at all. Trading inside means an hourly candle with volume or, for a contract without hourly candles, that it opened and closed within the job. Both periods use this rule.
    In the choosing period 49 of 12,791 minute jobs and 4 of 24,199 contracts (hourly) stayed empty after the retry, none with trading inside by this test. For the 4, trading cannot be ruled out, because they opened before the period.
13. **Where results go.** Results of either period go to `reports/` and `docs/EXPERIMENT_LOG.md`, never into this file, because its hash is part of the approval. The final run also adds a start line and a result line to
    `reports/news_history_runs.jsonl`, and refuses to start if that record already holds a final start.
14. **Contract list.** The scan of settled events on Kalshi's live list was stopped early on 2026-12-30 and its "done" marker was written by hand. A full scan on 2026-12-31 of everything settled since 2026-11-24 (3,987,673 contracts,
    10,459 of our kind) found two that were missed: `KXUKWEALTHTAX-26DEC01-CGT`, open from 2026-08-19, and `KXKASHRUSSIA-26JUL27-JAN01`, open from 2026-10-08. Both stay out of both periods, decided before any result,
    because their headlines were never matched. The scan went by the first part of the event's name, which differs from the series for 39 of 19,410 contracts on the live list.
