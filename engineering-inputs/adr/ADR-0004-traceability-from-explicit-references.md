---
id: ADR-0004
type: adr
title: Build traceability only from explicit references
status: accepted
date: 2026-12-02
deciders: [owner, claude-code]
supersedes: null
---
## Context
The dataset must link requirements → tasks → commits → tests and defects → fixes → regression
tests, without fabricating relationships.

## Decision
Links are derived only from evidence written at the time:
commit trailers (`Refs`, `Task`, `Fixes`, `Defect`), GitHub link data (PR commits, closing
references), and the commit SHA stamped on test runs. No similarity- or time-based inference.
A `commit-msg` hook warns when a commit has no reference trailer.

## Consequences
- Gaps in traceability are visible and reported rather than hidden.
- Commit discipline matters; the hook and PR template support it.
