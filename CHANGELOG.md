# Changelog

All notable changes to ClaimTrace are documented here.

---

## [Unreleased]

### Phase 0 — Contracts
- Full Pydantic v2 model suite (§7): Claim, RawSource, RankedSource, EvidenceMetrics, ClaimVerdict, VerificationResult, LLMProvider Protocol
- FastAPI skeleton: /health, /ready, /metrics, POST /api/verify (501 stub)
- LLM provider abstraction: GeminiProvider (full), AnthropicProvider (stub §22.1)
- Domain credibility tier table (§9.1), recency penalty system (§9.2)
- In-process LRU cache, token-bucket rate limiter, structured JSON logging
- Prometheus metrics exposition
- GitHub Actions CI pipeline (§19.1)
- Render free-tier deployment config (§15.2)
