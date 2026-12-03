---
id: ADR-0002
type: adr
title: Store collected dataset output outside the application repository
status: accepted
date: 2026-12-02
deciders: [owner, claude-code]
supersedes: null
---
## Context
The git collector records every commit in this repository. If collected records were committed
here too, each collection run would produce new commits that the next run would collect —
a self-referential loop that inflates record counts and mixes product history with dataset history.

## Decision
The collector writes to a directory outside the repository (default `../engineering-data`,
configurable via `DEVTRACE_DATA_DIR`). `engineering-data/` is also git-ignored as a guard.
Hand-written *inputs* (requirements, ADRs, tasks, defects) stay in the repo under
`engineering-inputs/` because they are part of the engineering work itself.

## Consequences
- Dataset output needs its own backup and, at export time, its own archive.
- Commit counts in the dataset reflect only product development.
