# Dataset Schema

Schema version: **1.0.0 (draft)**. Machine-readable JSON Schemas (draft 2020-12) are
added under `collector/schemas/` in milestone M1; this document is the human reference.

## Record envelope

Every record, of every type, has these fields:

| Field | Type | Meaning |
|---|---|---|
| `record_id` | string | Deterministic id `dt:<type>:<native key>` — re-collection never duplicates |
| `record_type` | enum | See table below |
| `schema_version` | semver | Schema the record conforms to |
| `created_at` | ISO-8601 UTC | When the underlying event happened (source time) |
| `collected_at` | ISO-8601 UTC | When the collector captured it |
| `source` | object | `system`, `native_id`, `uri`, `tool` (collector name + version) |
| `repository` | object | `name`, `remote`, `visibility` |
| `links` | object of arrays | `commit_shas`, `issue_ids`, `pr_ids`, `test_ids`, `requirement_ids`, `task_ids`, `defect_ids` — only explicit evidence; `null` when not applicable |
| `authorship` | object | `mode` (`human` / `ai_agent` / `human_with_ai` / `automated_ci`), `actors` (pseudonymous ids) |
| `provenance` | object | `capture_method`, `raw_ref` (path to verbatim source), `content_sha256` |
| `classification` | enum | `real_development`, `synthetic_fixture`, `simulated_scenario`, `third_party` |
| `redaction` | object | `status` (`not_scanned` / `clean` / `redacted` / `needs_review`), `scanner`, `findings` |
| `payload` | object | Type-specific fields |

## Record types

| `record_type` | Native key | Payload summary |
|---|---|---|
| `requirement` | `REQ-nnnn` | title, statement, acceptance criteria, priority, status |
| `adr` | `ADR-nnnn` | context, decision, consequences, status, supersedes |
| `task` | `TASK-nnnn` / issue number | description, status |
| `commit` | SHA | author/committer (pseudonymised), times, message, trailers, parents, branches, numstat |
| `code_change` | SHA + path | unified diff, language, hunks; binaries excluded and flagged |
| `issue` | `owner/repo#n` | title, body, labels, state, dates, `origin` manual/automated |
| `pull_request` | `owner/repo!n` | title, body, base/head, commits, merge info |
| `code_review` | review/comment id | state, body, path/line, suggestion, reviewer kind |
| `test_run` | run id | counts, coverage, trigger, environment, commit SHA, dirty flag |
| `test_execution` | run id + test node id | name, category, outcome, duration, error, traceback |
| `ci_run` | Actions run id | workflow, event, SHA, jobs, steps, conclusion, failed steps |
| `defect` | `DEF-nnnn` | observed problem, repro steps, component, evidence refs, investigation, root cause, fix commits, regression tests |
| `debug_log` | content hash | captured command output linked to a defect |
| `benchmark` | run id | scenario, metrics, hardware, SHA |
| `security_finding` | tool + rule + location | severity, status, fix commit |
| `documentation` | path + SHA | document snapshot |

## Input file format (`engineering-inputs/`)

Markdown with YAML front matter. Example:

```markdown
---
id: REQ-0001
type: requirement
title: Upload documents
status: accepted
priority: must
source: owner-project-brief-2026-12-02
---
Statement and acceptance criteria…
```

## Commit trailers (traceability backbone)

```
Refs: REQ-0003, REQ-0004
Task: TASK-0002
Fixes: #12
Defect: DEF-0001
```
