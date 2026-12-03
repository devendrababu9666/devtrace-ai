# Dataset Provenance

How every engineering record in the DevTrace AI dataset comes into existence,
and what a reviewer can check to verify it.

## Who produced the work

| Contributor | Kind | What they produce |
|---|---|---|
| Owner | human | Requirements (from the owner's project brief), approvals, PR reviews and merges |
| Claude Code | AI agent | Code, tests, docs, commit messages, defect investigations, AI review passes |
| GitHub Actions | automated | CI runs, test and scan reports |

Every record has `authorship.mode` ∈ `human`, `ai_agent`, `human_with_ai`, `automated_ci`,
`automated_local`, `unknown`. Commits written by the agent carry a `Co-Authored-By: Claude …` trailer.
How trailer-marked work is labelled is the owner's declaration in `docs/OWNERSHIP_MANIFEST.json`
(`authorship_policy`); for this repository it is `ai_agent` (see "Authorship" below).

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
- **Commit times are not work times.** Work is often committed in a batch after it is done: the six
  M1 feature commits were made within 3 seconds after about five hours of uncommitted work, split by
  topic afterwards, and the seven M0 commits span about 14 minutes. Commit timestamps are real, but
  they cannot be used to estimate effort or the order of work inside a milestone.
- **Code version.** Input and doc records carry `source_commit` = the latest commit touching the
  file and `worktree_state`; uncommitted or locally modified files are flagged, not hidden. A test run
  is linked to a commit only through metadata written when it ran. A report without that metadata
  (the M0 `reports/DEF-0001/regression.xml`) keeps `commit_sha: null`. Exception to "written by
  `run_tests.py`": `reports/m0-hooks-run1.meta.json` was written by hand by the AI agent 11 seconds
  after that M0 run, before `run_tests.py` existed; its record does not yet say so.
- **Which run proves what.** Run `20261202T193800Z` (122 passed) tested `a5ec024` plus uncommitted
  M1 code that differs from the M1 commits; it does not verify those commits. The committed M1 code
  was verified by CI run 46958124885 (122 passed) and, after the audit fixes, by local runs
  `20261202T203546Z` at `3043a20` (143 passed) and `20261202T204251Z` at `89c9945` (144 passed), both
  with a clean tree.
- **Authorship.** When the relevant commit has a `Co-Authored-By` trailer naming the AI agent, the
  mode follows the owner's `authorship_policy`: `ai_agent` (actor `claude-code`; the git identity is
  named in `basis`), or `human_with_ai` if the owner declares that or declares nothing. Without such
  a trailer: `unknown`. Test runs are `automated_local` (or `automated_ci`). Before DEF-0009 every
  trailer-marked record was `human_with_ai`, which claimed human co-authorship without evidence.
- **Raw originals.** Verbatim git output, JUnit XML and copies of uncommitted files are kept under
  `raw/` with the record pointing to them (`raw_ref`); committed files point to `git:<sha>:<path>`.
- **Privacy defaults.** Normalized records store SHA-256 hashes of author/committer emails and test
  hostnames. The originals exist only in local `raw/` files, which are not exported.
- **Corrections.** Wrong run metadata is corrected with a separate errata file and a stated reason;
  the original file is never edited (first used for run 20261202T193248Z, DEF-0003).

## Timeline

- 2026-12-02 — Plan approved by owner; repository initialized (commit `c9e2a66`).
- 2026-12-02 — M0 foundation pushed for review (PR #1, branch `m0/foundation`).
- 2026-12-02/03 — M1 collector implemented on branch `m1/collector`; first collection of the
  project's own history. Three real defects found and fixed during M1 (DEF-0002, DEF-0003, DEF-0004).
  Their pre-fix code was never committed: the failures exist only as logs and JUnit output.
- 2026-12-02 — M1 pushed as draft PR #2 (stacked on PR #1).
- 2026-12-02 — M1 quality audit (by the AI agent plus an independent AI review; not yet reviewed by
  a human). Owner approved it and its must-fix list. Five more defects fixed (DEF-0005 to DEF-0009),
  each reproduced before the fix, with the defective code present in git history.
