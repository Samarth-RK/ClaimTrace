# ClaimTrace — Phase 1 Verification and Audit Artifact

**Phase:** 1 — Claim Extraction  
**Status:** COMPLETE  
**Spec version:** ClaimTrace SRS v3.0  
**Relevant spec sections:** §8.1, FR-9, FR-10, FR-11, FR-12  
**Gate tests:** UT-CEA-01…10, AC-3, AC-6, AC-19  
**Branch:** phase1  
**Commit:** `4d3162b` (format fix) on top of `2840391` (implementation)

---

## 1. Scope

Phase 1 delivers one agent: **ClaimExtractionAgent** (`app/agents/claim_extraction.py`).

Its job is to receive raw highlighted text from the user and return a list of up to 6 typed, falsifiable factual claims — each with a verbatim span that can be located in the original text. It is the first stage in the pipeline and gates everything downstream: no claim, no verification.

---

## 2. Files Delivered

| File                             | Purpose                                                   |
|----------------------------------|-----------------------------------------------------------|
| `app/agents/claim_extraction.py` | Agent implementation — `extract_claims()` public function |
| `tests/unit/test_extraction.py`  | 10 unit tests (UT-CEA-01…10), all LLM calls mocked        |

No new models were added in Phase 1 — all required types (`Claim`, `ClaimType`, `LLMMessage`, `LLMProvider`, `LLMRole`) were already defined in `app/models.py` during Phase 0.

---

## 3. Architecture

The agent exposes a single public async function:

```python
async def extract_claims(
    highlighted_text: str,
    provider: LLMProvider,
) -> list[Claim] | Literal["language_not_supported"]
```

The `provider` is injected by the orchestrator — the agent never calls `get_llm_provider()` itself. This keeps vendor SDK imports out of agents entirely (import-linter enforces this boundary).

### 3.1 Processing Pipeline (6 steps)

```
highlighted_text
      │
      ▼
Step 1: Regex pre-filter (deterministic)
  → Split into sentences on ". ", "! ", "? "
  → Drop any sentence matching opinion/prediction markers
  → If all sentences dropped → return [] immediately (no LLM call)
      │
      ▼
Step 2: Language detection gate (deterministic)
  → call is_english(highlighted_text, threshold=0.9)
  → Texts < 40 chars skip this gate (too short for reliable detection)
  → If non-English → return "language_not_supported" immediately (no LLM call)
      │
      ▼
Step 3: LLM extraction call
  → Build list[LLMMessage] (SYSTEM + USER) — no vendor formatting
  → call_llm_with_retry(parse_json=True, temperature=0.2)
  → LLMParseError caught → return [] (graceful degradation)
      │
      ▼
Step 4: Hallucination guard — verbatim_span validation
  → For each claim in LLM JSON: original_text.find(verbatim_span)
  → Returns -1 → claim silently dropped, warning logged
      │
      ▼
Step 5: Pydantic validation + UUID assignment
  → Each surviving claim parsed into Claim model
  → id = uuid4(), verifiable = True
  → Invalid ClaimType or field validation errors → claim dropped, warning logged
      │
      ▼
Step 6: Max-6 hard cap + return
  → validated[:6] — first 6 by order of appearance
  → Returns list[Claim] (may be empty)
  → Outer try/except ensures never raises to caller
```

---

## 4. Opinion/Prediction Marker List

The following tokens trigger sentence removal in Step 1 (whole-word, case-insensitive regex):

`should`, `ought`, `believe`, `feel`, `will`, `would`, `predict`, `think`, `hope`, `expect`, `opinion`, `suggest`, `argue`, `claim that`

These are evaluated per sentence. A sentence is removed only if it contains at least one of these markers. Sentences without any marker pass through unchanged.

---

## 5. LLM Prompt Design

**System prompt** instructs the model to:
- Return a JSON array only (no markdown, no preamble)
- Each element: `{ "text", "type", "verbatim_span" }`
- Max 6 claims; prefer most specific (concrete entities, quantities, dates)
- `verbatim_span` must be an exact word-for-word substring of the input

**User prompt** wraps `filtered_text` (post-Step-1) in `<text>...</text>` delimiters per NFR-20 (untrusted user text always delimited).

**Temperature:** 0.2 (first attempt). `call_llm_with_retry` automatically retries at 0.0 on JSON parse failure (NFR-7, NFR-8a).

---

## 6. Failure Modes and Handling

| Failure                              | Behaviour                                                                                                                                 |
|--------------------------------------|-------------------------------------------------------------------------------------------------------------------------------------------|
| All sentences are opinion/prediction | Return `[]` immediately; LLM never called                                                                                                 |
| Non-English input (≥40 chars)        | Return `"language_not_supported"`; LLM never called                                                                                       |
| LLM provider error (429, 5xx)        | `call_llm_with_retry` retries once at temp 0.0 after 250ms; second failure propagates as exception → outer `except` catches → return `[]` |
| LLM returns malformed JSON           | `LLMParseError` raised by `call_llm_with_retry` → caught → return `[]`                                                                    |
| `verbatim_span` not in original text | Claim silently dropped; warning logged                                                                                                    |
| Invalid `ClaimType` value from LLM   | Pydantic validation error → claim dropped; warning logged                                                                                 |
| Any unhandled exception              | Outer `except Exception` → `logger.exception` → return `[]`                                                                               |

The agent **never raises** to its caller. All failure paths return either `[]` or `"language_not_supported"`.

---

## 7. Import Boundary Compliance

The agent imports only:
- `app.models` — `Claim`, `ClaimType`, `LLMMessage`, `LLMProvider`, `LLMRole`
- `app.utils.llm` — `call_llm_with_retry`, `LLMParseError`
- `app.utils.text` — `is_english`
- Standard library: `json`, `logging`, `re`, `uuid`, `typing`

No vendor SDK (`google.generativeai`, `anthropic`) is imported. The import-linter `Vendor LLM SDKs only in providers` contract passes.

---

## 8. Test Coverage Map

| Test ID   | Spec reference          | What it proves                                                                   |
|-----------|-------------------------|----------------------------------------------------------------------------------|
| UT-CEA-01 | §8.1, FR-11             | 3 factual + 2 opinion sentences → 3 claims returned; `verifiable=True` on all    |
| UT-CEA-02 | §8.1, FR-10             | 8 valid claims from LLM → hard cap returns exactly 6                             |
| UT-CEA-03 | §8.1, FR-9              | Opinion-only text → `[]` returned; `call_llm_with_retry` never called            |
| UT-CEA-04 | §8.1, FR-12             | LLM returns span absent from original text → all claims dropped, result is empty |
| UT-CEA-05 | §8.1, FR-12, AC-3, AC-6 | Valid spans → `str.find() != -1` for every returned claim                        |
| UT-CEA-06 | §8.1, AC-19             | French text → `"language_not_supported"`; LLM never called                       |
| UT-CEA-07 | §8.1, FR-3 boundary     | 2,000-char text processes normally (length gate is in content.js, not here)      |
| UT-CEA-08 | §8.1, §7.1              | Economic claim → `ClaimType.ECONOMIC` correctly parsed                           |
| UT-CEA-09 | §8.1, §7.1              | Historical claim → `ClaimType.HISTORICAL` correctly parsed                       |
| UT-CEA-10 | §8.1, NFR-7             | `LLMParseError` from retry exhaustion → graceful `[]` returned                   |

All 10 tests mock at the `call_llm_with_retry` boundary. No real API calls. Suite completes in < 2 s.

---

## 9. Acceptance Criteria Status

| AC    | Requirement                                                                    | Result                                                                                                   |
|-------|--------------------------------------------------------------------------------|----------------------------------------------------------------------------------------------------------|
| AC-3  | `verbatim_span` found in 100% of extracted claims across all fixture texts     | PASS — UT-CEA-05 verifies `str.find() != -1`; UT-CEA-04 verifies invalid spans are dropped before output |
| AC-6  | 0 claims with unfound `verbatim_span` survive to pipeline                      | PASS — Step 4 drops all claims where `str.find() == -1`                                                  |
| AC-19 | Non-English fixture text returns `language_not_supported` without invoking LLM | PASS — UT-CEA-06 asserts return value and `assert_not_called()` on mock                                  |

---

## 10. CI Gate Results (Phase 1)

All 7 CI jobs must pass. Results at commit `4d3162b`:

| Job         | Command                                               | Result                                                            |
|-------------|-------------------------------------------------------|-------------------------------------------------------------------|
| lint        | `ruff check app/ tests/`                              | PASS                                                              |
| lint        | `ruff format --check app/ tests/`                     | PASS (fixed in `4d3162b` — original commit had formatting issues) |
| imports     | `lint-imports --config .importlinter`                 | PASS — 2 contracts kept, 0 broken                                 |
| typecheck   | `mypy app/ --ignore-missing-imports`                  | PASS — 0 errors in 23 source files                                |
| unit        | `pytest tests/unit/ --cov=app --cov-fail-under=35 -v` | PASS — 29/29 tests                                                |
| integration | `pytest tests/integration/ -v`                        | PASS (placeholder)                                                |
| contract    | `pytest tests/contract/ -v`                           | PASS (placeholder)                                                |

**Note on the lint failure:** The initial Phase 1 commit (`2840391`) failed `ruff format --check` because the new files were written with non-ruff-standard formatting (trailing whitespace style, import ordering). Commit `4d3162b` applied `ruff format` to both files and resolved the issue. No logic was changed.

---

## 11. Known Limitations

- **Language detection on short texts:** Texts shorter than 40 characters skip the `langdetect` gate entirely and are treated as English. This is per-spec (§8.1: "Texts < 40 chars skip langdetect and proceed").
- **Opinion marker list is fixed:** The regex list is not configurable at runtime. Adding new markers requires a code change.
- **`will` / `would` filter:** These markers are broad — a sentence like "The rate will be reported tomorrow" is filtered as predictive. This is intentional per §8.1 but can produce false negatives on sentences that mix fact and future tense.
- **No orchestrator integration yet:** `extract_claims()` is implemented and tested, but not wired into `orchestrator.py`. That happens at Phase 6 when the full pipeline assembles.

---

## 12. Regression Checks for Future Phases

Before closing any future phase, verify these Phase 1 invariants still hold:

```bash
# All 10 CEA tests still pass
python -m pytest tests/unit/test_extraction.py -v

# Import boundary not violated by new code
lint-imports --config .importlinter

# Agent still importable
python -c "from app.agents.claim_extraction import extract_claims; print('OK')"

# No ruff violations introduced
ruff check app/ tests/ && ruff format --check app/ tests/
```
