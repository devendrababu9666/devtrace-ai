# Data & License Review

Working register for the owner and legal counsel. Nothing here is a legal opinion.
Status values: `open`, `resolved`, `n/a`.

## Categories

| Category | Owner / license | Included in dataset export? | Status |
|---|---|---|---|
| Original source code (this repo) | Owner, proprietary | Yes (code changes, git bundle) | open — owner legal name pending |
| AI-generated content (code, docs, commit text) | See "AI provider terms" below | Yes, labelled `ai_agent` per `authorship_policy` in docs/OWNERSHIP_MANIFEST.json (records before DEF-0009 said `human_with_ai`) | **open** |
| Third-party dependencies | Their own licenses | No — referenced by name/version only | open — inventory generated from M2 |
| Synthetic test fixtures | Owner (self-authored) | Yes, labelled `synthetic_fixture` | n/a until created |
| Sample documents for RAG tests | Must be self-written or public domain / permissive | Only if license allows | n/a until created |
| GitHub issue / PR / review text | Owner and AI agent only (no outside contributors) | Yes | open |
| Personal data (names, emails) | Contributors | Pseudonymised | open — redaction from M10 |

## AI provider terms (open — needs counsel)

The dataset's likely buyers will use it to train or evaluate AI models. Content
produced with AI tools (Anthropic Claude; OpenAI if used) is subject to those
providers' terms, which may restrict using outputs to develop competing models.
Before any commercial offer, counsel should confirm:

1. Whether the owner may license AI-generated outputs for model training by a third party.
2. Whether any restriction passes to the buyer, and how to disclose it.
3. Copyright status of AI-generated portions in the relevant jurisdictions.

## Third-party dependency inventory

Generated automatically once dependencies exist (`pip-licenses`, `license-checker`).
