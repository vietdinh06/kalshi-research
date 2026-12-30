# Claude Code tools, reviewed 2026-12-29

Optional tools for developing this project with Claude Code; none is needed to run it. The project owner approved each installation. Source was downloaded without running it and read at the commit shown, with gitleaks and osv-scanner.
Everything is switched on for this project only, in `.claude/settings.local.json`, which git ignores. A clean scan does not prove a tool is safe.

| Tool | Version, commit | Decision | Notes |
|---|---|---|---|
| RTK | 1.4.0 from Homebrew; source read at 71ee889 | Installed | Telemetry off, and this build has no address to send it to. No known high-severity flaws; 25 lower ones in its lock file. It ignores `Read(...)` blocks, so `cat`, `head` and `tail` are excluded in its config and command blocks for the key file were added to `.claude/settings.json`. The Homebrew binary was not compared with the source. |
| Context Mode | 2.2.25, adf7c3c | Installed | Installed files match the reviewed copy. States zero telemetry; its listed network calls are user- or agent-started. The code it ships is bundled, so it was only partly read. The dependency scan returned no output, so known flaws were not checked. Its `ctx_execute` runs code with full user access. |
| Superpowers | 7.0.2, 22f0b46 | Installed | Instructions plus one start-up hook with no network access. Installed files match the pinned commit. |
| Context7 | official plugin, c9308d8 | Installed | Only connects to `mcp.context7.com`. Queries leave this computer, so never include private or project details. |
| ccusage | 20.1.7 from npm | Run on demand, not installed | `npx -y ccusage@20.1.7 daily --offline`. Reads local usage logs. Flaws found are in its build tools. |
| Ralph Loop | official plugin, c9308d8 | Installed | Two small scripts, no network. Does nothing until `/ralph-loop` is run; always give it `--max-iterations`. |
| Pyright and its plugin | 1.1.414 from Homebrew | Installed | Python code navigation and type checks, by Microsoft. Used in place of Serena, whose plugin downloads and runs the newest unpinned code at every start. |
| cc-model-router | b49b304 | **Not installed** | Code is small and clean, but it picks models by keyword. It sent "commit the backtest and check whether the profit is real" to Haiku. The helper roles already set a model per job. |
| ECC | 2.2.3, b5aa19e | **Not installed** | 329 skills and 72 agents; the skill descriptions alone are about 100 KB, and it overlaps Superpowers. |
| Prompt Optimizer | 6ea5d8c | **Not installed** | Rewrites prompts with an extra model call; little gain here. |
| Claude-Mem | 18.1.2, 71618f3 | **Not installed** | Usage analytics on by default, updates itself daily, records every tool call, and runs a background service that uses the Claude sign-in. Conflicts with the pinned-commit and sign-in rules. Its dependency scan did not finish. |

Secret-scan hits were in test files, sample data and documentation, apart from three not investigated further: one in Context Mode's bundled `cli.mjs`, and two in RTK (`aws_cmd.rs`, `cloud-init.yaml`).

RTK's automatic hook was switched off on 2026-12-29: it rewrites a command after auto mode has reviewed it, so auto mode refuses the call. Run `rtk <command>` directly instead.

Measured on this project, RTK cut 0% to 2% of output on three commands (`git log --stat`, a 27 KB `git diff`, one small test run).
