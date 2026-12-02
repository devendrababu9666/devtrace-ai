# DevTrace AI

Enterprise AI document-intelligence platform (System A) plus an engineering
dataset collector (System B) that records how the platform itself is built.

**Status:** Milestone M0 (foundation). No application code yet.
See [docs/PLAN.md](docs/PLAN.md) for the approved architecture and milestones.

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | FastAPI service (from M2) |
| `frontend/` | React + TypeScript + Vite UI (from M7) |
| `collector/` | Engineering dataset collector package (from M1) |
| `scripts/` | Command-line entry points (`initialize_project.py`, collectors, validation) |
| `engineering-inputs/` | Requirements, ADRs and tasks — the hand-written inputs the dataset traces from |
| `docs/` | Plan, ownership manifest, ADR index |
| `infra/` | Docker Compose for PostgreSQL, Qdrant, Redis |

Dataset **output** is written outside this repository (default `../engineering-data/`),
so collection runs never create commits that would themselves be collected.

## Quick start (M0)

```powershell
python scripts/initialize_project.py
docker compose --env-file .env -f infra/docker-compose.yml up -d
python -m pytest
```

## Documentation

[ARCHITECTURE](ARCHITECTURE.md) · [DEVELOPMENT](DEVELOPMENT.md) · [TESTING](TESTING.md) ·
[CONTRIBUTING](CONTRIBUTING.md) · [SECURITY](SECURITY.md) · [DATASET_SCHEMA](DATASET_SCHEMA.md) ·
[DATASET_PROVENANCE](DATASET_PROVENANCE.md) · [DATA_LICENSE_REVIEW](DATA_LICENSE_REVIEW.md)

## License

Proprietary — see [LICENSE](LICENSE).
