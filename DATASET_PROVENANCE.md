# Dataset Provenance

How every engineering record in the DevTrace AI dataset comes into existence,
and what a reviewer can check to verify it.

## Who produced the work

| Contributor | Kind | What they produce |
|---|---|---|
| Owner | human | Requirements (from the owner's project brief), approvals, PR reviews and merges |
| Claude Code | AI agent | Code, tests, docs, commit messages, defect investigations, AI review passes |
| GitHub Actions | automated | CI runs, test and scan reports |

Every record has `authorship.mode` ∈ `human`, `ai_agent`, `human_with_ai`, `automated_ci`.
Commits written by the agent carry a `Co-Authored-By: Claude …` trailer.

## Rules the project follows

1. Git history on `main` is never rewritten or force-pushed. Commit timestamps are the real ones.
2. No intentionally broken code, fake bugs, invented reviewers or simulated incidents.
3. A defect record exists only if a real failure (test output, log, error) was captured
   before the fix, and it links to that evidence.
4. Relationships between records come only from explicit references written at the time
   (commit trailers, `Fixes #n`, GitHub link data, test-run commit SHA). Missing links stay
   empty; they are never inferred.
5. Synthetic test fixtures are labelled `classification: synthetic_fixture`.
6. Raw source output (git, GitHub API JSON, test reports) is kept unchanged next to each
   normalized record so the record can be regenerated and audited.

## Capture methods

| Artifact | Source | Mechanism |
|---|---|---|
| Requirements, ADRs, tasks, defects | `engineering-inputs/` | Markdown + YAML front matter, versioned in git |
| Commits and diffs | git | `git log` / `git show` |
| Issues, PRs, reviews | GitHub | `gh api` |
| Test executions | pytest, Vitest, Playwright | JUnit/JSON reports from actual runs, stamped with commit SHA and dirty-tree flag |
| CI runs | GitHub Actions | `gh api` runs/jobs/logs |
| Security findings | bandit, pip-audit, npm audit, secret scan | tool JSON output |

Collector implementation arrives in milestone M1; this document is updated as each
collector lands.

## Timeline

- 2026-12-02 — Plan approved by owner; repository initialized (commit `c9e2a66`).
