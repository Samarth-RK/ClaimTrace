# LLM API — Limitations, Paid Plan Options, and Recommendation

## Current Situation (Free Tier)

The app currently runs on **Gemini 2.5 Flash free tier** (`LLM_PROVIDER=gemini`,
`GEMINI_MODEL=gemini-2.5-flash`).

### Hard limits on free tier

| Constraint                | Free tier value | Effect in ClaimTrace                                                                                                                                                                                                          |
|---------------------------|-----------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| RPM (requests per minute) | ~10 RPM         | The provider's token bucket (`GEMINI_RPM_LIMIT=10`) queues excess calls. With 6 claims × ~3 LLM calls each = 18 calls/pipeline, a single verify request already saturates the bucket. A second concurrent request would wait. |
| TPD (tokens per day)      | ~1M tokens      | Roughly 100–200 verify requests before the daily quota resets at midnight PT.                                                                                                                                                 |
| Model family lock         | 2.5 family only | Gemini 2.0 family has `limit: 0` on newer AI Studio keys — completely unusable free.                                                                                                                                          |
| Latency on free tier      | Higher jitter   | Free tier gets lower QoS than paid; Serper queries (1.8 s RTT locally) + slower model responses stress the §13.2 timeout budgets (2 s Serper soft, 1.5 s stage soft).                                                         |

### What happens when limits hit

- **RPM exceeded**: Gemini returns 429 `RESOURCE_EXHAUSTED`. During claim extraction
  this now surfaces as a 503 `llm_unavailable` to the user. During ranking/context/verdict
  agents it degrades the individual claim to UNVERIFIABLE.
- **TPD exhausted**: same 429 behaviour, but lasts until midnight PT reset.
- **Local timeout issue (D-3, resolved v1.1.0)**: previously the 2 s Serper soft budget
  dropped ALL results even when 2/3 queries succeeded. Fixed by `_gather_within()`.
  Budgets are now env-configurable via `app/utils/timeouts.py`.

---

## Paid Plan Options

> Note: pricing figures below are as of the last knowledge update (Aug 2025) and may
> have changed. Always verify at the provider's pricing page before committing.

### Option 1 — Gemini 2.5 Flash (Pay-as-you-go) ✅ RECOMMENDED

**Why this is the best pick for ClaimTrace:**
- Zero code changes. The existing `GeminiProvider` in `app/utils/providers/gemini_provider.py`
  works as-is. Just enable billing on the Google AI Studio / Google Cloud project.
- `GEMINI_RPM_LIMIT` in `.env` can be raised to 1000+ RPM (paid tier limit is much higher).
- Per-token cost is extremely low.

**Pricing (approximate):**

| Input               | Output             |
|---------------------|--------------------|
| ~$0.075 / 1M tokens | ~$0.30 / 1M tokens |

A single ClaimTrace verify call uses roughly:
- Claim extraction: ~500 input + ~200 output tokens
- Per claim (ranking + context + intra-conflict): ~1,500 input + ~300 output tokens
- Cross-reference + verdict: ~2,000 input + ~400 output tokens
- **Total for a 3-claim verify: ~8,000 tokens combined**

At those rates, **~$0.003 per request** (under half a cent). You'd need 300+ requests
to spend $1. For personal or low-volume use, the monthly bill would likely be < $1–2.

**Rate limits on paid:**
- 1,000 RPM (vs 10 free)
- 4M tokens/minute
- No daily token cap

**Config change needed:**
```
# .env or Render dashboard
GEMINI_MODEL=gemini-2.5-flash
GEMINI_RPM_LIMIT=500        # or higher — the GeminiProvider bucket will respect it
```
Enable billing at: console.cloud.google.com → APIs & Services → Credentials → your key's project.

---

### Option 2 — Gemini 2.5 Flash-Lite (Pay-as-you-go)

Faster and cheaper than 2.5 Flash, slightly lower quality on complex reasoning.

| Input              | Output             |
|--------------------|--------------------|
| ~$0.02 / 1M tokens | ~$0.08 / 1M tokens |

**~$0.001 per request.** At this price accuracy trade-off is the question — fine for
simple factual claims, may underperform on nuanced political/medical content where the
verdict reasoning matters. Good option if you're running high volume and want to minimise cost.

Config: `GEMINI_MODEL=gemini-2.5-flash-lite`

---

### Option 3 — Anthropic Claude Haiku 4.5

Very fast and cheap. The `AnthropicProvider` stub already exists in
`app/utils/providers/anthropic_provider.py` — it just needs implementation (the
`generate()` method filled in using the `anthropic` SDK, following the same interface
as `GeminiProvider`).

| Input              | Output             |
|--------------------|--------------------|
| ~$0.08 / 1M tokens | ~$0.40 / 1M tokens |

**~$0.004 per request** — similar cost to Gemini 2.5 Flash paid.

Claude models tend to follow structured JSON instructions very reliably, which matters
for ClaimTrace's JSON-mode LLM calls (ranking, conflict detection, verdict).

**What needs doing:** implement `AnthropicProvider.generate()` in
`app/utils/providers/anthropic_provider.py`, then set `LLM_PROVIDER=anthropic`.

---

### Option 4 — Gemini 2.5 Pro (Pay-as-you-go)

Highest quality reasoning in the Gemini family. Noticeably better on complex multi-step
claims, ambiguous medical/scientific content, and conflict arbitration.

| Input              | Output              |
|--------------------|---------------------|
| ~$1.25 / 1M tokens | ~$10.00 / 1M tokens |

**~$0.05–0.10 per request** — 15–30× more expensive than Flash. Hard to justify unless
you are finding Flash consistently produces wrong verdicts on complex claims.

---

## Summary Comparison

| Option                     | Cost/request | Code changes   | Quality   | Rate limits       |
|----------------------------|--------------|----------------|-----------|-------------------|
| Gemini 2.5 Flash paid      | ~$0.003      | None           | Very good | 1000 RPM          |
| Gemini 2.5 Flash-Lite paid | ~$0.001      | None           | Good      | 1000 RPM          |
| Claude Haiku 4.5           | ~$0.004      | Implement stub | Very good | High              |
| Gemini 2.5 Pro paid        | ~$0.05–0.10  | None           | Best      | Lower RPM on paid |

---

## Recommendation

**Start with Gemini 2.5 Flash paid tier.**

Reasons:
1. Zero code changes — just enable billing and bump `GEMINI_RPM_LIMIT`.
2. The app has been tested and verified live with this exact model.
3. Cost is negligible for personal/demo use (< $2/month at realistic volumes).
4. Removes both the RPM constraint (10 → 1000) and the daily token cap, which are
   the two root causes of the current rate-limit and timeout problems.
5. If quality is ever unsatisfactory on edge cases, stepping up to 2.5 Pro is one
   env-var change with no code or contract modifications.

**If you want zero ongoing API cost:**
Keep the free tier but raise the timeout budgets in `.env` so local runs don't drop
sources (already possible via `app/utils/timeouts.py` env vars). The 10 RPM limit and
daily cap remain, but for occasional use this is fine.

---

## Action Steps to Upgrade (Gemini 2.5 Flash paid)

1. Go to [console.cloud.google.com](https://console.cloud.google.com) → select the
   project your `GEMINI_API_KEY` belongs to → Billing → link a billing account.
2. In `.env` (local) and Render dashboard (production):
   ```
   GEMINI_MODEL=gemini-2.5-flash
   GEMINI_RPM_LIMIT=500
   ```
3. Optionally reset timeout budgets back to spec defaults (they already are by default)
   or tighten them for faster responses now that you're on paid QoS.
4. Run the test suite to confirm nothing broke: `pytest tests/unit tests/integration tests/contract -q`
5. Do a live smoke test: `python scripts/diag_run.py "The Eiffel Tower is in Paris, France."`
