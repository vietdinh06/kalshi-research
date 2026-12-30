# Security review (phase 9)

Date: 2026-12-29. Commit reviewed: `2dd8847d1f49c41d81f5e4efaf06933edea579cc`. Uncommitted work by other agents was not reviewed.
Line numbers are for that commit. This is a list of what was found, not a statement that the project is safe.

No critical or high problem was confirmed. No committed secret, order-sending code or key-reading code was found.
Three medium and nine low problems were confirmed.

## Medium

### M1. The key file sits in the project folder, behind a partial block
- **Where:** `.claude/settings.json:3`; a private key file in the project root (mode 600, ignored, never tracked).
- **How it goes wrong:** the only technical block is a read rule for that file. Claude Code's documentation says such rules cover its file tools and
  recognised commands such as `cat`, but not `grep -r` over the folder or a Python script that opens the file. An agent, a folder-wide
  scanner or any package run from this folder can still read the key. Nothing in the project uses it.
- **Fix (project owner):** move the file out of the project, ideally into a password manager or Keychain. Replace the key if it may have been read.
- **Fix (main agent, with the owner's approval because it changes settings):** enable the Claude Code sandbox with a read block on the
  file and no unsandboxed retry. Add deny rules for `.env*`, `*.pem` and `*.key`.

### M2. `stop` can end an unrelated program
- **Where:** `kalshiquant/record.py:136-142,173-176`; `kalshiquant/crypto_live.py:133,204`; same weakness in `kalshiquant/handoff.py:12-15`.
- **How it goes wrong:** the pid file is removed only on a clean exit. After a crash, forced kill or reboot, macOS can give that number to
  another program. `stop` then sends it SIGTERM, a new start is refused as "already running", and the handoff reports it as running.
- **Evidence:** in a scratch copy, each pid file was pointed at an unrelated `sleep` process. Both `stop` commands ended it.
  Stale files already exist: `server.pid` says 76058 while the server is 91632, and `ingest.pid` names a finished job.
- **Fix (main agent, owner of these locked files):** hold an `fcntl.flock` on the pid file while running. `stop` should signal only if the lock is
  held and `ps -p PID -o command=` contains the expected module name. Remove the pid file in a `finally` block. Until then, check the
  command with `ps` before using `stop`.

### M3. The "no order code" test is easy to slip past
- **Where:** `tests/test_core.py:71-74`.
- **How it goes wrong:** it searches top-level `kalshiquant/*.py` for three strings. Order code could be added, by mistake or otherwise, with the test green.
- **Evidence:** in a scratch copy the test still passed with all three of these present (never executed): `http.request("POST", ...)` with a split
  `"/portfolio/" + "orders"` path and a `KALSHI-ACCESS-SIGNATURE` header; a file in a `kalshiquant` subfolder containing all three banned
  strings; and a file in a new `scripts/` folder.
- **Fix (main agent):** check every tracked `.py` file by syntax tree. Allow `httpx` only in named modules and only `.get`; ban `.request`, `.send`,
  `.stream`, `.put`, `.delete`, `.post`, other network libraries, signing libraries, `headers=`/`auth=` arguments, `KALSHI-ACCESS` and the key file's name.
  Put a host and path allowlist inside the client, and test that `/portfolio` is refused. Such a test catches mistakes, not a determined
  author; keeping the key off this machine (M1) is the stronger control.

## Low

### L1. The website accepts any Host header
- **Where:** `kalshiquant/server.py:8,19`.
- **How it goes wrong:** with DNS rebinding, a hostile web page could make its own name point to 127.0.0.1 and read `/api/state`: the build log,
  paper account and signals. No secrets are in that response today and the server has no write route.
- **Evidence:** the committed server, run on a spare port, returned 200 and the data for `Host: evil.example:8799`.
- **Fix (dashboard):** add Starlette's `TrustedHostMiddleware` with `127.0.0.1` and `localhost`, plus a test expecting 400 for other hosts.

### L2. Browser protections are thinner than they could be
- **Where:** `kalshiquant/server.py:29-31`; `web/index.html:24`.
- **How it goes wrong:** no injection was found: all outside text is inserted as text nodes. But `script-src 'unsafe-inline'` means the policy would not
  stop a future mistake. Framing is not blocked, and `/api/state` has no `nosniff` or `no-store` header.
- **Fix (dashboard):** move the script to its own file and use `script-src 'self'`. Add `frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'`,
  and send `X-Content-Type-Options: nosniff` and `Cache-Control: no-store` on every response.

### L3. One damaged log line takes the website down
- **Where:** `kalshiquant/server.py:22`; non-atomic writers at `kalshiquant/log.py:12-20`, `kalshiquant/scan.py:143`, `kalshiquant/paper.py:72`.
- **Evidence:** a half-written line in `log.jsonl` made `/api/state` return 500 until repaired.
- **Fix (dashboard):** skip lines that do not parse. **Fix (main agent):** write state files to a temporary name and rename.

### L4. Downloads have no size limit or fingerprint
- **Where:** `kalshiquant/fetch_nfl.py:12-20`; `kalshiquant/scan.py:22-33`; `kalshiquant/kalshi.py:43,60`.
- **How it goes wrong:** whole responses are held in memory. NFL files come from a moving branch and replaceable release files, follow redirects to any
  host, and are not compared with a recorded hash, so a compromised source could change model inputs unnoticed or exhaust memory.
  `fetch_nfl` also writes straight to the final name without checking the file; `scan.refresh` does check and rename.
- **Fix (main agent):** stream with a byte cap, require HTTPS and a GitHub host after redirects, share the check-then-rename step, and log SHA-256, size and row count.

### L5. Background programs do not clean up after an unexpected failure
- **Where:** `kalshiquant/record.py:28-37,155-168`; `kalshiquant/crypto_live.py:142,194-198`.
- **How it goes wrong:** a write error, such as a full disk, during `flush` or the status write ends the program, loses up to 10 minutes of recordings and
  leaves the pid file (see M2). A half-written forecast line stops `crypto_live` from starting again. `crypto_live` has no free-space check.
- **Limits that do exist:** the recorder checks 5 GB used and 20 GB free every 15 seconds and stops if a worker thread dies.
- **Fix (main agent):** `try/finally` around both main loops, put rows back if a flush fails, skip a damaged last line, add the free-space check to `crypto_live`.

### L6. Other secret file types are not ignored
- **Where:** `.gitignore:1-6`; `.github/workflows/pr.yml:29`.
- **Evidence:** `git check-ignore` does not match `key.p8`, `id_rsa`, `kalshi_key`, `credentials.json`, `x.ipynb` or `.claude/settings.local.json`. The CI
  name check covers only the known key file, `.pem` and `.key`, and it would pass if `git log` itself failed.
- **Fix (main agent):** add those names plus `*.p12` and `*.pfx` to both places, and make the CI step fail when `git log` fails.

### L7. Some CI tools are not pinned
- **Where:** `.github/workflows/pr.yml:17,31,32`; `.github/workflows/summary.yml:17`; `requirements.lock`.
- **How it goes wrong:** the Gitleaks image is pinned by tag, not digest; Bandit and pip-audit install at the latest version; the lock file has versions but no
  hashes. A hijacked release would run in CI. Exposure is limited: PR jobs have a read-only token and no saved credentials.
- **Fix (main agent):** pin the image by `@sha256:`, pin the two tools, and use a hashed lock with `--require-hashes`.

### L8. Outside text goes into a GitHub issue unescaped
- **Where:** `kalshiquant/summary.py:23-26`; `.github/workflows/summary.yml:21-27`.
- **How it goes wrong:** a Kalshi team label containing Markdown or an `@name` would be rendered in the issue and could add links or notify someone. The
  workflow runs only by hand, and the text is passed as a file, so it cannot run shell commands.
- **Fix (main agent):** escape Markdown characters and `@`, or allow only letters, digits, spaces and basic punctuation.

### L9. LightGBM has a known vulnerability with no fixed version
- **Where:** `requirements.lock` (`lightgbm==4.7.0`, CVE-2026-92786 / GHSA-fhjh-xqqj-cjf5, OSV score 8.5).
- **Assessment:** per the recorded decision it needs a malicious model file. No model, pickle or joblib loading was found in the project's code, so it is not
  reachable by that route today.
- **Fix (main agent):** keep the exception, recheck for a fix monthly, and have the M3 test ban `Booster(model_file=...)`, `model_from_string`, pickle and joblib loading.

## Before `/api/check` ships (trade-verdict and dashboard)
The planned route takes a ticker from the browser and is not in the reviewed commit. `httpx` was confirmed to turn `/markets/../portfolio/x` into
`/portfolio/x`, so an unchecked ticker could reach other Kalshi paths (without a key). Any website could also trigger the route and use up the shared rate limit.
- **trade-verdict:** accept only `^[A-Z0-9][A-Z0-9._-]{0,99}$`, reject `..`, allow only `yes`/`no`, and require a finite price between 0 and 1.
- **dashboard:** apply L1 first, refuse requests whose `Sec-Fetch-Site` is `cross-site`, limit and briefly cache lookups, and return plain errors without internal detail.

## Checked, with no problem confirmed
- **Secrets:** Gitleaks 8.30.1 on all 13 commits, on an export of tracked files, and on `data/state`: no hits. No key-like file name was ever tracked. A pattern
  search of the text files in `data/state` and `data/live` found no keys, email addresses or home paths. Commits carry the author's email; the GitHub repository is private.
- **Trading:** every network call in `kalshiquant/` is an unauthenticated GET. Hosts: Kalshi, Coinbase, Kraken, Bitstamp and GitHub.
- **Web server:** bound to 127.0.0.1. No CORS headers, so an ordinary cross-site page cannot read replies. POST returned 405.
- **TLS and redirects:** certificate checks are on. Only the two NFL download functions follow redirects.
- **File permissions:** data files are world-readable (644), but the home and Documents folders block other accounts.
- **Dependencies:** `.venv` matches `requirements.lock` apart from pip itself. OSV-Scanner and pip-audit 2.10.1 found only L9.
- **Actions:** both pinned action commits match their stated version tags. No `pull_request_target`, stored secrets or paid service is used. Private-repository
  runs use the account's Actions minutes; billing settings were not checked.
- **Hooks:** they run only `kalshiquant.handoff`. It loads the handoff, commit titles and log entries into each new chat, so do not put outside text in those.

## Scanner noise
Bandit 1.9.4: three low notes (subprocess import and fixed-argument call in `handoff.py`, an `assert` in `log.py`); none is exploitable as written.
Semgrep 1.190.0, metrics off: 0 findings, but it ran no JavaScript rules on the script inside `web/index.html` and skipped three ignored files. That page was read by hand.

## Not checked
- Parquet and SQLite files under `data/` for personal details; their writers were read instead.
- The contents of the key file, whether the key was ever exposed, and what it can do.
- Uncommitted work: `verdict.py`, `weather.py`, and changes to `server.py` and `web/`.
- The source code of installed packages, and flaws in parquet or CSV parsing beyond published advisories.
- A real DNS-rebinding attack in a browser, a real disk-full failure, and an actual pid reuse by macOS (M2 used a substituted pid).
- GitHub account security, branch protection, Actions billing, user-level Claude settings, other local software, backups and the router.
- Whether the forecasts, paper account or backtests are correct.

## Status after the review (main agent, 2026-12-29)
- **Fixed:** M2 (`kalshiquant/pid.py` checks the program before signalling it), M3 (syntax-tree test plus a public-path allowlist in the client), L5 (pid files are released after a failure), L6, L8. L7 partly: the CI tools are pinned, but the lock file still has no hashes.
- **With the dashboard agent:** L1, L2, L3.
- **Fixed for the project folder:** M1. With the owner's approval, the key file was moved unopened to a private folder outside the project. Programs run under the same account could still read it there.
- **Open:** L4 (download size caps), L9 (accepted; no model file is ever loaded).
