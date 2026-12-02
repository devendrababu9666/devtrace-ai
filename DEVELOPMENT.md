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
2. Creates a virtualenv and installs `requirements-dev.txt` (which includes
   `requirements-collector.txt`). Location: `$DEVTRACE_VENV` if set, else `.venv/`; on Windows
   with long paths disabled and a deep checkout it uses `~/.venvs/<repo-name>` instead, because
   pip fails past 260 characters. On the current development machine it is `~/.venvs/devtrace-ai`.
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

## Engineering dataset collector (M1)

Code: `collector/` package; command-line entry points in `scripts/`. Collection only reads the
repository (git `rev-list`, `show`, `diff-tree`, `for-each-ref`, `log`, `status`, `cat-file`); it
never commits, checks out or rewrites anything.

```powershell
python scripts/run_tests.py            # run pytest and keep JUnit + commit/worktree metadata in reports/runs/
python scripts/collect_all.py          # git + inputs + docs + tests, then metadata, validation, summary
python scripts/validate_dataset.py     # re-validate without collecting
```

Single collectors: `collect_git_history.py`, `collect_engineering_inputs.py` (inputs, defect
evidence logs, documentation), `collect_test_results.py`. All accept `--repo`, `--data-dir`,
`--reports-dir` and `--no-validate`.

| Output (under the dataset folder) | Contents |
|---|---|
| `normalized/*.jsonl` | Records, one file per type |
| `raw/` | Verbatim source output (git, JUnit, uncommitted input files) |
| `metadata/collection_summary.md` | Human-readable summary of the latest run |
| `metadata/collection-<ts>.json` | Run log: counts per collector, errors, notes |
| `metadata/dataset_metadata.json` | Totals computed from records |
| `validation/` | Validation, duplicate and security reports |

Exit codes: 0 = every collector succeeded and validation passed; 1 = collector errors or validation
errors (all listed in the output and the summary); 2 = could not start (e.g. not a git repository).

Re-running is safe: record ids are deterministic, unchanged records are left byte-identical, and
diffs of already-collected commits are not regenerated.

Optional: `DEVTRACE_SENSITIVE_TERMS` (comma-separated) adds names the scanner should flag, e.g. a
former employer or client name.

**Windows long paths.** File I/O in the collector goes through `collector.common.fs_path()`,
which adds the `\\?\` prefix so paths over 260 characters work without changing system settings
(DEF-0002).
