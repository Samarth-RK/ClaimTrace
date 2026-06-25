# §15.3 — startup_validation() provider + required-key checks.
import pytest

from app.config import startup_validation


def _base_env(monkeypatch):
    """Hermetic baseline: stub load_dotenv (so the local .env can't leak in) and
    set only the always-required vars. Tests add the provider + its key."""
    monkeypatch.setattr("app.config.load_dotenv", lambda *a, **k: None)
    for key in (
        "LLM_PROVIDER",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GROQ_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SERPER_API_KEY", "serper-test")
    monkeypatch.setenv("ALLOWED_EXTENSION_ORIGIN", "chrome-extension://abc")


def test_startup_validation_groq_ok(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    cfg = startup_validation()
    assert cfg["LLM_PROVIDER"] == "groq"


def test_startup_validation_groq_missing_key_raises(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "groq")  # no GROQ_API_KEY
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        startup_validation()


def test_startup_validation_unknown_provider_lists_groq(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "bogus")
    with pytest.raises(ValueError, match="groq"):
        startup_validation()


def test_startup_validation_gemini_still_ok(monkeypatch):
    _base_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "AIza_test")
    cfg = startup_validation()
    assert cfg["LLM_PROVIDER"] == "gemini"
