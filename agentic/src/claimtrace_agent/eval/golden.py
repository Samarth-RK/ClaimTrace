"""Golden sets (DESIGN §13.2) and the contamination guard helpers (DESIGN §13.7, L-03).

Ported from v1 `C:\\Claude\\ClaimTrace\\tests\\golden_set\\claims.json` (read-only).
"""

import importlib
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from pydantic import Field

from claimtrace_agent.models.common import ClaimType, StrictModel, Verdict

Split = Literal["dev", "holdout"]
SPLITS: tuple[Split, ...] = ("dev", "holdout")
HOLDOUT_EVERY = 5
SHINGLE_WORDS = 8

# DESIGN §13.2 — eval_data/ lives next to src/ in the agentic project root.
EVAL_DATA_DIR = Path(__file__).resolve().parents[3] / "eval_data"
GOLDEN_DIR = EVAL_DATA_DIR / "golden"


class GoldenClaim(StrictModel):  # DESIGN §13.2
    id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    claim_text: str = Field(min_length=10, max_length=2000)
    type: ClaimType
    expected_verdict: Verdict
    source_of_truth_url: str | None = None
    split: Split
    notes: str | None = None


class GoldenSetError(ValueError):
    """A golden file is malformed (DESIGN §13.2)."""


# DESIGN §13.2 — `holdout` for every 5th id in sorted order (~20%)
def assign_splits(ids: Iterable[str]) -> dict[str, Split]:
    ordered = sorted(ids)
    return {
        golden_id: ("holdout" if (index + 1) % HOLDOUT_EVERY == 0 else "dev")
        for index, golden_id in enumerate(ordered)
    }


# DESIGN §13.4 — `--set NAME` resolves to eval_data/golden/NAME.json; a path is used as-is
def resolve_set_path(name_or_path: str, *, golden_dir: Path | None = None) -> Path:
    candidate = Path(name_or_path)
    if candidate.suffix == ".json" and candidate.is_file():
        return candidate
    return (golden_dir or GOLDEN_DIR) / f"{name_or_path}.json"


# DESIGN §13.2 — load, validate (unique ids, deterministic split), optionally filter by split
def load_golden(
    path: Path | str, *, split: Split | None = None, check_split: bool = True
) -> list[GoldenClaim]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise GoldenSetError(
            f"{path}: a golden set is a JSON list of claims (candidate files are not loadable)"
        )
    claims = [GoldenClaim.model_validate(row) for row in raw]
    seen: set[str] = set()
    for claim in claims:
        if claim.id in seen:
            raise GoldenSetError(f"{path}: duplicate golden id {claim.id!r}")
        seen.add(claim.id)
    if check_split:
        expected = assign_splits(seen)
        wrong = sorted(c.id for c in claims if c.split != expected[c.id])
        if wrong:
            raise GoldenSetError(
                f"{path}: split does not follow the every-{HOLDOUT_EVERY}th-sorted-id rule for {wrong}"
            )
    if split is not None:
        claims = [c for c in claims if c.split == split]
    return claims


# DESIGN §13.2 — class counts reported by EV-01 and the README
def class_counts(claims: Sequence[GoldenClaim]) -> dict[Verdict, int]:
    counts = {verdict: 0 for verdict in Verdict}
    for claim in claims:
        counts[claim.expected_verdict] += 1
    return counts


# ---------------------------------------------------------------------------------------------
# Text helpers shared by freeze (bundle key), runner (claim matching) and the contamination guard
# ---------------------------------------------------------------------------------------------

_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff\u00ad"), None)
_QUOTES = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"}
)
_REF_RE = re.compile(r"\[\d+\]")
_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _fallback_normalize_for_match(text: str) -> str:
    # DESIGN §12.7 normalize_for_match, used only until WP2's deterministic.text is present
    value = unicodedata.normalize("NFC", text).translate(_INVISIBLE).translate(_QUOTES).lower()
    value = _REF_RE.sub("", value)
    return _WS_RE.sub(" ", value).strip()


def _load_normalizer() -> Callable[[str], str]:
    # DESIGN §13.3 — the bundle key must use WP2's normalize_for_match (same as the pipeline).
    # Imported dynamically so WP6 works before WP2 lands (BUILD_PLAN §1 phase B).
    try:
        module = importlib.import_module("claimtrace_agent.deterministic.text")
    except ImportError:
        return _fallback_normalize_for_match
    fn = getattr(module, "normalize_for_match", None)
    return cast(Callable[[str], str], fn) if callable(fn) else _fallback_normalize_for_match


# DESIGN §12.7 / §13.3 — normalise text for keys and matching
def normalize_for_match(text: str) -> str:
    return _load_normalizer()(text)


# DESIGN §13.4 — word tokens for Jaccard claim matching
def tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalize_for_match(text))


# DESIGN §13.4 — token-overlap Jaccard
def jaccard(a: str, b: str) -> float:
    set_a, set_b = set(tokens(a)), set(tokens(b))
    if not set_a and not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


# ---------------------------------------------------------------------------------------------
# Contamination guard (DESIGN §13.7, L-03)
# ---------------------------------------------------------------------------------------------


# DESIGN §13.7 — 8-word shingles of the normalised claim; a shorter claim is one shingle
def shingles(text: str, size: int = SHINGLE_WORDS) -> list[str]:
    words = tokens(text)
    if not words:
        return []
    if len(words) <= size:
        return [" ".join(words)]
    return [" ".join(words[i : i + size]) for i in range(len(words) - size + 1)]


# DESIGN §13.7 — host+path of a source-of-truth URL ("www." dropped, trailing "/" dropped)
def url_fingerprint(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if not host:
        return None
    return f"{host}{parts.path.rstrip('/')}".lower()


# §0 AUDIT-AGT-F-09 — entity-masked template-twin guard. Capitalised words and numbers are the
# swappable entities ("Country Z", "COVID-19", "1998"); what remains, minus stop words, is the
# template. A prompt segment whose template words overlap a golden claim's at Jaccard ≥ 0.5 is a
# structural twin even when no 8-word shingle is shared.
TEMPLATE_JACCARD = 0.5
_TEMPLATE_MIN_WORDS = 3
_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'-]*")
_SEGMENT_RE = re.compile(r"[.!?;:\n\"\u201c\u201d()]|->")
_STOP_WORDS = frozenset(
    "a an the and or but of in on to for by with at from into as is are was were be been being has "
    "have had do does did it its this that these those than then more most less any other which who "
    "what when where while so such very can could will would should may might must also there their "
    "they them he she his her we our you your i not".split()
)


def template_words(text: str) -> set[str]:
    words: set[str] = set()
    for raw in _WORD_RE.findall(text):
        if any(ch.isdigit() for ch in raw) or raw[0].isupper():
            continue  # an entity or a number: masked
        word = raw.lower()
        if word in _STOP_WORDS:
            continue
        if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        words.add(word)
    return words


def _template_twins(claim: GoldenClaim, prompt_texts: dict[str, str]) -> list[str]:
    target = template_words(claim.claim_text)
    if len(target) < _TEMPLATE_MIN_WORDS:
        return []
    found: list[str] = []
    for name, text in prompt_texts.items():
        for segment in _SEGMENT_RE.split(text):
            words = template_words(segment)
            if len(words) < _TEMPLATE_MIN_WORDS:
                continue
            score = len(words & target) / len(words | target)
            if score >= TEMPLATE_JACCARD:
                found.append(
                    f"{claim.id}: template twin in {name} (entity-masked Jaccard {score:.2f}): "
                    f"{segment.strip()[:80]!r}"
                )
    return found


# DESIGN §13.7 — returns human-readable findings; empty list = clean
def find_contamination(claims: Sequence[GoldenClaim], prompt_texts: dict[str, str]) -> list[str]:
    findings: list[str] = []
    prepared = {name: f" {' '.join(tokens(text))} " for name, text in prompt_texts.items()}
    lowered = {name: text.lower() for name, text in prompt_texts.items()}
    for claim in claims:
        for shingle in shingles(claim.claim_text):
            for name, haystack in prepared.items():
                if f" {shingle} " in haystack:
                    findings.append(f"{claim.id}: shingle {shingle!r} appears in {name}")
        if claim.source_of_truth_url:
            fingerprint = url_fingerprint(claim.source_of_truth_url)
            if fingerprint and "/" in fingerprint:
                for name, haystack in lowered.items():
                    if fingerprint in haystack:
                        findings.append(f"{claim.id}: source URL {fingerprint!r} appears in {name}")
        findings.extend(_template_twins(claim, prompt_texts))  # AUDIT-AGT-F-09
    return sorted(set(findings))


# DESIGN §13.7 — every string constant (recursively) of a module, for the guard
def module_string_constants(module: Any) -> list[str]:
    found: list[str] = []

    def walk(value: Any, depth: int) -> None:
        if depth > 4:
            return
        if isinstance(value, str):
            found.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item, depth + 1)
        elif isinstance(value, list | tuple | set | frozenset):
            for item in value:
                walk(item, depth + 1)

    for attr, value in vars(module).items():
        if not attr.startswith("__"):
            walk(value, 0)
    return found


PROMPTS_PACKAGE = "claimtrace_agent.prompts"


# DESIGN §13.7 — prompt corpus: raw source of every prompts/*.py module (covers f-string templates
# and few-shot examples inside functions) plus the module's string constants after import
def collect_prompt_texts(prompts_dir: Path | None = None) -> dict[str, str]:
    package_dir = prompts_dir or Path(__file__).resolve().parents[1] / "prompts"
    texts: dict[str, str] = {}
    for path in sorted(package_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        texts[f"prompts/{path.name}"] = path.read_text(encoding="utf-8")
        if prompts_dir is None:
            try:
                module = importlib.import_module(f"{PROMPTS_PACKAGE}.{path.stem}")
            except Exception:  # noqa: S112 — a broken prompt module is WP3's test failure, not the guard's
                continue
            texts[f"prompts/{path.name}#constants"] = "\n".join(module_string_constants(module))
    return texts
