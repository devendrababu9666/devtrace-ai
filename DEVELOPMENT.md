# Development

## Prerequisites

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.12+ | `py -3.12` on Windows |
| Node.js | 24.x | from M7 |
| Docker Desktop | 29.x with Compose v5 | must be running for `infra/` services |
| Git | 2.4x+ | |
| GitHub CLI | 2.x | authenticated, for GitHub collectors |

## First-time setup

```powershell
python scripts/initialize_project.py
```

This (idempotently):
1. Points git at the versioned hooks in `.githooks/` (`core.hooksPath`).
2. Creates `.venv/` and installs `requirements-dev.txt`.
3. Creates the dataset output folder outside the repo (default `../engineering-data`,
   override with `DEVTRACE_DATA_DIR`).
4. Copies `.env.example` to `.env` if `.env` does not exist.
5. Sets `core.longpaths=true` (Windows): with a deeply nested checkout, `git add` failed with
   `Filename too long` on ADR files during M0; this setting lifts git's 260-character limit.
6. Reports which required tools are present.

## Services

```powershell
docker compose --env-file .env -f infra/docker-compose.yml up -d
docker compose --env-file .env -f infra/docker-compose.yml ps
```

| Service | Image | Port |
|---|---|---|
| PostgreSQL | `postgres:18.7` | 5432 |
| Qdrant | `qdrant/qdrant:v1.20.3` | 6333 (HTTP), 6334 (gRPC) |
| Redis | `redis:8.8.4` | 6379 |

Credentials come from `.env` (see `.env.example`). Default dev values are for local use only.

## Configuration

All configuration is environment-driven (`.env`). LLM keys are optional: without them the
app uses deterministic fake providers.
