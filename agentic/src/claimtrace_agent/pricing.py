"""Per-model USD prices and cost estimation (DESIGN §4.1)."""

import logging

from claimtrace_agent.models.llm import Usage

logger = logging.getLogger(__name__)

# DESIGN §4.1 — model -> (input, output, cache_read, cache_write) USD per million tokens.
# cache_write = 1.25 x input (5-minute ephemeral cache).
MODEL_PRICES_USD_PER_MTOK: dict[str, tuple[float, float, float, float]] = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "llama-3.3-70b-versatile": (0.59, 0.79, 0.59, 0.59),
    "scripted-1": (0.0, 0.0, 0.0, 0.0),
}

# DESIGN §4.1 / §18.1 UT-PRC-01 — models seen without a price ("flag" for reports)
UNPRICED_MODELS: set[str] = set()


def _normalise(model: str) -> str:
    # DESIGN §4.1 — accept "provider:model" labels as used in TraceSummary.models
    return model.split(":", 1)[1] if ":" in model else model


# DESIGN §4.1
def is_priced(model: str) -> bool:
    return _normalise(model) in MODEL_PRICES_USD_PER_MTOK


# DESIGN §4.1 — unknown model → 0.0 (and the model is recorded in UNPRICED_MODELS)
def estimate_cost(usage: Usage, model: str) -> float:
    prices = MODEL_PRICES_USD_PER_MTOK.get(_normalise(model))
    if prices is None:
        if model not in UNPRICED_MODELS:
            UNPRICED_MODELS.add(model)
            logger.warning("unpriced_model", extra={"model": model})
        return 0.0
    p_in, p_out, p_read, p_write = prices
    cost = (
        usage.input_tokens * p_in
        + usage.output_tokens * p_out
        + usage.cache_read_tokens * p_read
        + usage.cache_write_tokens * p_write
    ) / 1_000_000
    return round(cost, 8)
