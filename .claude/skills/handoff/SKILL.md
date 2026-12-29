---
name: handoff
description: Update docs/HANDOFF.md so a new chat can continue this project. Use at milestones, before a break, or when context is getting long.
---

1. Read `docs/HANDOFF.md`, then `git log --oneline -15` and `git status --short`.
2. Edit it in place: what changed, decisions and why, results with their report file, what is running, and the next steps in order. Remove what is no longer true.
3. Check each claim against a file, a commit or a running program. Mark anything unchecked.
4. Leave out conversation transcripts, file contents, logs, repeated project description, and every credential or personal detail.
5. Commit only that file.

A hook already saves a live snapshot before compaction, so do not copy program status by hand.
