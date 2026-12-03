---
id: ADR-0003
type: adr
title: Pluggable LLM and embedding providers with offline fakes
status: accepted
date: 2026-12-02
deciders: [owner, claude-code]
supersedes: null
---
## Context
The platform must support Anthropic Claude and OpenAI. Anthropic offers no embeddings API.
No API keys are configured in the development environment, and tests must be deterministic.

## Decision
Define `LLMProvider` and `EmbeddingProvider` protocols. Implementations:
- LLM: `anthropic` (default when a key is present), `openai`, `fake`.
- Embeddings: `local` (fastembed, small ONNX model; default), `openai`, `fake`.
Provider selection is configuration-only. Tests use `fake` providers.

## Consequences
- The whole app and test suite run without keys or network.
- Embedding dimension depends on provider; Qdrant collections are named per model + dimension.
