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


def is_confidently_non_english(text: str, threshold: float = 0.9) -> bool:
    """Return True only when text is CONFIDENTLY a specific non-English language.

    The language gate (§8.1 FR-9) should reject foreign text without wrongly
    dropping short English claims. langdetect is unreliable on short strings —
    e.g. "Electric vehicles produce zero emissions." mis-detects as French
    (0.57). Rejecting on "English confidence is low" therefore loses valid
    short English claims. Instead we reject only when the TOP detected language
    is non-English AND its probability clears `threshold` (real foreign text —
    even short — scores ≥0.9; ambiguous short English stays diffuse and low).
    Fails open (returns False) on any detection error, matching detect_language.
    """
    lang, confidence = detect_language(text)
    return lang != "en" and confidence >= threshold


# ---------------------------------------------------------------------------
# LLM input cleaning — strip annotations that break claim extraction
# ---------------------------------------------------------------------------

_IPA_PAREN = re.compile(r"\(/[^)]*\)")
_REF_BRACKET = re.compile(r"\[\d+(?:,\s*\d+)*\]|\[nb\s+\d+\]|\[note\s+\d+\]")
_ANNOTATION_CHARS = re.compile(r"[ⓘℹ­]")  # soft-hyphen + circled info chars


def clean_for_llm(text: str) -> str:
    """Remove Wikipedia-style annotations before claim extraction.

    Strips IPA pronunciation parentheticals like ``(/ˈaɪfəl/ EYE-fəl; French:
    Tour Eiffel [tuʁ ɛfɛl])``, reference superscripts like ``[1]``, and
    stray Unicode annotation characters (e.g. the ⓘ audio-icon captured from
    Wikipedia's DOM selection).  Normalises whitespace afterwards.

    The verbatim_span guard in claim_extraction checks spans against this
    cleaned text, not the raw user selection, so the LLM can produce spans
    that actually match.
    """
    cleaned = _IPA_PAREN.sub("", text)
    cleaned = _REF_BRACKET.sub("", cleaned)
    cleaned = _ANNOTATION_CHARS.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()
