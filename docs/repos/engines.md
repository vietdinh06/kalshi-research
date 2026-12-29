# Trading engines and tools: what is worth taking, 2026-12-29

Seven repositories from the "20 GitHub repos" post, plus a second look at two already audited. Read at pinned commits in a scratch folder.
Nothing was installed, imported, built or run from them, and no model file was loaded. Files over 2 MB were left out of the fetch.

**Bottom line:** none should become a dependency. Their useful part is how they test and simulate. Nothing here shows a profitable Kalshi strategy.

## Repositories
All names resolved under the owner given, and none is marked as a fork. The post's cut-off links were matched by owner and name.

| Repository | Commit | License | What it does | Kalshi | Decision |
|---|---|---|---|---|---|
| krakenfx/kraken-cli | 981418e | MIT | Command line and agent server for Kraken; live and paper trading, sealed experiments | No | Ideas only |
| ccxt/ccxt | d1b2999 | MIT | One client for many exchanges | Yes: event contracts, and perpetuals separately | Not used |
| nautechsystems/nautilus_trader | 5972a42 | LGPL-3.0 | Event-driven engine for backtest, paper and live | Yes: event contracts, data and orders | Best source of ideas |
| freqtrade/freqtrade | e1d0631 | GPL-3.0 | Crypto bot with backtests and bias checks | No | Ideas only, never copy code |
| hummingbot/hummingbot | 3351ada | Apache-2.0 | Market-making and arbitrage bots | Perpetuals only | Not used |
| alpacahq/alpaca-mcp-server | 9daa38c | MIT | Lets an AI agent trade stocks and options at Alpaca | No | Not used |
| jesse-ai/jesse | f7c5c46 | MIT | Crypto backtester with significance and Monte Carlo tools | No | Ideas only |
| YichengYang-Ethan/oracle3-prediction-market-agent | 0f207b3 | Apache-2.0 | Prediction-market agent, fee math, calibration study | Yes, with orders | Ideas only |
| 51bodila/quant-trading-math | 19e5237 | MIT | Textbook formulas and a strategy checker | No | One formula is relevant |

**License position:** reimplement from the idea in every case. GPL (freqtrade) and LGPL (Nautilus) code must not be pasted here.

## Risks
| Repository | Gitleaks hits | Known vulnerabilities (OSV) | Read by hand |
|---|---|---|---|
| kraken-cli | 7 | 12 in 6 packages | Can trade and withdraw with a key. Creates a persistent install ID and sends it, with the name of the calling agent, to Kraken. Installer pipes a release script to a shell |
| ccxt | not scanned (596 MB) | not scanned | Can place orders. The npm package has a post-install script; only its start was read |
| nautilus_trader | 2 | 0 shown; its own config hides 8 entries | Places Kalshi orders when given a key. Its execution example has `DRY_RUN` off, on the demo exchange |
| freqtrade | 11 | 119 in 7 packages | Live orders with keys. Uses pickle or joblib files |
| hummingbot | 130, of which 121 in tests | no result: no package file recognised | Live orders with keys. Kalshi connector is production only. Compiles code at install |
| alpaca-mcp-server | 19, all in API description files | 76 in 14 packages | Paper by default; one environment variable switches to live |
| jesse | 11, of which 10 in tests | 26 in 6 packages | Live-license and usage checks contact `api1.jesse.trade` |
| oracle3 | 0 | 412 in 24 packages | Handles exchange and Solana keys, includes a live-trading agent skill |
| quant-trading-math | 0 | no result: no package file recognised | Nothing notable found |

- The one private-key hit (hummingbot, `lambdaplex_auth.py`) is code that formats a user's key, not a leaked key. The other hits were not
  individually confirmed.
- Bandit and Semgrep were not run. No sign of malware was found, but these are large and were read in part. **Clean scans prove nothing.**

## How the good engines do it, against ours
| Question | Best example | Ours today |
|---|---|---|
| Resting-order fills | Nautilus: join behind the displayed size; matching trades reduce it; only volume beyond it fills you; new size never pushes you back | Not built. We only take offers, which is the honest default |
| Same code in test and live | Nautilus runs one matching engine for backtest and paper | Partly. `crypto_live.py` reuses `features` and `design`, but the betting rule is written separately in `crypto.py`, `crypto_live.py` and `sim.py` |
| Look-ahead | freqtrade: rerun with the data cut at each trade and compare every column | Careful by design, no general automatic check |
| Luck or skill | Jesse: block bootstrap with a p-value. quant-trading-math: adjusts for the number of tries | Good intervals over games or 6-hour blocks. No adjustment inside a report for picking the best of 12 variants, though the untouched final test covers most of that risk |
| Feed failure | freqtrade refuses old candles. Nautilus withholds a book after a missed message until a fresh snapshot | Good on age limits and missing minutes. No check that a fresh price is a sane one |

Traps in these repositories:
- **Hummingbot's paper trading** fills the whole order once a trade goes through its price, whatever the size of that trade.
- **Oracle3's paper trader** has no queue model (its own comment says so) and fills a random share of the book.
- **Jesse's trade shuffling** reorders the same trades. That tests the drawdown path, not skill: with fixed stakes the total profit cannot change.
- **Nautilus's rule is still a guess** with our data. When displayed size falls it assumes you moved up, which can be too kind.

## Checks run on our own data (nothing in the project was changed)
- **Look-ahead, crypto features:** at 25 random times per coin before the validation date, the features were rebuilt with all later data removed.
  Every model input was unchanged for BTC and ETH. The training target `fwd`, which is meant to look ahead, changed all 50 times, so the check works.
- **Order-book recording, first hour:** snapshots arrive every 3.0 seconds (95% within 3.6). Between two snapshots the best YES bid moved 83% of the
  time in BTC 15-minute markets and 82% in ETH. The old best level was still on display only 53% to 54% of the time.
  **So the recording cannot give an exact queue position.** It can only give a best and worst case.
- **Public trades:** Kalshi's documentation lists price, size, time, taker side and `is_block_trade`. Block trades are included by default and must be
  removed. The live endpoint was not called.

## Ideas worth building, in order
### 1. Resting-order simulator with a worst and a best case
- **Changes:** a new module for the January test, using our books plus public trades. *Worst case:* filled only when a trade goes through our price.
  *Best case:* the Nautilus queue rule. Join at the next snapshot after a delay, cap by traded size, drop block trades, look up maker fees by series.
- **Why:** makers may do better, but a simulator that fills too easily would invent that edge. Fills also come more often when the price is moving against us.
- **Effort:** large, the biggest item here (new module, trade download, tests). **License:** reimplement; LGPL source.
- **Test:** hand-made books with known answers; worst-case fills must be a subset of best-case fills; report the price move after each fill.
  Write in the plan that only the worst case can pass.

### 2. Luck test that counts every variant tried
- **Changes:** a shared function beside `boot`. Assume Kalshi's price is right, draw outcomes from it many times, rerun the whole choice of
  variant, and report how often luck alone matches our best result.
- **Why:** our crypto validation tried 12 variants per coin. ETH's best showed +9.5%, then lost 11.8% in the final test.
- **Effort:** medium for crypto, larger for NFL, where contracts in a game must be drawn together. **License:** own code, standard statistics.
- **Test:** pure noise should pass about 5% of the time at the 5% level; a planted edge should be found. Use on new research only, never to reopen a finished test.

### 3. Automatic look-ahead check for every market
- **Changes:** a test that rebuilds features with the future removed and fails on any difference. The check above is a working prototype.
- **Why:** weather, economics and crypto levels are being added in parallel, and this mistake creates the most convincing false edges.
- **Effort:** small, plus a little per market. **License:** reimplement; GPL source.
- **Test:** add a column that peeks one minute ahead and confirm the check catches it. It cannot catch wrong timestamps in the source data.

### 4. Replay live forecasts through the backtest
- **Changes:** a daily job that recomputes yesterday's logged crypto forecasts with the backtest code and compares chance, side, price and size.
  Later, one shared betting-rule function.
- **Why:** if the two disagree, the backtest says nothing about the live results.
- **Effort:** medium. **License:** own code.
- **Test:** forecasts should match closely, with every difference explained. Change one input and confirm the job reports it.

### 5. Check that a fresh price is also a sane one
- **Changes:** compare Coinbase with Kraken and Bitstamp, which we already record, and skip a forecast when they disagree by more than a limit
  fixed in advance. Keep a visible list of gaps for every feed.
- **Why:** a 128-minute Coinbase gap already damaged one test. Age checks miss a feed that keeps sending a wrong price.
- **Effort:** medium. **License:** own code.
- **Test:** replay with frozen, missing and shifted prices; no bet may result. This would change the frozen crypto forward test, so only log the
  warning there and apply the skip to new rules.

### 6. Split every accuracy result by spread
- **Changes:** reports show accuracy for spreads up to 5 cents, 5 to 20, and over 20, next to a simple recalibration of the price.
- **Why:** Oracle3's own forward test claims 5.8% better accuracy than the market. On Kalshi that was 2.7%, and all of it came from spreads over
  20 cents. At 5 cents or less its model was 0.5% worse. A wide spread makes the midpoint a poor price, not a beatable one.
- **Effort:** small. **License:** own code. These are Oracle3's figures; we did not reproduce them.
- **Test:** rerun on existing validation data only and confirm the groups add up to the published total.

### 7. Seal each test plan
- **Changes:** store a hash of the plan, rule and data files before scoring, and refuse to score if any changed. Idea from kraken-cli.
- **Why:** makes "decided in advance" checkable. Our plans are text, and the lock only stops a second run.
- **Effort:** small. **License:** reimplement.
- **Test:** edit one character of a sealed plan and confirm scoring stops.

## Not worth it for us
- **Adopting any engine:** a large dependency with order-placing code, which this project forbids, for a job our small code already does.
- **ccxt or a Kalshi adapter:** our read-only client covers public data. Kalshi's live stream needs a login even for public prices.
- **Alpaca, Kraken trading, Hummingbot bots:** other markets, or strategies that need live orders.
- **Oracle3's model:** no gain where spreads are tight enough to trade. Its arbitrage checks overlap with our `consistency.py`. By its fee math, a
  two-contract gap at mid prices needs more than about 3.5 cents to survive Kalshi fees.
- **Trade shuffling as proof of skill, and Sharpe-ratio scores:** poor fits for bets that settle at 0 or 1 dollar.
- **Freqtrade's loss-streak pauses:** the main account already stops at a 10% drop, and the user asked for no guardrails on the play-money accounts.
