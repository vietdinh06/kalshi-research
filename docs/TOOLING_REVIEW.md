# Claude Code tools, reviewed 2026-12-29

The user asked for these tools and approved installing them. Source was downloaded without running it and read at the commit shown, with gitleaks and osv-scanner.
Everything is switched on for this project only, in `.claude/settings.local.json`, which git ignores. A clean scan does not prove a tool is safe.

| Tool | Version, commit | Decision | Notes |
|---|---|---|---|
| RTK | 1.4.0 from Homebrew; source read at 71ee889 | Installed | Telemetry off, and this build has no address to send it to. No known high-severity flaws; 25 lower ones in its lock file. It ignores `Read(...)` blocks, so `cat`, `head` and `tail` are excluded in its config and command blocks for the key file were added to `.claude/settings.json`. The Homebrew binary was not compared with the source. |
| Context Mode | 2.2.25, adf7c3c | Installed | Installed files match the reviewed copy. States zero telemetry; its listed network calls are user- or agent-started. The code it ships is bundled, so it was only partly read. The dependency scan returned no output, so known flaws were not checked. Its `ctx_execute` runs code with full user access. |
| Superpowers | 7.0.2, 22f0b46 | Installed | Instructions plus one start-up hook with no network access. Installed files match the pinned commit. |
| Context7 | official plugin, c9308d8 | Installed | Only connects to `mcp.context7.com`. Queries leave this computer, so never include private or project details. |
| ccusage | 20.1.7 from npm | Run on demand, not installed | `npx -y ccusage@20.1.7 daily --offline`. Reads local usage logs. Flaws found are in its build tools. |
| Claude-Mem | 18.1.2, 71618f3 | **Not installed** | Usage analytics on by default, updates itself daily, records every tool call, and runs a background service that uses the Claude sign-in. Conflicts with the pinned-commit and sign-in rules. Its dependency scan did not finish. |

Secret-scan hits were in test files, sample data and documentation, apart from three not investigated further: one in Context Mode's bundled `cli.mjs`, and two in RTK (`aws_cmd.rs`, `cloud-init.yaml`).

Measured on this project, RTK cut 0% to 2% of output on three commands (`git log --stat`, a 27 KB `git diff`, one small test run).
