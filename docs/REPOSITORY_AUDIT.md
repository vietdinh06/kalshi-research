# Repository audit, 2026-12-29

Sources were fetched at pinned commits without hooks, submodules, LFS files or symlinks, and nothing was installed or run.
Scanners: Bandit, Semgrep (security-audit, secrets), Gitleaks 8.30.1, OSV-Scanner 2.7.1, plus pattern search and reading flagged lines.
**A clean scan is not proof of safety.** No evidence of malware was found in the nine sources reviewed.

| Repository | Commit | License | Finding | Decision |
|---|---|---|---|---|
| Jon-Becker/prediction-market-analysis | 8a0beb6 | MIT | No high findings. 333 known vulnerabilities across 15 locked packages. Setup pulls a 36 GB archive from a personal host. | Reference only. Data comes straight from Kalshi. |
| nflverse/nflverse-data | 830712c | CC-BY-4.0 | No findings. Data files only. | **Data used** (parquet and CSV, not code). Attribution required. |
| damienwin/kalshi-sentiment-predictor-public | f7b6ac4 | None stated | Five pickle models, which can run code when loaded. 104 known vulnerabilities in 6 packages. | Not used. Its own result: no sentiment model beat a momentum baseline. |
| YichengYang-Ethan/oracle3-prediction-market-agent | 0f207b3 | Apache-2.0 | Handles Solana keys, loads joblib models, ships live-trading agent skills. 413 known vulnerabilities in 24 packages. | Not used. Its benchmark report was read as a lead. |
| pmxt-dev/pmxt | 4a367d8 | MIT | One `eval` that is a module-import workaround. Starts a local server process and contacts api.pmxt.dev. Secret hits are in documentation files and were not individually confirmed. 305 known vulnerabilities in 33 packages. | Not used. |
| microsoft/RD-Agent | 484776c | MIT | Runs generated code through a shell by design. Hard-coded demo key in its web UI. 1,086 known vulnerabilities in 54 packages. | Not used. |
| 51bodila/quant-trading-math | 19e5237 | MIT | No findings. | Not needed. |
| Tiffnyz/market-pulse-ai | cb4f40d | None stated | Read in full (about 26 KB). No sign of malware, Gitleaks clean, Bandit and Semgrep not run. Unpinned packages, unescaped headlines in its page, needs a NewsAPI key. Never tests its BUY/SELL signals. | Not used. Our own version of the idea is `kalshiquant/news.py`. |
| ProsusAI/finbert (model) | 0bc2ac1 | CC BY-NC-SA 4.0 (non-commercial) | Offers `model.safetensors`, which holds only numbers, next to pickle files, which can run code. | Safetensors file only, at this commit, in a separate environment. |
| janestreet/agent_skills | 45a7e47 | MIT | No findings. One skill file. | Not imported. |

The trading engines (kraken-cli, ccxt, NautilusTrader, freqtrade, Hummingbot, alpaca-mcp-server, jesse) were read at pinned commits on 2026-12-29: see
[repos/engines.md](repos/engines.md). No sign of malware, but the large ones were only partly read and ccxt was not scanned. None is used.
The AI-agent repositories (Anthropic financial services, TradingAgents, LangAlpha, Vibe-Trading, ai-hedge-fund, the 51bodila rules file, claude-trading-skills,
Kronos, edgartools) were read the same way: see [repos/ai_agents.md](repos/ai_agents.md). None is used. LangAlpha's CVE-2026-109440 has no confirmed fix, so it is
rejected. The rules file's updater installs a global start-up hook, so it must not be installed.

## What this project depends on
Mainstream PyPI packages installed as wheels only, pinned in `requirements.lock`.
