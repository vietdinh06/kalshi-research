# News watchlist and sentiment

## Forward-test plan, fixed 2026-12-29 before any story was compared with any price
**Question.** When a story first says a player is hurt, suspended or coming back, does that team's Kalshi winner price still move afterwards by more than the cost of trading it?

**Single primary rule.** Everything else is exploratory and cannot pass.
- **Event:** a story with `live` true (its source had been read successfully in the 20 minutes before), not marked `same` as an earlier story, whose headline names exactly one tracked
  team or college and whose rule label is `injury: out`, `injury: doubtful`, `suspension` (bad) or `injury: returning`, `suspension: ended` (good). NFL, NBA, NHL and college basketball together.
  Only the first story per team, player surname in the headline and label within 48 hours counts.
- **Market:** that team's game-winner contract in its next game, if the story was seen before the start.
- **Trade on paper:** at the first logged quote after the story was seen (`after` = 0, not `late`), buy NO for bad news or YES for good news at the offer. Close 60 minutes later at the quoted bid
  (`after` = 60, not `late`). Skip it if the first spread is over 10 cents, either quote is missing or one-sided, or the game started before the exit. One contract each, exact taker fee both ways.
- **Measure:** total profit after fees divided by total cost. The 99% interval resamples whole games, because stories about one game are not independent.
- **When:** once, at the first moment 150 different games have at least one trade. No looks before that, not even at the average.
- **Pass:** the lower end of the 99% interval is above zero, and the results-auditor agrees. Otherwise news stays background information.

**Exploratory only:** FinBERT score of Bitcoin and Ethereum stories against the 15-minute and daily price contracts, player prop contracts, the 5 and 15 minute quotes, questionable and trade
labels, and changes in the average score.

**Start.** Only stories first seen after 2026-12-29 22:36 UTC count. Earlier ones were logged while the label rules were still being fixed.

**Timing.** `seen` is when this program first read the story and is the only time the test may use. `ts` is the publisher's time and is for display. Stories already out when a source is first
read, or after a gap of more than 20 minutes, are kept but have `live` false and get no quotes. Quotes more than 3 minutes late are marked `late`.

**Known weak points.** Beat writers post first on social media, so prices have probably moved before a story appears here. The web list runs 5 to 20 minutes behind. A 60-minute exit pays the
spread and two fees. Star and reserve players count the same. Failing is the likely result.

## Data
- `data/news/stories.jsonl`: every story from the feeds, plus web headlines that named something on the watchlist, as first seen. A later line with `rescore` adds a FinBERT score that was missing at the time.
- `data/news/quotes.jsonl`: `id, ticker, after, due, ts, bid, ask, status, late`. A coin story links to the live 15-minute contract and the daily contract nearest 50 cents that stays open past 75 minutes.
- Kalshi use: at most 0.3 requests a second, in batches of up to 100 contracts.

## Scoring
- **Crypto and economics:** [ProsusAI/finbert](https://huggingface.co/ProsusAI/finbert) at commit `0bc2ac10`, `model.safetensors` only, checked by SHA-256, offline after `setup`. Score = chance of
  positive minus chance of negative, on the headline alone. Positive from +0.15, negative from -0.15. **The license is CC BY-NC-SA 4.0: non-commercial use only.** Any commercial use needs another model.
- FinBERT learned from company news, not crypto headlines, and it judges tone, not the coin named. A story naming both coins gives both the same score.
- **Sports:** no sentiment model. Fixed rules label the headline. For the trend, a label counts as: out or suspension -1, doubtful -0.7, injury without details -0.6, questionable -0.4, returning +1.
  These numbers are a choice, not an estimate. Trades, weather and headlines naming two teams get no number.
- **Change:** latest period against the one before: 24 hours and at least 5 scored stories each for coins, 3 days and at least 3 for sports. It must be at least 0.20 and larger than its standard error.

## Sources, terms and robots.txt read on 2026-12-29
| Source | Finding |
|---|---|
| GDELT minute lists | Published for machine reading; GDELT asks people to use these files instead of its search API, which refused every request (HTTP 429). Its terms page could not be opened, so its terms are unconfirmed |
| Pro Football Rumors, Hoops Rumors, Pro Hockey Rumors, NFL Trade Rumors | Public feeds, allowed by robots.txt. No content terms found |
| NCAA.com | Publishes a list of RSS feeds. No automation clause found |
| NewsBTC, Bitcoinist | Allowed by robots.txt. NewsBTC: personal, non-commercial use. Bitcoinist: no clause found |
| Federal Reserve, CFTC, Ethereum Foundation | Official feeds. CFTC content is public domain. No restriction found for the other two |

Left out because their terms forbid automated reading or data collection: CoinDesk, Cointelegraph, The Block, Decrypt, Yahoo Sports, ESPN (Disney), CBS Sports (Paramount), NBC Sports,
Bitcoin Magazine, Bitcoin.com News, Finbold, BitcoinWorld, Daily Hodl, Yardbarker, Crypto Briefing (asks for its keyed API). AMBCrypto's robots.txt blocks its feed.
Left out because terms were unclear or could not be read: crypto.news, CryptoPotato, Protos, CryptoSlate, CoinGape, Cryptonews, BBC, Sportsnaut, RotoBaller, Daily Faceoff.
GDELT's list can still contain headlines and links from those sites; this program never visits them.

## Hand check of real headlines, 2026-12-29
Read by the agent that wrote the rules, so not an independent check. Headlines from GDELT, plus 50 from the feeds in the first round.

| Set | Matched to the wrong name | Wrong label |
|---|---|---|
| Round 1, used to improve the rules: 50 feed and web headlines | 0 | 6 of 41 sports (missed or wrong), 3 of 9 crypto |
| Round 2, used to improve the rules: 161 web headlines | 0 clear, 2 doubtful (a fraud and an exchange with "Bitcoin" in the name) | 5 of 124 sports, about 8 of 37 crypto |
| Round 3, earlier hours, rules unchanged since round 2: 162 web headlines | 0 | 6 of 134 sports, about 6 of 28 crypto |

- In round 3, 20 sports headlines got a label and 5 of those were wrong or too strong (25%). Most headlines correctly get none, so the rate over all headlines looks better than the labels are.
- FinBERT is wrong on roughly one crypto headline in five. It misses jokes and wordplay, likes advertisements, and reads "falls" as bad even for exchange holdings.
- About 7% of round 2 were old pages listed as new. Pages with an old year or date are now dropped; some without one still get through.
- The rules changed again after round 3 (trades, "active despite", shutting down, practice). Those last changes were tested on examples only.
