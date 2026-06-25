# §15.3 — Environment variable loading and startup validation.
# Raises ValueError on missing required vars; called from lifespan and /ready.
import os

from dotenv import load_dotenv


def startup_validation() -> dict:
    """Load env vars and validate required keys are present.

    Returns a config dict with all settings and their defaults.
    Raises ValueError with a descriptive message if a required var is absent.
    """
    load_dotenv()

    config: dict = {
        "LLM_PROVIDER": os.getenv("LLM_PROVIDER", "gemini"),
        "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY", ""),
        "GEMINI_MODEL": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY", ""),
        "ANTHROPIC_MODEL": os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514"),
        "GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""),
        "GROQ_MODEL": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
        "SERPER_API_KEY": os.getenv("SERPER_API_KEY", ""),
        "BRAVE_API_KEY": os.getenv("BRAVE_API_KEY", ""),
        "ALLOWED_EXTENSION_ORIGIN": os.getenv("ALLOWED_EXTENSION_ORIGIN", ""),
        "RATE_LIMIT_PER_HOUR": int(os.getenv("RATE_LIMIT_PER_HOUR", "20")),
        "CACHE_MAX_ENTRIES": int(os.getenv("CACHE_MAX_ENTRIES", "512")),
        "CACHE_TTL_SECONDS": int(os.getenv("CACHE_TTL_SECONDS", "14400")),
        "LOG_LEVEL": os.getenv("LOG_LEVEL", "INFO"),
        "SENTRY_DSN": os.getenv("SENTRY_DSN", ""),
    }

    if not config["SERPER_API_KEY"]:
        raise ValueError(
            "SERPER_API_KEY is required but not set. "
            "Sign up at serper.dev for free credits and add it to .env."
        )

    if not config["ALLOWED_EXTENSION_ORIGIN"]:
        raise ValueError(
            "ALLOWED_EXTENSION_ORIGIN is required but not set. "
            "Format: chrome-extension://<your-extension-id>"
        )

    llm_provider = config["LLM_PROVIDER"]
    if llm_provider == "gemini":
        if not config["GEMINI_API_KEY"]:
            raise ValueError(
                "GEMINI_API_KEY is required when LLM_PROVIDER=gemini. "
                "Get a free key at aistudio.google.com."
            )
    elif llm_provider == "anthropic":
        if not config["ANTHROPIC_API_KEY"]:
            raise ValueError(
                "ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic. "
                "See §22.1 of the spec for upgrade instructions."
            )
    elif llm_provider == "groq":
        if not config["GROQ_API_KEY"]:
            raise ValueError(
                "GROQ_API_KEY is required when LLM_PROVIDER=groq. "
                "Get a free key at console.groq.com."
            )
    else:
        raise ValueError(
            f"Unknown LLM_PROVIDER '{llm_provider}'. "
            "Valid values: gemini, anthropic, groq."
        )

    return config


def get_config() -> dict:
    """Return all env vars as a dict. Called by orchestrator."""
    import os

    return {
        "LLM_PROVIDER": os.getenv("LLM_PROVIDER", "gemini"),
        "SERPER_API_KEY": os.getenv("SERPER_API_KEY", ""),
        "BRAVE_API_KEY": os.getenv("BRAVE_API_KEY"),
        "ALLOWED_EXTENSION_ORIGIN": os.getenv("ALLOWED_EXTENSION_ORIGIN", ""),
        "RATE_LIMIT_PER_HOUR": int(os.getenv("RATE_LIMIT_PER_HOUR", "20")),
        "CACHE_MAX_ENTRIES": int(os.getenv("CACHE_MAX_ENTRIES", "500")),
        "CACHE_TTL_SECONDS": int(os.getenv("CACHE_TTL_SECONDS", "14400")),
    }
