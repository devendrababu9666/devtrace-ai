# Contributing

## Workflow

1. Every change starts from a requirement (`REQ-*`), task (`TASK-*`) or defect (`DEF-*` / GitHub issue).
2. Work on a branch: `m<N>/<topic>`, `fix/<topic>`, `docs/<topic>`.
3. Commit with trailers that reference what the change is for (see below).
4. Open a pull request using the template; CI must pass.
5. The owner reviews and merges. `main` is never force-pushed or rewritten.

## Commit messages

```
Short imperative summary (≤ 72 chars)

Why the change was made and anything a reviewer should know.

Refs: REQ-0003
Task: TASK-0002
Fixes: #12
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>   ← when the AI agent wrote it
```

Recognised trailers: `Refs`, `Task`, `Fixes`, `Defect`, `Co-Authored-By`.
The `commit-msg` hook warns (does not block) when none of `Refs`/`Task`/`Fixes`/`Defect` is present,
because some commits (e.g. tooling) genuinely have no requirement.

## Defects

Only real, observed failures become defects. Open a GitHub issue with the **Defect** template,
link the captured evidence (failing test run, log), record the investigation in comments, and
reference the issue with `Fixes: #n` in the fix commit. Add a regression test.

## Honesty rules

No fake bugs, intentionally broken code, invented reviewers, or backdated commits.
See [DATASET_PROVENANCE.md](DATASET_PROVENANCE.md).
