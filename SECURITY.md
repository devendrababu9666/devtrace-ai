# Security

## Secrets

- Secrets live only in a local `.env` (git-ignored). `.env.example` lists the variable names with empty values.
- A pre-commit hook (`.githooks/pre-commit` → `scripts/hooks/scan_staged_secrets.py`) blocks commits
  whose staged changes contain likely credentials: API keys (`sk-`, `sk-ant-`, GitHub `gh?_`, AWS `AKIA`),
  private key blocks, JWTs and `password=`-style assignments with literal values.
- CI runs the same scan over the full diff of every pull request.
- If a secret is ever committed: rotate it first, then remove it in a new commit. `main` history
  is not rewritten (see DATASET_PROVENANCE.md); the leaked value is recorded as a security finding
  and redacted from dataset exports.

## Dataset handling

- Collected records pass a secrets + personal-data scan before packaging.
- Records with `redaction.status = needs_review` block export.
- Every export batch requires a recorded owner approval.

## Application security (from M2)

Argon2 password hashing, short-lived JWT access tokens with refresh rotation, role-based access
(`admin`, `editor`, `viewer`), per-document ACLs enforced in both PostgreSQL queries and Qdrant
filters, upload size/type limits, audit log. Static analysis (bandit) and dependency audits
(pip-audit, npm audit) run in CI from M8.

## Reporting

Report suspected vulnerabilities privately to the repository owner via a GitHub private
security advisory. Do not open public issues for vulnerabilities.
