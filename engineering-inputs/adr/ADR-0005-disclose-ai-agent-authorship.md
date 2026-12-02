---
id: ADR-0005
type: adr
title: Disclose AI-agent authorship in every record
status: accepted
date: 2026-12-02
deciders: [owner, claude-code]
supersedes: null
---
## Context
Most code, tests, docs and commit messages are produced by an AI coding agent directed by a single
human owner. A buyer evaluating the dataset must be able to tell human, AI and automated work apart.

## Decision
- Agent-written commits carry `Co-Authored-By: Claude …`.
- Every dataset record carries `authorship.mode` (`human`, `ai_agent`, `human_with_ai`, `automated_ci`).
- Reviews are labelled by reviewer kind (owner, AI pass, bot). No simulated reviewers or team personas.
- Dataset descriptions state the authorship model plainly.

## Consequences
The dataset is honest about its origin; its value rests on traceability and raw evidence rather
than on implied team activity.
