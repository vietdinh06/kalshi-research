# Prices that contradict each other

## Plan, fixed 2026-12-29 before any prices were compared
Before this plan, one pass over all open events was used to read titles and rules. Prices were deleted before saving, so none were examined.
That pass had 17,637 events and 150,647 markets.

**Question:** does any combination of open markets pay more in its worst case than it costs after fees, at a size and for long enough to take?

**Data:** every open event from the public listing (combos excluded), about 90 requests per sweep at 0.5 a second, repeated for 60 to 90 minutes.
The listing only suggests candidates. All legs of a candidate are then fetched in one order-book request: at once (t0), 15 s later and 60 s later.

### Relationships
| Type | Combination | Worst case |
|---|---|---|
| Cover | Bets that together win for every possible value: YES "above 50" + NO "above 60", all ranges of a full ladder, or ranges joined to above/below markets | $1 a set |
| Pack | NO on n bets of which at most one can win: ranges that do not overlap, or any subset of an event Kalshi marks mutually exclusive | $(n-1) a set |
| Exhaustive winner | YES on both teams (NBA, NHL, NFL, college basketball and football) or on both teams and the tie market | $1 a set |

- All numeric markets on one quantity sit on one number line, across events too. So nested strikes, ranges against above/below, and
  (margin line) game winner against spread are one search for the cheapest cover and the richest pack.
- Also nested: "before date" ladders inside one event, and "top N" ranking ladders.

### What counts as proven (tier A)
- Same primary rule once the strike is removed, same secondary rule (boilerplate and team names aside), same settlement sources, same latest
  expiration. If the text mentions issuance, the same opening time too.
- `mutually_exclusive` is used for NO bundles only, never as proof that the list is complete. YES bundles need a full number line with no
  attainable gap (precision stated in the rules or market data) or the winner types above.
- "Above X at any time" and "below Y at any time" can both happen, so those texts are grouped by direction.
- S&P 500 and Nasdaq values are taken as published to 0.01. Ladders with no stated precision (daily temperatures, for example) can still form
  NO bundles, but their "buy every range" bundle is tier B.
- Everything else on the same nominal quantity is tier B: recorded, never counted. Example: protected against ordinary player props.
- Every tier A hit has its rules read by hand before it counts. If the proof fails on reading, it is excluded and the reason given.
- Known limit accepted for tier A: cancelled games settle at a "fair price" set by Kalshi. It is assumed, not proven, that those fair prices agree
  with each other.

### Costs and size
- Ask prices at displayed depth. NO ask = 1 - YES bid. Taker fee with the series multiplier, rounded up to a cent for every price level of every leg.
- Whole sets only; the number of sets is the one with the largest worst-case profit within the thinnest leg.

### Thresholds
- **Hit:** at least $1.00 worst-case profit after fees, at least 10 sets, at t0.
- **Persistent:** still a hit, same legs, in both the 15 s and the 60 s fetch.
- **Worth taking:** persistent and at least 5% a year (simple) on the cost, counting until the last leg's expected expiration.

### Primary test
For the first tier A hit in each event group, buy the same legs at the +15 s books, at most the t0 size, whatever the price then.
Score = worst-case profit after fees. **Pass** needs all of: a 99% interval for the mean above zero (resampling event groups), at least 5 independent
groups worth taking after the rules are read, and at least $50 in total from them. Fewer than 5 groups is a fail for lack of opportunities.
One missing leg would leave a real trader exposed; that risk is reported, not priced.
Tier B, near misses, recordings and results by market type are exploratory and cannot pass.
- Not searched: a range nested inside another range on the same quantity (rare).

### Amendment, 2026-12-29 12:35, after one pilot sweep
The pilot sweep (kept apart, not scored) raised 6 candidates. Reading the rules showed all were false, so the grouping was tightened and the timed scan restarted:
- "Need only be met once" can sit in the secondary rule, so a high and a low market looked like one number (Trump approval). Both rule texts are now searched.
- Unfilled "|| Candidate ||" text made two different restaurants look like the same market. Such markets are now skipped.
- The data field said "greater" while the rule said "exactly" (Starship launches). The rule's words now decide, and a conflict skips the market.
- GDP for two different quarters has the same primary rule. The secondary rule already put it in tier B.
Thresholds and the primary test did not change.
