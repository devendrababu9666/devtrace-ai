# Testing

## Running tests

```powershell
# with the virtualenv created by scripts/initialize_project.py activated
python -m pytest
```

To keep the run as dataset evidence, use the wrapper instead (it passes extra arguments to pytest):

```powershell
python scripts/run_tests.py -q
```

It writes `reports/runs/<UTC timestamp>/junit.xml` and `meta.json` with the commit SHA, whether the
working tree had uncommitted changes (untracked files included), a hash of those changes, the
command, exit code, Python version and platform. Failed runs are kept. `reports/` is git-ignored;
`scripts/collect_all.py` turns the reports into `test_run` and `test_execution` records. If a
run's metadata turns out to be wrong, add `meta.errata.json` next to it (`corrections` + `reason`)
instead of editing it.

## Test suites

| Suite | Location | Milestone | Tests (2026-12-02) |
|---|---|---|---|
| Repository tooling (hooks, init script) | `tests/repo/` | M0 | 35 |
| Collector (git, inputs, JUnit, store, sensitive scan, validator, pipeline, CLI) | `tests/collector/` | M1 | 87 |
| Collector regression tests for the M1 audit (DEF-0005 to DEF-0009) | `tests/collector/test_audit_fixes.py` | M1 | 21 |

Collector tests build throwaway git repositories under pytest's `tmp_path` (real commits, a
rename, a binary file, a deletion, a feature branch merged with `--no-ff`) and write dataset
output to temporary folders. They never touch this repository's history or the real dataset
folder. `test_collection_never_modifies_the_repository` checks that the git collector leaves the
fixture repository's refs, status, HEAD and stash unchanged; `test_collection_does_not_rewrite_git_index`
checks that a full collection leaves `.git/index` byte-identical (DEF-0008).

Latest full run: `20261202T203546Z`, 143 passed, at commit `3043a20` with a clean working tree.
(The earlier `20261202T193800Z` run, 122 passed, tested uncommitted code; see DATASET_PROVENANCE.md.)

| Suite | Location | Milestone |
|---|---|---|
| Backend unit / integration / API / DB | `backend/tests/` | M2+ |
| RAG retrieval, agent workflows, evaluation | `backend/tests/` | M3–M6 |
| Frontend components | `frontend/src/**/*.test.tsx` (Vitest) | M7 |
| End-to-end | `e2e/` (Playwright) | M8 |

## Rules

- Tests must pass with no API keys and no network (fake providers).
- A test result is only reported after the test has actually been run.
- When a test fails for a real reason: keep the failing report, open a defect, fix, re-run,
  and link the passing regression run (see CONTRIBUTING.md).
- No tests that are written to fail on purpose to produce dataset records.
