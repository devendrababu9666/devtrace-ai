---
id: DEF-nnnn
type: defect
title: <short description of the observed problem>
status: open            # open | investigating | fixed | verified | wont_fix
component: <backend/rag | collector/git | ...>
github_issue: null      # e.g. 12
discovered_at: <ISO-8601 UTC, when the failure was observed>
evidence:               # REQUIRED: at least one captured artifact of the real failure
  - kind: test_run      # test_run | ci_run | log | screenshot
    ref: <run id or path>
fix_commits: []
regression_tests: []
verification_run: null
---
## Observed problem
What happened, verbatim error where possible.

## Reproduction steps
1.

## Investigation
Hypotheses tried, what was ruled out, commands run (link captured logs).

## Root cause

## Fix

## Verification
Which tests were re-run, at which commit, and their result.
