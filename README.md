# ClaimTrace

**Real-time factual claim verification as a Chrome extension.**

Highlight any text on a webpage → ClaimTrace decomposes it into ≤6 falsifiable claims → retrieves and ranks evidence → detects conflicts and context gaps → synthesises a verdict (VERIFIED / FALSE / DISPUTED / MISLEADING_CONTEXT / UNVERIFIABLE) → renders a sidebar.

Stack: Python 3.12 · FastAPI · Google Gemini 2.0 Flash · Serper / Brave Search · React 18 + Vite · Chrome MV3 · Render Free Tier · $0 marginal cost within free-tier quotas.

---

## Setup

```bash
# 1. Clone and install
git clone https://github.com/Samarth-RK/ClaimTrace.git
cd ClaimTrace
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Edit .env: add GEMINI_API_KEY, SERPER_API_KEY, ALLOWED_EXTENSION_ORIGIN

# 3. Run
uvicorn app.main:app --reload --port 8000

# 4. Verify
curl http://localhost:8000/health
curl http://localhost:8000/ready
```

## Tests

```bash
pytest tests/unit/ -v
pytest tests/unit/ --cov=app --cov-report=term-missing
```

## Architecture

See `docs/ClaimTrace_Final_Engineering_Specification_v3.0.md` for the full spec.

Six-agent pipeline: ClaimExtraction → EvidenceRetrieval → EvidenceRanking → (ContextAnalysis ‖ IntraConflict) → CrossReference → VerdictSynthesis.

All LLM calls go through `app/utils/llm.py` + `app/utils/providers/`. Switching providers is a config change (`LLM_PROVIDER=anthropic`), not a code change.
