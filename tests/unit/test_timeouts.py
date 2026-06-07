# §13.2 — env-configurable timeout budgets (app/utils/timeouts.py).
# Defaults must equal the spec values; env overrides must apply; malformed values
# must fall back to the default (never raise).
from app.utils import timeouts

_SPEC_DEFAULTS = {
    "per_claim_hard": ("PER_CLAIM_HARD_TIMEOUT_S", 8.0),
    "retrieval_hard": ("RETRIEVAL_HARD_TIMEOUT_S", 8.0),
    "ranking_hard": ("RANKING_HARD_TIMEOUT_S", 8.0),
    "serper_soft": ("SERPER_SOFT_TIMEOUT_S", 2.0),
    "brave_soft": ("BRAVE_SOFT_TIMEOUT_S", 2.0),
    "ranking_soft": ("RANKING_SOFT_TIMEOUT_S", 1.5),
    "context_soft": ("CONTEXT_SOFT_TIMEOUT_S", 1.5),
    "intra_soft": ("INTRA_SOFT_TIMEOUT_S", 1.5),
    "crossref": ("CROSSREF_TIMEOUT_S", 2.5),
    "verdict_judge": ("VERDICT_JUDGE_TIMEOUT_S", 2.0),
    "verdict_arbiter": ("VERDICT_ARBITER_TIMEOUT_S", 1.5),
}


def test_defaults_match_spec_values(monkeypatch):
    # Ensure no override leaks in from the environment.
    for env_name, _ in _SPEC_DEFAULTS.values():
        monkeypatch.delenv(env_name, raising=False)
    for fn_name, (_, default) in _SPEC_DEFAULTS.items():
        assert getattr(timeouts, fn_name)() == default


def test_env_override_applies(monkeypatch):
    monkeypatch.setenv("SERPER_SOFT_TIMEOUT_S", "5.5")
    monkeypatch.setenv("PER_CLAIM_HARD_TIMEOUT_S", "30")
    assert timeouts.serper_soft() == 5.5
    assert timeouts.per_claim_hard() == 30.0


def test_invalid_value_falls_back_to_default(monkeypatch):
    monkeypatch.setenv("SERPER_SOFT_TIMEOUT_S", "not-a-number")
    assert timeouts.serper_soft() == 2.0  # default, no exception
    monkeypatch.setenv("CONTEXT_SOFT_TIMEOUT_S", "-3")  # must be > 0
    assert timeouts.context_soft() == 1.5
