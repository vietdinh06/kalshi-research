# AI trading agents: repository review, 2026-12-29

Nine repositories from the "20 GitHub repos" post. **None of them shows that it makes money on prediction markets, and Kronos is the only one where we found a published profit test that includes trading costs.**
None is used here. The useful parts are bookkeeping and testing habits, which we can write ourselves.

**How this was done:** one pinned commit each, shallow, with hooks, submodules, LFS files and symlinks off. Nothing was installed, imported or run, and no
model file was downloaded. Gitleaks and OSV-Scanner ran on all nine. Bandit and Semgrep did not. The large repositories (LangAlpha, Vibe-Trading, trading skills,
edgartools) were only read in part, mainly their security, prediction-market and testing code. **A clean scan is not proof of safety.**

## Names
All links in the post were cut off. Each was matched to a repository under the named owner, and none is a fork.
- `anthropics/fin...` is `anthropics/financial-services`, the only public repository of that owner whose name starts with "fin".
- `51bodila/CLAUD...` is `51bodila/CLAUDE.md-for-Opus-Sonnet-5.6`, the only one of that owner starting with "CLAUD". The post's author is also its owner.

## Summary
| Repository | Commit | License | What it does | Evidence of profit |
|---|---|---|---|---|
| anthropics/financial-services | 18162e3 | Apache-2.0 | Prompts, skills and paid-data connectors for bankers and analysts | None, and none claimed |
| TauricResearch/TradingAgents | d25ed95 | Apache-2.0 | Terminal research assistant with specialist agents | Paper only: 3 months, 3 stocks in the results table |
| ginlix-ai/LangAlpha | 70fa9fa | Apache-2.0 | Web app where agents research and can trade a brokerage account | None found |
| HKUDS/Vibe-Trading | d2fcc5e (0.1.21) | MIT | Plain-language backtests, paper trading, many live broker connectors | None found; it has good testing tools |
| virattt/ai-hedge-fund | 4b9a91e | MIT | AI "investors" give views, ordinary code sizes paper trades | None; says it is educational |
| 51bodila/CLAUDE.md-for-Opus-Sonnet-5.6 | 499129b | MIT | A short rules file and 15 prompts | Not about trading |
| tradermonty/claude-trading-skills | bb99b25 | MIT | Skills for stock screening, journaling and checking backtests | None; says it is not a promise of profit |
| shiyu-coder/Kronos | 67b630e | MIT | Model that forecasts price candles | Authors' own test on Chinese stocks, with costs |
| dgunning/edgartools | 5f58b38 | MIT | Reads SEC company filings | Not a trading system |

## Scans
Gitleaks counts are possible secrets. OSV counts are distinct known-vulnerability IDs in listed dependencies, not flaws shown to be reachable.

| Repository | Gitleaks | OSV |
|---|---|---|
| financial-services | 0 | 4 in 2 packages |
| TradingAgents | 0 | 1 in 1 package |
| LangAlpha | 57, of which 52 in tests | 489 in 78 packages |
| Vibe-Trading | 20, all but one in tests | 23 in 13 packages |
| ai-hedge-fund | 2, one in a test. The other is the wallet module and looks like a constant name | 134 in 13 packages |
| CLAUDE.md rules | 0 | Nothing to scan |
| claude-trading-skills | 388, of which 370 in a stored scanner baseline | 97 in 5 packages |
| Kronos | 0 | 115 in 5 packages |
| edgartools | 13, in docs and scripts | No result: no lock file it could read |

Hits were sorted by file and rule. They were not all opened one by one. For edgartools, the `tests`, `data` and `docs` folders were not downloaded.

## Security advisories
### Vibe-Trading: the published ones look fixed in this commit
Seven CVEs were found. Three (CVE-2026-114106, -114107, -114108) were fixed in 0.1.7 and four (CVE-2026-58169, -58170, -58171, -58173) in 0.1.10. This copy is 0.1.21.
They allowed remote commands without a login, commands planted in web pages or documents, and reading or writing files outside the allowed folders.

Read in the code, not tested:
- Requests from other machines need a key, and a configured key applies to local requests too.
- Unexpected host names are refused, which stops a web page from reaching the local server (DNS rebinding).
- Trading-permission IDs must match a strict pattern. Run IDs cannot contain a path.
- File reads are limited to allowed folders. Shell tools are off by default in the MCP server.

Not checked: every route, whether the memory tool restricts its `kind` value everywhere, and the outgoing web filter in full.
Remaining risk is still high: it has live connectors for about 20 brokers and exchanges, runs generated Python with network access, and runs user-set hook commands through a shell with the full environment.

### LangAlpha: one fixed only in the main branch, one not shown to be fixed
- **CVE-2026-109441** (one user's sandbox could reach another's): fixed on 2026-12-12 in commit `f74625a0` by a separate network. The newest server release
  found, `v2026.09.07`, is older than the fix, so **anyone on that release still has the flaw**. The README says sandboxes can still reach the host and private addresses unless its firewall is set up.
- **CVE-2026-109440** (text on a web page can make the agent run commands and leak stored secrets): the public record names no fix. In this commit the secrets are
  still a file inside the sandbox. A filter blocks code that names that file, but it covers only `ExecuteCode`, not `Bash`, and it only looks for fixed words. **Treat it as open.**

GitHub lists no advisories for LangAlpha, TradingAgents, ai-hedge-fund or edgartools. That is not evidence that they have no flaws.

## Each repository
### anthropics/financial-services
- **Does:** ten workflow agents (pitch decks, company models, account checks). It says it makes no recommendations and places no trades.
- **Risks:** connectors send data to outside vendors (FactSet, Moody's, PitchBook and others), mostly paid. Its hook files are empty.
- **Fits us:** separate the agent that reads untrusted documents from the only one that can write. Our file-ownership table already does much of this.

### TauricResearch/TradingAgents
- **Does:** the current version is a rewrite from November 2026 (1.0.x) and a research tool. The bull-against-bear debate the post describes comes from the 2024 paper and an older design.
- **Evidence:** the paper tested 1 January to 29 March 2024 on large technology stocks. We found no mention of trading costs, or of the chance that the AI had already seen that period in
  training. A later study, FINSABER, tested other AI strategies over 2004 to 2024 and found that buy and hold did better and no significant skill. It did not rerun TradingAgents.
- **Risks:** the suggested install pipes a web script into a shell, though the script checks a hash. The program can update itself. It needs AI provider keys.
- **Fits us:** it shows Polymarket odds as "the crowd's priced odds, not a forecast", counts the markets it had to drop, and marks every figure with its source.

### ginlix-ai/LangAlpha
- **Does:** a large web app. Real orders take a separate approved path that scripts cannot use, which is a sound design.
- **Risks:** see the advisories. Its API listens on every network interface by default. Broker logins are stored on the server.
- **Fits us:** little. Its Kalshi data comes through a paid reseller (blockrun.ai, about $0.0085 a call) for prices we already get free from Kalshi.

### HKUDS/Vibe-Trading
- **Does:** a very wide toolset. Its prediction-market tool only reads Polymarket and cannot trade.
- **Evidence:** the README describes out-of-sample tests, fees and a final holdout as features. No audited profit was found. The technical report's abstract gives no returns; the full report was not read.
- **Fits us:** it keeps "trading has ended" apart from "the result is known", and never calls a 99-cent price a win. Our simulator already waits for Kalshi's final result.

### virattt/ai-hedge-fund
- **Does:** AI personas such as "Warren Buffett" rate stocks. Its rule is that the AI never touches the trade: ordinary code sizes and records it.
- **Evidence:** none. Its overfitting checks are an empty placeholder marked "planned".
- **Risks:** it can take a crypto wallet's private key to pay for data. Keys are saved in a file in the home folder.
- **Fits us:** two good ideas. Each forecaster is graded at the horizon it declared, with counts, open calls and missing calls shown. And each ledger record carries the hash of the one before, so later edits show.

### 51bodila/CLAUDE.md-for-Opus-Sonnet-5.6
- **Does:** general working rules, not trading.
- **Risks:** its optional updater adds a start-up hook to the user's global Claude settings and, in `auto` mode, can install new skills from the internet without asking. Do not install it.
- **Fits us:** nothing new. Our `CLAUDE.md` already covers honest reporting and scope.

### tradermonty/claude-trading-skills
- **Does:** mostly stock screens. The newer research skills are the best material in this group: a backtest auditor, a journal of every attempt, and a planner for forward tests.
- **Risks:** many scripts call paid data services with keys. It ships scheduled jobs for macOS. Skills are instructions to an AI, so importing them would hand over some control.
- **Fits us:** plan the length of a forward test before it starts, and count every variant ever tried.

### shiyu-coder/Kronos
- **Does:** forecasts candles from past candles. Last changed in April 2026.
- **Evidence:** training data ends June 2024 and tests start July 2024, which is a fair split. The profit test is on Chinese stocks held at least 5 days, at 0.15% cost per trade.
  The rank correlation shown for the small model is about 0.025, which is weak. We found no 15-minute crypto result and no independent check.
- **Warning:** one contributed "historical backtest" example uses **random numbers** in place of the model's forecast. Its results say nothing about Kronos.
- **Risks:** its web page runs in debug mode, open to the whole network and to any website, which could let others run code. Its data files are pickles. Model weights were not reviewed.
- **Fits us:** not now. See below.

### dgunning/edgartools
- **Does:** a well-kept reader for SEC filings. It sends a contact email with each request, as the SEC requires.
- **Fits us:** only if we take on company-event markets. The SEC's own free data would be enough for a first test.

## Ideas worth building, in order
These avoid repeating [engines.md](engines.md), which covers luck tests, sealed plans and look-ahead checks. All are to be written from scratch, so no license duties arise.

### 1. One scorecard for every desk
- **Changes:** save every forecast a desk makes, not only its bets. After settlement, compare its error with Kalshi's midpoint on the same contracts at the same moment. Show counts, open and skipped forecasts, and a range.
- **Why:** profit is mostly luck for a long time. This shows sooner whether a desk knows anything the market does not. Only the crypto forward test has this today.
- **Effort:** medium. **Source:** idea from ai-hedge-fund (MIT); reimplement.
- **Test:** feed it the market's own price, which must score exactly zero advantage; a planted better forecast must win. Treat contracts sharing one event as one sample.

### 2. Say how many bets a test needs before it starts
- **Changes:** a small calculator, and a line on each desk such as "120 of about 2,500 bets needed".
- **Why:** with bets near 50 cents, one bet's return varies by about 100%. Finding a true 5% return then takes about **2,500 independent bets** (80% power, one-sided 5% test).
  **Our crypto forward test stops at 1,000, which can reliably find only about 8% to 9% or more.** A smaller real edge would probably look unproven. Do not change that test now; read its result with this in mind.
- **Effort:** small. **Source:** idea from claude-trading-skills (MIT); reimplement.
- **Test:** simulate no edge and a known edge, and check the false-alarm and detection rates.

### 3. Did the price move our way after the bet?
- **Changes:** for each play-money bet, store the midpoint at fixed later times and just before close, and report the average move after the spread and fee. Never use it to choose bets.
- **Why:** price moves are less noisy than win or lose, so bad entries show up earlier. It also separates a bad forecast from bad luck and from costs.
- **Effort:** small to medium. The recorder may already hold the prices. **Source:** own version of the after-trade reviews in claude-trading-skills.
- **Test:** random entries should show no gain before costs. Check on settled bets whether it predicts profit at all. If not, drop it.

### 4. A list of every experiment that a program can count
- **Changes:** an append-only file beside `docs/EXPERIMENT_LOG.md`: idea, variants tried, data periods already seen, result, reason for rejection.
- **Why:** five topics are being tested in parallel, and each extra try makes a lucky pass more likely. This supplies the count the luck test in `engines.md` needs, and warns when "new" data has been used before.
- **Effort:** small. **Source:** idea from claude-trading-skills (MIT); reimplement.
- **Test:** enter a repeated idea and an already used period, and confirm both are flagged.

### 5. Polymarket as a second opinion
- **Changes:** a read-only comparison for contracts that match exactly, starting with economic releases. Show both prices, then test whether the gap predicts Kalshi's result after fees.
- **Why:** three of these projects read it for free, and it is information our formulas lack. It may well add nothing.
- **Effort:** medium to large. The hard part is matching the exact settlement rules, because small differences create false bargains. **Source:** public data, own code; check its terms first.
- **Test:** one rule fixed in advance, on data collected from then on, against Kalshi's price alone.

### 6. Make the play-money record tamper-evident
- **Changes:** each new line in `data/sim/*.jsonl` carries the hash of the line before, checked on start.
- **Why:** later edits or missing lines would show, which matters when a user relies on the chart. It does not make forecasts better, and it cannot stop someone rewriting the whole file.
- **Effort:** small, but it needs a clean starting point for the existing files. **Source:** idea from ai-hedge-fund (MIT); reimplement.
- **Test:** change, remove and swap a line, and confirm each is caught. A line cut off by a crash must still be handled.

## Not worth it for us
- **AI analysts that argue and vote:** no sound evidence of profit, a cost for every forecast, and old backtests are unreliable because the AI may already know the results. Famous-investor personas add style, not information.
- **An AI model that places or sizes bets:** hard to test and open to planted text. Ordinary code is better here.
- **Kronos:** weak published accuracy on a different task. A 15-minute Kalshi contract needs a well-calibrated chance, which our simpler formula already gives. Reconsider only as one planned
  challenger on new data, with reviewed safetensors weights.
- **Company filings, stock screens and chart patterns:** they do not concern NFL, weather or crypto contracts.
- **Installing any of the skills, rules files or connectors:** they add instructions and access we do not control, for habits we can write in a few lines.
- **"24/7 most profitable agents":** the post's claim. Nothing in these nine repositories supports it.

## Sources
[TradingAgents paper](https://arxiv.org/abs/2412.20138) · [FINSABER](https://arxiv.org/abs/2505.07078) · [Kronos paper](https://arxiv.org/abs/2508.02739) · [Vibe-Trading report](https://arxiv.org/abs/2611.24845) ·
[Vibe-Trading advisories](https://github.com/HKUDS/Vibe-Trading/security/advisories) and [CVE list](https://releasealert.dev/github/HKUDS/Vibe-Trading/cves) ·
[CVE-2026-109440](https://app.opencve.io/cve/CVE-2026-109440) · [CVE-2026-109441](https://www.vulncheck.com/advisories/langalpha-through-2026.09.07-cross-tenant-sandbox-exposure-via-shared-docker-bridge)

The papers were read through a page summarizer, and only in part for the longer ones. Check the originals before quoting a figure.
