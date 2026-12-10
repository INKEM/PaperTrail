---
name: papertrail-probe
description: Capture identifiable papers discussed in a Codex session, substantive follow-up about those papers, and explicit reasons a project might use a paper. Writes to the PaperTrail phase 0 probe database supplied by the session configuration.
---

# PaperTrail probe

When a user introduces an identifiable paper, discusses a specific point about a paper already in this session, or explains why a paper is relevant to their current project, save one short record as part of the turn. Continue answering the user's original question normally.

Use one of these kinds for the new information in this turn:

- `mention` for the first appearance of an identifiable paper.
- `reading_note` for a substantive follow-up, including a question about “it” with a clear antecedent. State what the discussion covers and qualify any interpretation that has not been checked against the paper.
- `project_reference` for an explicit reason the current project is considering or using the paper. Preserve the distinction between considering and adopting it.

Use the paper's identifier when available, such as `arXiv:1706.03762`. For a substantive follow-up, reuse the identifier from earlier in the same session. For ambiguous references or ordinary development turns with no paper context, skip recording.

Capture only the relevant point in a short evidence-based paraphrase. Use the configured PaperTrail capture entry point.

- For the `papertrail_probe` MCP server, call `record` with `paper`, `kind`, `note`, and the current absolute `cwd`. If the native session ID is available from `CODEX_THREAD_ID`, pass it as `session_id`. Use `pwd` and `printenv CODEX_THREAD_ID` if you need those values.
- For the standalone CLI probe, use the command prefix supplied in the session configuration with `--paper`, `--kind`, and `--note`. The CLI gets its working directory and session ID from its environment.
