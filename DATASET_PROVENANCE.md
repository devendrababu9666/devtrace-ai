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

| Artifact | Source | Mechanism | Status |
|---|---|---|---|
| Requirements, ADRs, tasks, defects (+ investigation, resolution) | `engineering-inputs/` | YAML front matter + Markdown sections; `created_at` = first git commit adding the file | **implemented (M1)** |
| Defect evidence logs | files cited in defect `evidence` | verbatim copy | **implemented (M1)** |
| Documentation, templates | root `*.md`, `docs/`, templates | verbatim snapshot at latest commit | **implemented (M1)** |
| Commits and per-file diffs | git | `git show -s`, `git diff-tree --numstat/--name-status/-p -M --root`, `for-each-ref` | **implemented (M1)** |
| Test runs and executions | JUnit XML from pytest | parsed report + `meta.json` written at run time by `scripts/run_tests.py` | **implemented (M1)** |
| Issues, PRs, reviews | GitHub | `gh api` | planned (M9) |
| CI runs | GitHub Actions | `gh api` runs/jobs/logs | planned (M9) |
| Security findings | bandit, pip-audit, npm audit | tool JSON output | planned (M8) |

### What the collector records about origin (M1)

- **Time.** `created_at` is the event time: commit time, first commit adding an input file, or the
  JUnit suite timestamp. When git has no history for a file (uncommitted) or a report has no
  timezone, the file modification time is used and `capture_method` says so. Original timestamps
  with their UTC offsets are kept in commit payloads.
- **Code version.** Input and doc records carry `source_commit` = the latest commit touching the
  file and `worktree_state`; uncommitted or locally modified files are flagged, not hidden. A test run
  is linked to a commit only through metadata written when it ran. A report without that metadata
  (the M0 `reports/DEF-0001/regression.xml`) keeps `commit_sha: null`.
- **Authorship.** `human_with_ai` only when the relevant commit has a `Co-Authored-By` trailer naming
  the AI agent; otherwise `unknown`. Test runs are `automated_local` (or `automated_ci`).
- **Raw originals.** Verbatim git output, JUnit XML and copies of uncommitted files are kept under
  `raw/` with the record pointing to them (`raw_ref`); committed files point to `git:<sha>:<path>`.
- **Privacy defaults.** Normalized records store SHA-256 hashes of author/committer emails and test
  hostnames. The originals exist only in local `raw/` files, which are not exported.
- **Corrections.** Wrong run metadata is corrected with a separate errata file and a stated reason;
  the original file is never edited (first used for run 20261202T193248Z, DEF-0003).

## Timeline

- 2026-12-02 — Plan approved by owner; repository initialized (commit `c9e2a66`).
- 2026-12-02 — M0 foundation pushed for review (PR #1, branch `m0/foundation`).
- 2026-12-02/03 — M1 collector implemented on local branch `m1/collector`; first collection of the
  project's own history. Three real defects found and fixed during M1 (DEF-0002, DEF-0003, DEF-0004).
