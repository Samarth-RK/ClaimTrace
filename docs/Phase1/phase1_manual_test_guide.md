# Phase 1 — Manual Test Guide

**Phase:** 1 — Claim Extraction  
**Prerequisites:** Phase 0 passing locally (see `docs/phase0_manual_test_guide.md`)

This guide lets you verify every Phase 1 requirement by running commands yourself. Follow sections in order. All commands run from the project root (`C:\Claude\ClaimTrace`).

---

## 0. Setup

### 0.1 Activate the virtual environment

**Windows (PowerShell):**
```powershell
.\.venv\Scripts\Activate.ps1
```

**Windows (CMD):**
```cmd
.venv\Scripts\activate.bat
```

Confirm Python is the venv one:
```powershell
python --version       # should be 3.11.x or 3.12.x
which python           # should point inside .venv\
```

### 0.2 Confirm Phase 0 baseline still passes

```bash
python -m pytest tests/unit/test_models.py tests/unit/test_domain_tiers.py tests/unit/test_recency.py -q
```

Expected: `19 passed`

---

## 1. Import Smoke Test

Verify the agent imports without errors:

```bash
python -c "from app.agents.claim_extraction import extract_claims; print('agent imports OK')"
```

Expected output: `agent imports OK`

If this fails, there is a broken import or syntax error in the agent file.

---

## 2. Full Phase 1 Unit Test Suite

Run all 10 UT-CEA tests with verbose output:

```bash
python -m pytest tests/unit/test_extraction.py -v
```

Expected output (all 10 green):
```
tests/unit/test_extraction.py::test_cea_01_three_claims_two_opinions PASSED
tests/unit/test_extraction.py::test_cea_02_max_six_claims PASSED
tests/unit/test_extraction.py::test_cea_03_opinion_only_no_llm_call PASSED
tests/unit/test_extraction.py::test_cea_04_invalid_verbatim_span_dropped PASSED
tests/unit/test_extraction.py::test_cea_05_valid_verbatim_spans PASSED
tests/unit/test_extraction.py::test_cea_06_non_english_language_not_supported PASSED
tests/unit/test_extraction.py::test_cea_07_two_thousand_chars PASSED
tests/unit/test_extraction.py::test_cea_08_economic_type PASSED
tests/unit/test_extraction.py::test_cea_09_historical_type PASSED
tests/unit/test_extraction.py::test_cea_10_malformed_json_graceful_degradation PASSED

10 passed in Xs
```

Zero failures permitted before Phase 2.

---

## 3. Individual Acceptance Criteria Checks

### AC-3 + AC-6 — verbatim_span validation (hallucination guard)

These two tests specifically exercise the `str.find()` guard:

```bash
python -m pytest tests/unit/test_extraction.py -v -k "cea_04 or cea_05"
```

- **UT-CEA-04** — LLM returns a span that does NOT exist in the input → result must be `[]`
- **UT-CEA-05** — LLM returns valid spans → `text.find(claim.verbatim_span) != -1` for every claim

Expected: `2 passed`

### AC-19 — Non-English returns `language_not_supported`, no LLM call

```bash
python -m pytest tests/unit/test_extraction.py -v -k "cea_06"
```

Expected: `1 passed`  
This test asserts both the return value and that `call_llm_with_retry` was never invoked.

### Implicit AC-3 prerequisite — opinion-only → empty, no LLM call

```bash
python -m pytest tests/unit/test_extraction.py -v -k "cea_03"
```

Expected: `1 passed`  
Confirms the regex pre-filter gate prevents bad input from ever reaching the LLM.

---

## 4. Full Unit Suite (Phase 0 + Phase 1 combined)

```bash
python -m pytest tests/unit/ -v
```

Expected: `29 passed` (19 Phase 0 + 10 Phase 1)

---

## 5. Code Quality Checks

### Ruff lint (no violations)

```bash
ruff check app/ tests/
```

Expected: `All checks passed!`

### Ruff format (no unformatted files)

```bash
ruff format --check app/ tests/
```

Expected: `X files already formatted` (no "Would reformat" lines)

If you see "Would reformat", run `ruff format app/ tests/` and re-commit.

### mypy type check

```bash
mypy app/ --ignore-missing-imports
```

Expected: `Success: no issues found in N source files`

---

## 6. Import Boundary Check

Verify no vendor SDK was accidentally imported inside the agent:

```bash
lint-imports --config .importlinter
```

Expected:
```
Contracts: 2 kept, 0 broken.
```

If any contract is "broken", check that `app/agents/claim_extraction.py` does not contain `import google` or `import anthropic`.

---

## 7. Functional Behaviour — Interactive Python Tests

These let you exercise the logic directly without pytest. They run synchronously via `asyncio.run`.

### 7.1 Regex pre-filter: opinion sentences removed

```python
python -c "
from app.agents.claim_extraction import _pre_filter_sentences
text = 'The unemployment rate fell to 3.7%. I think the economy is doing well. CO2 reached 421 ppm.'
print(repr(_pre_filter_sentences(text)))
"
```

Expected: The sentence containing "I think" is absent from the output.

### 7.2 Language detection gate

```python
python -c "
from app.utils.text import is_english
print(is_english('The unemployment rate fell to 3.7% in October 2023.'))   # True
print(is_english('Le taux de chômage a chuté à 3,7% en octobre 2023. Les niveaux de CO2 ont atteint 421 ppm.'))  # False
"
```

Expected: `True` then `False`

### 7.3 Opinion-only text → empty list (no real LLM needed)

```python
python -c "
import asyncio
from unittest.mock import AsyncMock
from app.agents.claim_extraction import extract_claims
from app.models import LLMProvider

mock = AsyncMock(spec=LLMProvider)
mock.name = 'mock'
result = asyncio.run(extract_claims('I think we should do more. I believe this will happen.', mock))
print('Result:', result)
print('LLM called:', mock.generate.called)
"
```

Expected:
```
Result: []
LLM called: False
```

### 7.4 Non-English text → `language_not_supported` (no real LLM needed)

```python
python -c "
import asyncio
from unittest.mock import AsyncMock
from app.agents.claim_extraction import extract_claims
from app.models import LLMProvider

mock = AsyncMock(spec=LLMProvider)
mock.name = 'mock'
result = asyncio.run(extract_claims(
    'Le taux de chomage a chute en octobre 2023. Les niveaux de CO2 ont atteint 421 ppm en 2023.',
    mock
))
print('Result:', result)
print('LLM called:', mock.generate.called)
"
```

Expected:
```
Result: language_not_supported
LLM called: False
```

### 7.5 verbatim_span hallucination guard

```python
python -c "
import asyncio, json
from unittest.mock import AsyncMock, patch
from app.agents.claim_extraction import extract_claims
from app.models import LLMProvider, LLMResponse

mock_provider = AsyncMock(spec=LLMProvider)
mock_provider.name = 'mock'

bad_response = LLMResponse(
    content='[{\"text\":\"Some claim.\",\"type\":\"economic\",\"verbatim_span\":\"HALLUCINATED SPAN\"}]',
    provider='mock', model='test', input_tokens=10, output_tokens=10
)

async def run():
    with patch('app.agents.claim_extraction.call_llm_with_retry', return_value=bad_response):
        result = await extract_claims('The unemployment rate fell to 3.7%.', mock_provider)
    print('Claims returned:', len(result))

asyncio.run(run())
"
```

Expected: `Claims returned: 0`

---

## 8. Live Integration Test (requires real API keys)

This section requires a valid `GEMINI_API_KEY` in your `.env`. Skip if you don't have one.

### 8.1 Copy and populate `.env`

```bash
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=AIza...
```

### 8.2 Run a live extraction

```python
python -c "
import asyncio
from dotenv import load_dotenv
load_dotenv()
from app.utils.llm_provider import get_llm_provider
from app.agents.claim_extraction import extract_claims

provider = get_llm_provider()

text = (
    'The unemployment rate fell to 3.7% in October 2023. '
    'I think the economy is improving. '
    'Global CO2 levels reached 421 ppm in 2023. '
    'The Fed raised interest rates 11 times between 2022 and 2023.'
)

async def run():
    result = await extract_claims(text, provider)
    if isinstance(result, list):
        print(f'Claims extracted: {len(result)}')
        for c in result:
            print(f'  [{c.type.value}] {c.text}')
            print(f'           span: \"{c.verbatim_span}\"')
            found = text.find(c.verbatim_span) != -1
            print(f'           span in original: {found}')
    else:
        print(f'Result: {result}')

asyncio.run(run())
"
```

Expected (exact claims may vary, but):
- 2–3 claims returned (the opinion sentence filtered out)
- All `span in original: True`
- Types include `economic` and/or `scientific`

---

## 9. Coverage Check

```bash
python -m pytest tests/unit/ --cov=app --cov-report=term-missing --cov-fail-under=35
```

Expected: coverage ≥ 35% (Phase 0 baseline; target rises to 85% at Phase 9). No `FAILED`.

---

## 10. Cleanup Verification

Confirm no vendor SDK was accidentally imported anywhere in agents/:

```bash
# Should print nothing (no matches)
grep -r "import google" app/agents/
grep -r "import anthropic" app/agents/
```

Expected: no output from either command.

---

## Summary Checklist

Run this checklist in order. Every item must pass before Phase 2 begins.

- [ ] `python -c "from app.agents.claim_extraction import extract_claims; print('OK')"` → `OK`
- [ ] `python -m pytest tests/unit/test_extraction.py -v` → 10 passed
- [ ] `python -m pytest tests/unit/ -v` → 29 passed
- [ ] `python -m pytest tests/unit/test_extraction.py -v -k "cea_04 or cea_05"` → 2 passed (AC-3, AC-6)
- [ ] `python -m pytest tests/unit/test_extraction.py -v -k "cea_06"` → 1 passed (AC-19)
- [ ] `ruff check app/ tests/` → All checks passed
- [ ] `ruff format --check app/ tests/` → all formatted
- [ ] `mypy app/ --ignore-missing-imports` → no errors
- [ ] `lint-imports --config .importlinter` → 2 kept, 0 broken
- [ ] Interactive test 7.3 → `Result: []`, `LLM called: False`
- [ ] Interactive test 7.4 → `Result: language_not_supported`, `LLM called: False`
- [ ] Interactive test 7.5 → `Claims returned: 0`
