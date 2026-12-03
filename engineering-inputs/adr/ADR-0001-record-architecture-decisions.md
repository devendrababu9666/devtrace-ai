---
id: ADR-0001
type: adr
title: Record architecture decisions as versioned Markdown ADRs
status: accepted
date: 2026-12-02
deciders: [owner, claude-code]
supersedes: null
---
## Context
The dataset must preserve why decisions were made, not only what changed. Decisions recorded in
chat or memory are lost and cannot be traced to commits.

## Decision
Record each significant decision as `engineering-inputs/adr/ADR-nnnn-<slug>.md` with YAML front
matter (id, status, date, deciders, supersedes). ADRs are immutable once accepted; a change of
mind is a new ADR that supersedes the old one.

## Consequences
- The collector can emit `adr` records with git-backed timestamps.
- Commits implementing a decision reference it with `Refs: ADR-nnnn`.
