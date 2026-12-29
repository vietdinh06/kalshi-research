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
- Player models beat a weighted average by 3-5% in absolute error. Not yet compared with Kalshi prices.
- Team ratings miss margins by 9.94 points on average against 9.48 for the sportsbook line, so no edge is expected on game winners.

## Next steps
1. When `ingest` prints DONE: run `.dataset`, then `.evaluate` (validation only). Check for bugs using validation only.
2. Run the backtest-audit skill, then `.evaluate --final` exactly once. Record results in the experiment log, good or bad.
3. Copy `data/state/results.json` to `reports/`, run `.scan`, check the website by screenshot, run tests, commit and push.
4. Update phases with `kalshiquant.log`. Then consider other sports, using new held-out periods.

If `ingest` is not running and did not print DONE in `data/state/ingest.log`, start it again: it resumes.
