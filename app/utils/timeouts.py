# §13.2 — Pipeline timeout budgets, env-overridable.
#
# The DEFAULTS below are the spec §13.2 values (tuned for gemini-2.0-flash on
# deployed Render, where latency to Gemini/Serper is low). They are read from the
# environment so a slower environment — local dev against remote APIs, or a slower
# model such as gemini-2.5-flash — can relax them WITHOUT a code change and WITHOUT
# changing the spec-defined production defaults.
#
# Read on each call (not at import) so values respond to env set after import
# (e.g. load_dotenv in app.main, or per-test monkeypatch).
import logging
import os

logger = logging.getLogger(__name__)


def _seconds(env_name: str, default: float) -> float:
    """Return float seconds from env var `env_name`, falling back to `default`.
    A malformed value logs a warning and uses the default (never raises)."""
    raw = os.getenv(env_name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
        if value <= 0:
            raise ValueError("must be > 0")
        return value
    except ValueError:
        logger.warning("Invalid %s=%r — using default %.1fs", env_name, raw, default)
        return default


# Per-claim hard cap (orchestrator + retrieval + ranking) — NFR-3
def per_claim_hard() -> float:
    return _seconds("PER_CLAIM_HARD_TIMEOUT_S", 8.0)


def retrieval_hard() -> float:
    return _seconds("RETRIEVAL_HARD_TIMEOUT_S", 8.0)


def ranking_hard() -> float:
    return _seconds("RANKING_HARD_TIMEOUT_S", 8.0)


# Soft per-stage budgets (§13.2)
def serper_soft() -> float:
    return _seconds("SERPER_SOFT_TIMEOUT_S", 2.0)


def brave_soft() -> float:
    return _seconds("BRAVE_SOFT_TIMEOUT_S", 2.0)


def ranking_soft() -> float:
    return _seconds("RANKING_SOFT_TIMEOUT_S", 1.5)


def context_soft() -> float:
    return _seconds("CONTEXT_SOFT_TIMEOUT_S", 1.5)


def intra_soft() -> float:
    return _seconds("INTRA_SOFT_TIMEOUT_S", 1.5)


def crossref() -> float:
    return _seconds("CROSSREF_TIMEOUT_S", 2.5)


def verdict_judge() -> float:
    return _seconds("VERDICT_JUDGE_TIMEOUT_S", 2.0)


def verdict_arbiter() -> float:
    return _seconds("VERDICT_ARBITER_TIMEOUT_S", 1.5)
