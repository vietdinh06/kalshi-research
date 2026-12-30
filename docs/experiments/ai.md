# AI research assistant

An optional, read-only layer that answers questions about this project. It feeds no forecast, verdict or bet. Code: `kalshiquant/ai/`.

## Parts
| Part | Module | What it does |
|---|---|---|
| Search | `search`, `embed` | Splits the README and selected files in `docs/` at headings and finds the passages that answer a question |
| Tools | `tools` | Seven functions that only read: documents, verdicts, one live check, search over all open markets, live prices of one market, test reports, play money |
| MCP server | `mcp_server` | Offers the tools to any Model Context Protocol client over standard input and output. No network port |
| Analyst | `analyst` | LangGraph loop around Claude Opus 5.6 with a number check before the answer is shown |

## Search test
- 40 questions written by hand, each with the passages that answer it (`kalshiquant/ai/questions.json`). Even-numbered ones chose the method, odd-numbered ones scored it.
- Five methods: TF-IDF, BM25, BM25 with headings counted four times, bge-small embeddings, and BM25 plus embeddings merged by reciprocal rank fusion.
- The merged method was best on the choosing half. Scores: `reports/ai_search.json`, rerun with `python -m kalshiquant.ai.search eval`.
- **Caveats:** the same author wrote the questions and knew the documents. Twenty scoring questions is a small sample, so one question is 5 points. Keyword methods were scored before embeddings were added,
  so the scoring half had been looked at once. On that half, embeddings alone did slightly better than the merged method.

## Number check
Every decimal, percentage, dollar amount and whole number from 10 up in an answer must appear in a tool result or in the question, allowing for rounding and for 0.063 written as 6.3%.
If one does not, Claude is asked once to fix it. If it is still there, the reader is told which number has no source.
- **It does not catch** a real number used for the wrong thing, a wrong plus or minus sign, small counts, or a wrong statement without numbers.
- Tested with a stand-in model. No answer from Claude has been graded yet, because each one costs money.

## Safety
- Tools cannot write, trade or open files outside the listed reports. The project's safety test covers these files too.
- Contract titles come from Kalshi and are treated as data. A planted instruction could at worst mislead an answer.
- The analyst sends the question and looked-up project data to Anthropic. LangSmith tracing is switched off in code, so conversations are not copied to a tracing service.
- The embedding model is an ONNX file from a pinned commit, checked by SHA-256 before every load. Packages are pinned in `requirements-ai.lock` and had no known vulnerabilities on 2026-12-29.

## Considered and left out
MLflow: finished tests are already locked in `reports/` and logged by hand, so it would add a large dependency without new information.
