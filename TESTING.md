# Testing

## Running tests

```powershell
# with the virtualenv created by scripts/initialize_project.py activated
python -m pytest
```

From M1, `python scripts/run_tests.py` wraps pytest, writes JUnit XML and coverage JSON to
`reports/`, and stamps each run with the commit SHA and whether the working tree was dirty, so the
test collector can record it.

## Test suites

| Suite | Location | Milestone |
|---|---|---|
| Repository tooling (hooks, init script) | `tests/repo/` | M0 |
| Collector | `collector/tests/` | M1 |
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
