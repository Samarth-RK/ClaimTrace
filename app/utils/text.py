# §FR-4 — Text utility functions: HTML stripping, normalisation, hashing, language detection.
from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser


# ---------------------------------------------------------------------------
# HTML stripping
# ---------------------------------------------------------------------------


class _HTMLStripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        return " ".join(self._parts)


def strip_html(text: str) -> str:
    """Remove all HTML tags and normalise whitespace."""
    stripper = _HTMLStripper()
    stripper.feed(text)
    raw = stripper.get_text()
    return re.sub(r"\s+", " ", raw).strip()


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """Strip leading/trailing whitespace and collapse internal whitespace to single spaces."""
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------------------
# Hashing (NFR-12 — highlighted text is never stored, only its hash)
# ---------------------------------------------------------------------------


def compute_sha256(text: str) -> str:
    """Return hex SHA-256 of the input string (UTF-8 encoded)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Language detection
# ---------------------------------------------------------------------------


def detect_language(text: str) -> tuple[str, float]:
    """Return (lang_code, confidence) using langdetect.

    Returns ("en", 1.0) on any exception (fail open — §8.1 language gate).
    """
    try:
        from langdetect import DetectorFactory, detect_langs  # noqa: PLC0415

        DetectorFactory.seed = 0  # deterministic results
        langs = detect_langs(text)
        if langs:
            return (langs[0].lang, langs[0].prob)
        return ("en", 1.0)
    except Exception:
        return ("en", 1.0)


def is_english(text: str, threshold: float = 0.9) -> bool:
    """Return True if langdetect confidence for English ≥ threshold."""
    lang, confidence = detect_language(text)
    return lang == "en" and confidence >= threshold
