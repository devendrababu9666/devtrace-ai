# Dataset Schema

Schema version: **1.0.0** (implemented in M1). Machine-readable JSON Schemas (draft 2020-12) are in
[`collector/schemas/`](collector/schemas/): `envelope.schema.json` plus one file per record type, each
`allOf` the envelope and a type-specific `payload`. `scripts/validate_dataset.py` checks every record
against them.

Changes from the M0 draft: `links` became `related_records` (typed edges to full record ids);
`authorship.mode` gained `automated_local` and `unknown`; `classification` gained `template`;
record types `test_run`, `bug_investigation`, `bug_resolution` and `debug_log` were added.

## Storage

```
<data-dir>/                     default ../engineering-data, outside the repository (ADR-0002)
  normalized/<record_type>.jsonl  one JSON record per line, sorted by record_id
  raw/git/<sha>.json              verbatim git output per commit (incl. original author emails)
  raw/junit/<sha256>.xml          verbatim JUnit report (+ .meta.json / .errata.json if present)
  raw/files/<sha256>.<ext>        verbatim copy of input files that were not committed when collected
  metadata/                       dataset_metadata.json, collection-<ts>.json (run log), collection_summary.md
  validation/                     validation_report.json/.md, duplicate_report.json, security_report.json
```

`raw/` keeps originals for audit and may contain personal data; it is local working material and is
not part of any export.

## Record envelope

| Field | Type | Meaning |
|---|---|---|
| `record_id` | string | `dt:<record_type>:<native key>`, deterministic: re-collecting the same artifact updates the same record |
| `record_type` | enum | See below |
| `schema_version` | `"1.0.0"` | |
| `created_at` | ISO-8601 UTC | When the underlying event happened. The basis is stated in `provenance.capture_method` |
| `collected_at` | ISO-8601 UTC | When the collector first captured the record's *current* content (changes only if content changes) |
| `source` | object | `system` (`git`, `engineering-inputs`, `repository-docs`, `junit`, `local-file`), `native_id`, `uri` (repo-relative path or null), `tool` (`devtrace-collector/<version>`) |
| `repository` | object | `name`, `remote` (credentials stripped), `visibility` (from docs/OWNERSHIP_MANIFEST.json) |
| `related_records` | array | `{record_id, relation, evidence}`. Forward links come only from explicit evidence; reverse links have evidence `derived:<forward relation>` |
| `authorship` | object | `mode` (`human`, `ai_agent`, `human_with_ai`, `automated_ci`, `automated_local`, `unknown`), `actors`, `basis`. For work with an AI `Co-Authored-By` trailer the mode follows `authorship_policy.ai_coauthored_work` in `docs/OWNERSHIP_MANIFEST.json` (see DATASET_PROVENANCE.md) |
| `provenance` | object | `capture_method`, `raw_ref` (`raw/...` path or `git:<sha>:<path>`), `content_sha256`, `source_commit`, `worktree_state` (`committed`, `uncommitted`, `dirty`, `unknown`) |
| `classification` | enum | `real_development`, `synthetic_fixture`, `simulated_scenario`, `third_party`, `template` |
| `redaction` | object | `status` (`not_scanned`, `clean`, `needs_review`, `redacted`), `scanner`, `findings[]` of `{kind, field, fingerprint}` (matched values are never stored) |
| `payload` | object | Type-specific, below |

Unknown values are `null` (or empty lists), never guessed.

## Record types

| `record_type` | Native key | Source | Payload |
|---|---|---|---|
| `requirement` | `REQ-nnnn` | `engineering-inputs/requirements/` | id, title, area, priority, status, milestone, source, statement, acceptance_criteria[], path |
| `task` | `TASK-nnnn` | `engineering-inputs/tasks/` | id, title, status, milestone, requirements[], description, path |
| `adr` | `ADR-nnnn` | `engineering-inputs/adr/` | id, title, status, date, deciders[], supersedes, context, decision, consequences, path |
| `defect` | `DEF-nnnn` | `engineering-inputs/defects/` | id, title, status, component, github_issue, discovered_at, introduced_in, observed_problem, reproduction_steps, evidence[{kind, ref}], path |
| `bug_investigation` | `DEF-nnnn` | same defect file | defect_id, investigation, root_cause, evidence_refs[], path |
| `bug_resolution` | `DEF-nnnn` | same defect file | defect_id, status, fix_description, fix_commits_declared[], regression_tests[], verification_run, verification, path |
| `commit` | 40-hex SHA | git | sha, parents[], author/committer {name, email_sha256}, authored_at_original, committed_at_original (original offsets kept), subject, message, trailers{}, references{requirement_ids, task_ids, defect_ids, adr_ids, issue_numbers}, branches[], is_merge, diff_base, files_changed, additions, deletions, binary_files |
| `code_change` | `<sha>:<path>` | git | commit_sha, path, old_path, change_type, additions, deletions, is_binary, language, diff (null for binary), diff_bytes, diff_truncated (diffs over 200,000 bytes are cut) |
| `test_run` | first 16 hex of SHA-256 of the report | JUnit XML | report_path, report_format, started_at, duration_s, hostname_sha256, suite_name, counts{tests, passed, failed, errors, skipped}, commit_sha, worktree_dirty, meta_source, command, exit_code, python_version, platform |
| `test_execution` | `<run key>:<pytest node id>` | JUnit XML | run_record_id, nodeid, classname, name, file, category, outcome (`passed`/`failed`/`error`/`skipped`), duration_s, message, error_type, traceback |
| `documentation` | repo-relative path | root `*.md`, `docs/`, templates | path, doc_kind (`project_doc`, `plan`, `manifest`, `template`, `readme`), title, content, bytes |
| `debug_log` | repo-relative path | files cited as defect evidence | path, bytes, content, referenced_by[] |

Merge commits get a `commit` record (numstat against the first parent) but no `code_change` records:
the merged content is already captured by the merged commits.

## Relations

| Relation (forward) | From → to | Evidence | Reverse (derived) |
|---|---|---|---|
| `child_of` | commit → parent commit | git parents | — |
| `references_requirement/task/adr/defect` | commit → REQ/TASK/ADR/DEF | commit trailers `Refs`, `Task`, `Fixes`, `Defect`, `Requirement` | `referenced_by_commit` |
| `part_of_commit` | code_change → commit | git diff-tree | `has_code_change` |
| `implements_requirement` | task → requirement | task front matter `requirements` | `implemented_by_task` |
| `supersedes` | adr → adr | front matter | — |
| `evidence` / `evidence_for` | defect, investigation ↔ debug_log | defect front matter `evidence` | `has_evidence` |
| `investigates`, `resolves` | investigation/resolution → defect | same file | — |
| `verified_by_run` | resolution → test_run | front matter `verification_run` | — |
| `regression_test` | resolution → test_execution | front matter `regression_tests`, **only if the test is in that run** | — |
| `fixed_by_commit` | resolution ← commit | commit trailer `Defect: DEF-nnnn`. Means "the commit declares it is part of the work on this defect", not that it alone fixes it: one defect may list several such commits | (derived) |
| `part_of_run` | test_execution → test_run | JUnit testcase | `has_test_execution` |
| `ran_on_commit` | test_run → commit | `head_sha` in run metadata | `tested_by_run` |

## Input file format (`engineering-inputs/`)

Markdown with YAML front matter; `id` must match the file name prefix. Sections are `## Heading`
blocks; requirement acceptance criteria are list items (`- [ ] ...`). See `engineering-inputs/templates/`.

Defect `evidence[].ref` and `verification_run` must be relative paths that stay inside the
repository and point to a file tracked by git or under `reports/`. Anything else (`../x`, absolute
paths, a git-ignored `.env`) is refused before the file is opened and reported as an error for that
defect (DEF-0006).

## Stale records

Records are never deleted automatically. Validation warns (`stale_record`) when a requirement,
task, ADR, defect (and its investigation/resolution) or documentation record's source file no longer
exists, or when a commit/code_change's commit is no longer reachable from any branch,
remote-tracking branch or tag (DEF-0007). The owner decides whether to remove them. Test results and
evidence logs are not checked: their copy in `raw/` is authoritative.

## Commit trailers

```
Refs: REQ-0003, ADR-0004
Task: TASK-0002
Fixes: #12
Defect: DEF-0001
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```
Only these trailers create links. Ids mentioned in the commit body do not.

## Test run metadata (`scripts/run_tests.py`)

`reports/runs/<UTC>/junit.xml` + `meta.json`: `head_sha`, `worktree_dirty` (includes untracked files),
`worktree_diff_sha256`, `trigger`, `command`, `exit_code`, `python_version`, `platform`, `started_at`,
`finished_at`. A person may add `meta.errata.json` (`corrections`, `reason`) to correct wrong metadata;
the original stays untouched and the correction is stated in the record's provenance.
