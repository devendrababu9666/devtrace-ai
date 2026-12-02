# DevTrace AI — Architecture, Dataset Design & Implementation Plan

Status: **PROPOSAL — awaiting owner approval. No application code has been written.**
Date: 2026-12-02

---

## 0. Environment inspection (actual findings)

| Item | Finding | Impact |
|---|---|---|
| Working folder | Empty, not a git repo, temporary (session-scoped) | Project needs a permanent folder + git init before Phase 1 commits; history must start there so provenance is clean from commit #1 |
| OS | Windows 11, PowerShell + Git Bash | Scripts must be cross-platform (pathlib, no bash-only tooling); CI runs Linux |
| Python | 3.12.0 | Meets 3.12+. Recommend latest 3.12.x patch; no `uv` installed (pip + venv is fine) |
| Node / npm | 24.19.0 / 11.17.0 | OK for Vite + React + TS |
| Git | 2.55.0, identity configured | OK |
| GitHub CLI | 2.102.0, logged in, scopes `repo, workflow, read:org, gist` | Sufficient for issues, PRs, reviews, Actions runs via `gh api` |
| Docker | 29.8.1 + Compose v5.5.1 installed, **daemon not running** | Docker Desktop must be started for Postgres/Qdrant/Redis |
| PostgreSQL / Redis | Not installed locally | Run via Docker Compose only |
| RAM | 14 GB | Enough for Postgres + Qdrant + Redis + dev servers; avoid large local embedding models |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | Not set | App must run (and all tests pass) with a fake/local provider; real keys only via `.env`, never committed |

---

## 1. Integrity constraints that shape everything (read first)

These are not optional design choices; they determine whether the dataset is honestly sellable.

1. **Authorship disclosure.** The code, commits, bug investigations and most review text will be produced by an AI coding agent (Claude) directed by the project owner. Every record carries `authorship.mode` (`ai_agent`, `human`, `human_with_ai`, `automated_ci`) and commits carry a `Co-Authored-By` trailer. The dataset description must state this plainly. Presenting it as human-team engineering would misrepresent it to a buyer.
2. **No manufactured activity.** No fake bugs, no intentionally broken code, no invented reviewers, no backdated commits, no history rewrites. A defect record exists only if a real failure was observed (captured test output/log) before the fix.
3. **Code review reality.** With one human owner and one AI agent, PR "reviews" are either (a) the owner's own review, (b) an AI review pass, or (c) automated checks. Each is labelled as such. We do not create personas to simulate a team.
4. **Provider terms.** A buyer will most likely use the dataset to train/evaluate AI models. AI-generated content in it is subject to the generating providers' usage terms (e.g. restrictions on using outputs to develop competing models). This is a **licensing-review item for the owner/legal counsel**, recorded in `DATA_LICENSE_REVIEW.md`, not something this plan can resolve.
5. **Ownership identity.** The owning party (individual vs. company), the GitHub account used, and the code license must be fixed *before* the first commit so the ownership manifest is consistent across the whole history.
6. **Human approval gate.** Nothing is exported or packaged as "final" without a recorded owner approval per batch.

---

## 2. System A — DevTrace AI application architecture

### 2.1 Context

```
            ┌──────────────────────────┐
  Browser → │ React SPA (Vite, TS, TW) │
            └────────────┬─────────────┘
                         │ REST + SSE (streaming answers, workflow events)
            ┌────────────▼─────────────┐        ┌───────────────┐
            │ FastAPI (uvicorn)        │──────▶ │ LLM providers │ Claude (default) / OpenAI / Fake
            │  api → services → repos  │        └───────────────┘
            │  rag / agents / eval     │        ┌───────────────┐
            └──┬─────────┬──────────┬──┘──────▶ │ Embeddings    │ local (fastembed) / OpenAI / Fake
               │         │          │           └───────────────┘
        ┌──────▼──┐ ┌────▼────┐ ┌───▼────┐
        │Postgres │ │ Qdrant  │ │ Redis  │ (job queue + rate limit; optional in dev)
        └─────────┘ └─────────┘ └────────┘
        file storage: local volume (S3-compatible interface for later)
```

### 2.2 Backend modules (`backend/app/`)

| Package | Responsibility |
|---|---|
| `core/` | Settings (pydantic-settings), logging (structured JSON), DI wiring, error types |
| `database/` | SQLAlchemy 2.x async engine/session, Alembic integration |
| `models/` / `schemas/` | ORM models / Pydantic request-response models (kept separate) |
| `repositories/` | Data access only; no business logic |
| `services/` | Documents, chat, users, workflows — orchestrates repos + rag + agents |
| `security/` | Password hashing (argon2), JWT access/refresh, RBAC (`admin`, `editor`, `viewer`), per-document ACL |
| `rag/` | Loaders (PDF via `pypdf`, DOCX via `python-docx`, TXT), chunker, embedder interface, Qdrant store, retriever (+ optional rerank), citation builder |
| `agents/` / `workflows/` | LangGraph graphs: multi-step research workflow (plan → retrieve → draft → self-check → cite), conversation memory |
| `evaluation/` | Answer-quality metrics: citation faithfulness (claims ↔ chunks), retrieval hit-rate/MRR on a golden set, LLM-as-judge (pluggable), latency/token cost |
| `api/` | Routers: `auth`, `users`, `documents`, `search`, `chat`, `workflows`, `evaluations`, `monitoring`, `health` |
| `utils/` | Hashing, text normalisation, time |

**Provider abstraction.** `LLMProvider` and `EmbeddingProvider` protocols with `anthropic`, `openai`, `fake` implementations selected by config. Anthropic has no embeddings API, so the default embedder is local (`fastembed`, small ONNX model, ~100 MB) with OpenAI as an option. The `fake` providers are deterministic so unit/integration tests run with no keys and no network.

**LangChain/LangGraph usage policy.** LangGraph for workflow state machines (that is where it earns its keep). LangChain only for text splitters/loaders where it saves real code; direct SDK calls for the LLM providers to avoid wrapper-version churn. Exact APIs will be checked against installed package source before use.

### 2.3 Data model (PostgreSQL)

```
users(id, email, password_hash, role, is_active, created_at)
documents(id, owner_id→users, filename, mime, size_bytes, sha256, status[uploaded|processing|ready|failed], error, created_at)
document_permissions(document_id, user_id, permission[read|write])
chunks(id, document_id, ordinal, text, page, char_start, char_end, token_count, embedding_model, qdrant_point_id)
conversations(id, user_id, title, created_at)
messages(id, conversation_id, role, content, citations JSONB, model, tokens_in, tokens_out, latency_ms, created_at)
workflow_runs(id, user_id, workflow_name, status, input JSONB, output JSONB, started_at, finished_at, error)
workflow_steps(id, run_id, node, status, input JSONB, output JSONB, started_at, finished_at, tokens, error)
evaluations(id, target_type[message|workflow_run|golden_set], target_id, metric, score, details JSONB, created_at)
audit_log(id, actor_id, action, resource, resource_id, ts, meta JSONB)
```
Qdrant: one collection per embedding model+dimension; payload carries `document_id`, `chunk_id`, `owner_id` for ACL-filtered search.

### 2.4 API contract (v1, summary — full OpenAPI generated by FastAPI)

| Method & path | Purpose |
|---|---|
| `POST /api/v1/auth/register`, `/login`, `/refresh` | Auth |
| `GET/PATCH /api/v1/users/me`, `GET/PATCH /api/v1/users/{id}` (admin) | User management |
| `POST /api/v1/documents` (multipart), `GET /documents`, `GET/DELETE /documents/{id}`, `POST /documents/{id}/share` | Document lifecycle; processing runs as a background job |
| `POST /api/v1/search` | Semantic search (ACL-filtered) |
| `POST /api/v1/conversations`, `POST /conversations/{id}/messages` (SSE stream) | Q&A with citations, context memory |
| `POST /api/v1/workflows/{name}/runs`, `GET /workflows/runs/{id}`, `GET …/events` (SSE) | Multi-step agent workflows + live monitoring |
| `POST /api/v1/evaluations/run`, `GET /evaluations` | Evaluation |
| `GET /api/v1/monitoring/metrics` | Token usage, latency, error rates |
| `GET /health`, `/ready` | Probes |

### 2.5 Frontend (`frontend/src/`)
Pages: Login, Dashboard, Documents (upload/list/status/share), Chat (streaming + citation side panel), Workflows (run + step timeline), Evaluations, Monitoring, Admin/Users. Vitest + Testing Library for components; Playwright for E2E against the Compose stack with fake providers.

---

## 3. System B — Engineering Dataset Collector

### 3.1 Key separation decision

**Dataset output does not live in the application's git history.** If collected records were committed to the same repo, every collection run would create commits that the git collector then collects — a self-referential loop that inflates counts. Layout:

```
devtrace-ai/                      ← the product repo (System A + collector source)
  backend/  frontend/  collector/  scripts/  docs/  .github/
  engineering-inputs/             ← human/agent-authored source artifacts that ARE part of the project:
      requirements/ (REQ-*.md)  adr/ (ADR-*.md)  tasks/ (TASK-*.md)  defects/ (DEF-*.md)
engineering-data/                 ← collector OUTPUT, outside the repo (or a separate repo), git-ignored
  raw/ normalized/ metadata/ validation/ approvals/ batches/ dashboard/ state/
```
The collector is a Python package (`collector/`) with its own tests; `scripts/*.py` are thin CLIs over it, as requested.

### 3.2 Record envelope (common to every record)

```json
{
  "record_id": "dt:commit:9f2c…",            // deterministic: dt:<type>:<native key>
  "record_type": "commit",
  "schema_version": "1.0.0",
  "created_at": "2026-12-03T10:14:22Z",      // when the underlying event happened (source time)
  "collected_at": "2026-12-03T11:00:05Z",    // when the collector captured it
  "source": {"system": "git", "native_id": "9f2c…", "uri": "…", "tool": "collector/git 0.1.0"},
  "repository": {"name": "devtrace-ai", "remote": "…", "visibility": "private"},
  "links": {"commit_shas": [], "issue_ids": [], "pr_ids": [], "test_ids": [], "requirement_ids": [], "task_ids": [], "defect_ids": []},
  "authorship": {"mode": "human_with_ai", "actors": ["owner", "claude-code"]},
  "provenance": {"capture_method": "git log --numstat", "raw_ref": "raw/git/9f2c….json", "content_sha256": "…"},
  "classification": "real_development",      // real_development | synthetic_fixture | simulated_scenario | third_party
  "redaction": {"status": "clean", "scanner": "secrets+pii v1", "findings": 0},
  "payload": { … type-specific … }
}
```
Rules: links are arrays (possibly empty) or explicit `null` when the relationship type is not applicable; links are only populated from **explicit evidence** (commit trailers, `Fixes #n`, PR→commit API data, test run SHA). No inference by similarity.

### 3.3 Record types (each gets a JSON Schema, draft 2020-12)

| Type | Native key | Key payload fields |
|---|---|---|
| `requirement` | REQ-id | title, statement, acceptance criteria, priority, status, source file + commit |
| `adr` | ADR-id | context, decision, consequences, status, supersedes |
| `task` | TASK-id or GH issue # | description, requirement refs, status |
| `commit` | SHA | author/committer (pseudonymised), timestamps, message, trailers, parents, branch(es), files changed, numstat |
| `code_change` | SHA + path | per-file unified diff, language, hunk counts (diffs stored separately for size; binary files excluded and flagged) |
| `issue` | repo#n | title, body, labels, state, created/closed, linked PRs, timeline events, `origin: manual|automated` |
| `pull_request` | repo!n | title, body, base/head, commits, merged_at, files |
| `code_review` | review id / comment id | state, body, path/line, suggested change, reviewer (pseudonym + mode) |
| `test_execution` | run_id + nodeid | name, category (unit/integration/api/db/auth/rag/agent/eval/frontend/e2e), outcome, duration, error, traceback, env, git SHA, `worktree_dirty`, diff hash |
| `test_run` | run_id | summary counts, coverage %, trigger (local/CI), environment |
| `ci_run` | Actions run id | workflow, event, SHA, jobs, steps, conclusion, failed steps, log excerpt refs |
| `defect` | DEF-id (+ GH issue) | observed behaviour, repro steps, component, evidence refs (failing test_execution / log), investigation notes, root cause, fix commits, regression tests, verification run |
| `debug_log` | hash | captured command output tied to a defect (only when it exists) |
| `benchmark` | run id | scenario, metrics, hardware, SHA |
| `security_finding` | tool + rule + location | tool (bandit, pip-audit, npm audit, gitleaks), severity, status, fix commit |
| `documentation` | path + SHA | doc file snapshot at commit |

### 3.4 Collector architecture

```
collect_all.py
  └─ for each Collector (git, issues, prs, reviews, tests, ci, docs, inputs, security, benchmarks):
        state = state/<collector>.json   (cursor: last SHA / updated_at / run id)
        raw   = fetch since cursor       → raw/<source>/…  (verbatim source responses, immutable)
        recs  = normalize(raw)           → normalized/<type>/*.jsonl  (upsert by record_id)
        log result {collector, fetched, new, updated, failed, errors[]}
  └─ link pass: resolve trailers/refs → links; unresolved refs reported, never guessed
  └─ redaction scan → status per record
  └─ write metadata/run-<ts>.json ; exit non-zero if any collector failed (failures never silent)
```

- **Idempotent/incremental**: `record_id` is deterministic, writes are upserts, cursors stored per collector; re-running produces no duplicates.
- **Raw-first**: the verbatim source (git output, GitHub API JSON, JUnit XML) is kept so every normalized record can be re-derived and audited.
- **Offline-capable**: git, test and docs collectors work without network; GitHub collectors use `gh api` with the existing auth and report (not swallow) auth/rate-limit errors.

### 3.5 How each artifact is actually captured

| Artifact | Capture mechanism | Real-ness guarantee |
|---|---|---|
| Requirements, ADRs, tasks | Markdown with YAML front-matter in `engineering-inputs/`, committed; collector reads files at each commit | Git history proves when they were written/changed |
| Git commits / diffs | `git log --format=… --numstat`, `git show` per commit; `git branch --contains` | SHA is content-addressed; no rewrites allowed (branch protection + no force-push) |
| Commit ↔ requirement/task/issue | Commit trailers: `Refs: REQ-012`, `Task: TASK-031`, `Fixes: #34`; enforced by a `commit-msg` hook (warning, not blocking) | Links come only from what was written at commit time |
| GitHub issues | `gh api repos/:o/:r/issues` + timeline; label `origin:manual` vs `origin:automated` | Native GitHub IDs + timestamps |
| Pull requests & reviews | `gh api …/pulls`, `/reviews`, `/comments`, `/commits` | Native IDs; reviewer type labelled (owner / AI / bot) |
| Test executions | pytest plugin (`conftest` hook) + `--junitxml` + `pytest-cov` JSON; Vitest & Playwright JSON reporters; wrapper `scripts/run_tests.py` stamps SHA, dirty flag, env | Only produced by an actual run; raw report files retained |
| Failed → fixed defects | When a real failure occurs: open GH issue from `defect` template linking the failing run id; investigation notes as issue comments; fix commit `Fixes #n`; regression test run linked | Defect cannot be created without an evidence ref to a captured failing run/log |
| CI/CD | GitHub Actions uploads JUnit/coverage artifacts; collector pulls runs, jobs, steps, logs via `gh api` | Native run IDs, tied to head SHA |
| Debugging logs | Output of commands run during investigation, saved by `run_tests.py`/a `capture` helper into the defect's evidence folder | Only exists if captured at the time |
| Benchmarks | `pytest-benchmark` / small load script, JSON output stamped with SHA + hardware | Real measurements |
| Security findings | bandit, pip-audit, npm audit, gitleaks in CI and locally; JSON outputs collected | Tool output retained verbatim |
| Documentation | Snapshots of `docs/*.md` and root docs per commit that changed them | Git-backed |
| Agent session transcripts (optional) | Only if owner opts in; heavy redaction; labelled `ai_agent_transcript` | Raw session export |

### 3.6 Traceability

A graph built from `links` (nodes = records, edges = typed relations: `implements`, `addresses`, `fixes`, `verifies`, `reviews`, `runs_on`). `traceability_report.json` reports, per requirement: tasks → commits → tests → latest verification result; per defect: evidence → investigation → fix commits → regression test → verification. Gaps are listed as gaps (e.g. "REQ-014 has no linked test"), not filled.

### 3.7 Validation (`validate_dataset.py`)

Checks: JSON Schema conformance; required envelope fields; duplicate `record_id` and duplicate content hashes; dangling links; missing/invalid timestamps (ISO-8601, `created_at ≤ collected_at`); SHA format **and existence** in the repo; missing provenance/raw_ref; secrets (gitleaks-style regex + entropy: API keys incl. `sk-`, `sk-ant-`, `gho_`, AWS, JWT, PEM private keys); PII (emails, phone numbers, IPs, names outside the contributor manifest); unexpected binaries; classification present.
Outputs exactly as specified: `validation_report.json|.md`, `duplicate_report.json`, `security_report.json`, `traceability_report.json`.

### 3.8 Redaction (`redact_sensitive_data.py`)
Never edits raw files in place: produces redacted normalized records with `[REDACTED:<kind>:<hash8>]` placeholders, and a redaction log. Contributor emails → stable pseudonyms per the contributor manifest. Status lifecycle: `not_scanned → clean | redacted | needs_review`. Anything `needs_review` blocks packaging.

### 3.9 Packaging (`package_dataset.py`)
- Requires `approvals/batch-NNN.json` (owner name, timestamp, scope hash, statement) — refuses otherwise.
- Batches by milestone (natural closure: a milestone's requirements, commits, tests, defects travel together). Cross-batch references keep stable `record_id`s; `metadata.json` lists external refs.
- Per batch: `metadata.json` (manifest: counts, time range, schema versions, generator version), type folders with JSONL (+ CSV flattening, Markdown summaries), `checksums.sha256`.
- Optional `git bundle` of the repository at the batch's end SHA (the "original Git repository archive").

### 3.10 Quality dashboard
`generate_dashboard.py` computes every metric from normalized records (no hand-entered numbers) and writes a static HTML page into `engineering-data/dashboard/`. Kept separate from the product UI to preserve the app/dataset separation. Each metric shows its query/definition so a buyer can recompute it.

---

## 4. Data ownership & provenance

Files created in Phase 1 (`docs/`):
- `OWNERSHIP_MANIFEST.json` — legal owner, contributors (owner + "Claude Code, AI agent"), GitHub account, repo, code license, date range.
- `DATASET_PROVENANCE.md` — capture methods, tooling versions, what is AI-generated, what is human-authored, what is automated.
- `DATA_LICENSE_REVIEW.md` — per category: original code (owner), third-party deps (license inventory via `pip-licenses` / `license-checker`; deps are referenced, never redistributed in batches), synthetic test fixtures (labelled), sample documents used for RAG tests (must be self-written or clearly licensed, e.g. public-domain), AI provider terms questions, open items for counsel.
- Repository settings: protected `main`, no force-push, PR-based merges, signed commits if the owner wants stronger provenance.

---

## 5. Phased implementation plan

Each milestone ends with: tests run, docs updated, collector run, short progress report. Phase 5's collector core is pulled forward (M1) so the history is captured from the start rather than reconstructed later.

| # | Milestone | Main deliverables | Est. effort* |
|---|---|---|---|
| M0 | Foundation | Repo, license, ownership manifest, `engineering-inputs/` with REQ/ADR/TASK templates, commit-msg hook, docs skeleton, Compose (Postgres/Qdrant/Redis), CI skeleton (lint + empty test) | S |
| M1 | Collector core | Envelope + schemas, git collector, test-result collector + `run_tests.py`, docs/inputs collector, `collect_all.py` incremental state, basic validator | M |
| M2 | Backend skeleton + auth | FastAPI app, settings, DB + Alembic, users, JWT, RBAC, audit log; unit + API + DB tests | M |
| M3 | Document pipeline | Upload, loaders, chunking, embeddings (fake/local/OpenAI), Qdrant indexing, background processing; tests with self-authored fixtures | M |
| M4 | RAG Q&A | Search, retrieval, answer generation with citations, conversation memory, SSE; retrieval tests on golden set | M |
| M5 | Agent workflows + monitoring | LangGraph workflow(s), step persistence, events stream, metrics endpoint | M–L |
| M6 | Evaluation | Metrics, golden set, judge abstraction, evaluation API | M |
| M7 | Frontend | All pages, API client, auth context, streaming chat, workflow timeline; Vitest | L |
| M8 | E2E + hardening | Playwright suite on Compose stack, security scans (bandit/pip-audit/npm audit/gitleaks), benchmarks | M |
| M9 | GitHub collectors | Issues, PRs, reviews, Actions runs/logs (requires repo on GitHub) | M |
| M10 | Validation, redaction, traceability | Full validator + reports, redaction, traceability graph | M |
| M11 | Packaging, dashboard, buyer pack | Batches, approvals gate, checksums, git bundle, dashboard, dataset description, inventory, sample export | M |

*S ≈ 1 working session, M ≈ 2–4, L ≈ 5+. Rough total: **30–45 focused sessions**; ~15–25k lines of code+tests across both systems. Realistic dataset size from one project of this scope: a few hundred commits, tens of real defects, thousands of test executions — I will not pad these.

---

## 6. Technical risks

| Risk | Mitigation |
|---|---|
| Dataset value questioned because development is AI-driven and single-owner | Disclose upfront; emphasise traceability and raw evidence, which is the genuine differentiator |
| Provider terms restrict selling AI outputs for model training | Owner/counsel review before any commercial offer (item 1.4) |
| Self-referential collection loop | Output outside repo (3.1) |
| Tests run on uncommitted code → wrong SHA linkage | Record `worktree_dirty` + diff hash; prefer collecting from committed states and CI |
| Secrets leak into commits/logs | `.env` git-ignored, pre-commit gitleaks, redaction gate before packaging |
| Library API churn (LangChain/LangGraph, Qdrant client, Anthropic SDK) | Pin versions; verify against installed source before use; thin adapters |
| No embeddings from Anthropic | Local default embedder; OpenAI optional |
| Windows vs Linux CI differences | pathlib, Compose for services, CI on ubuntu |
| Docker daemon not running / 14 GB RAM | Start Docker Desktop; small embedding model; Redis optional in dev |
| GitHub API rate limits / auth | Incremental cursors, conditional requests, explicit error reporting |
| Copyright of RAG test documents | Only self-authored or public-domain/permissively licensed fixtures, recorded in license review |
| Scope size | Strict milestone gating; each milestone usable on its own |

---

## 7. Decisions needed before M0

1. **Project location and GitHub repo**: permanent folder path; repo name; private (recommended until export approval) vs public. Creating/pushing the repo is an external action I'll do only with your OK.
2. **Legal owner**: individual or company; which GitHub account is the system of record; code license (proprietary recommended for a licensable asset).
3. **Authorship disclosure** (section 1.1): confirm you accept AI-agent authorship being stated in the dataset. I can't proceed with a framing that hides it.
4. **Defaults**: Claude as default LLM, local `fastembed` as default embedder, OpenAI optional — OK?
5. **Optional sources**: collect AI agent session transcripts as debugging records (opt-in, redacted)?
6. **Scope trims** (optional): Redis only for job queue/rate-limit; LangChain only for splitters/loaders.
