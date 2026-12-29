# Handoff

Read this first in a new or compacted chat. Update it at every milestone and before compaction. The live snapshot below it is automatic.

## What the user asked for
- The most accurate, profitable-after-fees Kalshi prediction system possible, starting with the NFL, then other sports and markets.
- Follow the pasted master prompt: audit repos, honest chronological tests, paper trading only, allowed to recommend no trades.
- A local website showing timestamped progress, results and live model output, kept up to date: http://127.0.0.1:8765
- A private GitHub repo for pushes and free checks only. Nothing that costs money, so no Claude review job.
- Commit and push freely. Never commit `viet.txt`. Do not open it.
- Keep the Mac awake overnight (caffeinate). Make slow commands finish sooner by running independent parts in parallel.

## Decisions already made
- No third-party repo code is installed or run. See `docs/REPOSITORY_AUDIT.md`.
- Test plan was fixed before looking at prices: `docs/EXPERIMENT_LOG.md`. Fit 2025, validate 2026 weeks 1-9, score week 10 onward once.
- History is a hash-based random sample because Kalshi allows about 4 historical requests a second.
- LightGBM's CVE-2026-92786 is accepted: it needs a malicious model file, and none are ever loaded.

## Findings so far
- NFL backtest is finished and the held-out weeks are used up. No market type passed. 2,458 held-out trades returned -4.3% (-11.0% to +2.9%).
- Our models were less accurate than the Kalshi midpoint in all seven types. Details and flaws: `docs/EXPERIMENT_LOG.md`.
- Receiving yards made +4.5% in both periods, but neither range excludes zero. Test it only on games after 2026-12-29.
- The live scanner works (1,256 contracts priced) and makes no trades because nothing passed.
- `evaluate --final` refuses to run again while `reports/results.json` is final. Do not remove that lock.

## Next steps
1. Other sports: test whether Kalshi prices are biased by enough to beat fees. Write the plan and its own held-out period in the experiment log first.
2. Collect new NFL weeks and test the receiving-yards rule on them unchanged.
3. Missing docs from the master prompt: RESEARCH, DATA_DICTIONARY, MODEL_VALIDATION, RISK_POLICY, ROADMAP. Then the security review.
