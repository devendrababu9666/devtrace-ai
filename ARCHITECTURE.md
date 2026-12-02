# Architecture

Detailed design: [docs/PLAN.md](docs/PLAN.md) §2 (application) and §3 (collector).
Decisions and their rationale: [engineering-inputs/adr/](engineering-inputs/adr/).

## Two systems, one repository, separate data

```
devtrace-ai/ (this repo)                     ../engineering-data/ (NOT in this repo)
├─ backend/   System A API (FastAPI)          ├─ raw/         verbatim source output
├─ frontend/  System A UI (React)             ├─ normalized/  JSONL records by type
├─ collector/ System B package                ├─ state/       incremental cursors
├─ scripts/   CLIs                            ├─ validation/  reports
└─ engineering-inputs/ REQ, ADR, TASK, DEF    └─ batches/     approved, checksummed exports
```

Application data (PostgreSQL, Qdrant, uploaded files) and engineering-dataset records never
share storage. See ADR-0002 for why dataset output sits outside the repository.

## System A — runtime view

```
React SPA ──REST/SSE──▶ FastAPI ──▶ services ──▶ repositories ──▶ PostgreSQL
                           │            ├──▶ rag (loaders, chunker, embedder) ──▶ Qdrant
                           │            ├──▶ agents/workflows (LangGraph)
                           │            └──▶ evaluation
                           └──▶ LLM provider (Claude default | OpenAI | fake)
```

Layering rule: `api → services → repositories → database`. Routers hold no business logic;
repositories hold no business rules. Providers sit behind protocols so tests run offline (ADR-0003).

## System B — collection pipeline

```
collect_all → [git, inputs, tests, docs, issues, prs, reviews, ci, security, benchmarks]
            → raw/ → normalize → upsert by record_id → link pass → redaction scan
            → validate → (owner approval) → package batches
```

## Status

| Component | Milestone | State |
|---|---|---|
| Repo foundation, docs, hooks, infra | M0 | done (PR pending review) |
| Collector core | M1 | not started |
| Backend | M2–M6 | not started |
| Frontend | M7 | not started |
