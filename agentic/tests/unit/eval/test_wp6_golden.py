"""WP6 golden set + contamination guard (DESIGN §13.2, §13.7; EV-01, EV-02)."""

import json
from pathlib import Path

import pytest

from claimtrace_agent.eval.golden import (
    GOLDEN_DIR,
    GoldenClaim,
    GoldenSetError,
    assign_splits,
    class_counts,
    collect_prompt_texts,
    find_contamination,
    jaccard,
    load_golden,
    resolve_set_path,
    shingles,
    url_fingerprint,
)
from claimtrace_agent.models.common import ClaimType, Verdict

pytestmark = pytest.mark.eval

V1_CLAIMS = Path(r"C:\Claude\ClaimTrace\tests\golden_set\claims.json")


def test_ev_01_load_golden_claims_v1_counts_and_split() -> None:
    claims = load_golden(resolve_set_path("claims_v1"))
    assert len(claims) == 25
    counts = class_counts(claims)
    assert counts[Verdict.DISPUTED] == 6
    assert counts[Verdict.MISLEADING_CONTEXT] == 6
    assert counts[Verdict.FALSE] == 5
    assert counts[Verdict.VERIFIED] == 4
    assert counts[Verdict.UNVERIFIABLE] == 4
    expected = assign_splits(c.id for c in claims)
    assert {c.id: c.split for c in claims} == expected
    holdout = sorted(c.id for c in claims if c.split == "holdout")
    assert holdout == ["disputed-05", "false-04", "misleading-04", "unverifiable-03", "verified-04"]
    assert [c.id for c in load_golden(resolve_set_path("claims_v1"), split="holdout")] == [
        c.id for c in claims if c.split == "holdout"
    ]


def test_ev_01b_claims_v1_is_a_faithful_port_of_v1() -> None:
    if not V1_CLAIMS.is_file():
        pytest.skip("v1 golden set not present on this machine")
    v1 = json.loads(V1_CLAIMS.read_text(encoding="utf-8"))
    ported = {c.id: c for c in load_golden(resolve_set_path("claims_v1"))}
    assert set(ported) == {row["id"] for row in v1}
    for row in v1:
        claim = ported[row["id"]]
        assert claim.claim_text == row["claim_text"]
        assert claim.type.value == row["type"]
        assert claim.expected_verdict.value == row["expected_verdict"]
        assert claim.source_of_truth_url == row["source_of_truth_url"]


def test_wp6_split_rule_every_fifth_sorted_id() -> None:
    ids = [f"x-{i:02d}" for i in range(10, 0, -1)]
    splits = assign_splits(ids)
    assert [k for k, v in sorted(splits.items()) if v == "holdout"] == ["x-05", "x-10"]
    assert assign_splits(ids) == assign_splits(reversed(ids))


def test_wp6_load_golden_rejects_bad_files(tmp_path: Path) -> None:
    row = {
        "id": "a-01",
        "claim_text": "A claim long enough to be valid.",
        "type": "other",
        "expected_verdict": "FALSE",
        "source_of_truth_url": None,
        "split": "dev",
    }
    dup = tmp_path / "dup.json"
    dup.write_text(json.dumps([row, row]), encoding="utf-8")
    with pytest.raises(GoldenSetError, match="duplicate"):
        load_golden(dup)
    bad_split = tmp_path / "split.json"
    rows = [dict(row, id=f"a-{i:02d}") for i in range(1, 6)]  # a-05 must be holdout
    bad_split.write_text(json.dumps(rows), encoding="utf-8")
    with pytest.raises(GoldenSetError, match="split"):
        load_golden(bad_split)
    assert len(load_golden(bad_split, check_split=False)) == 5


def test_wp6_candidates_file_is_not_loadable_and_extra_is_empty() -> None:
    with pytest.raises(GoldenSetError, match="candidate"):
        load_golden(GOLDEN_DIR / "TODO_candidates.json")
    doc = json.loads((GOLDEN_DIR / "TODO_candidates.json").read_text(encoding="utf-8"))
    assert doc["candidates"]
    assert all(
        c["status"] == "UNREVIEWED_CANDIDATE" and "expected_verdict" not in c for c in doc["candidates"]
    )
    assert load_golden(GOLDEN_DIR / "claims_extra.json") == []


def test_wp6_shingles_and_url_fingerprint() -> None:
    assert shingles("Smoking tobacco causes lung cancer.") == ["smoking tobacco causes lung cancer"]
    long = shingles("one two three four five six seven eight nine ten")
    assert len(long) == 3 and long[0] == "one two three four five six seven eight"
    assert url_fingerprint("https://www.Example.org/Wiki/Page/") == "example.org/wiki/page"
    assert jaccard("The cat sat.", "the CAT sat") == 1.0
    assert jaccard("alpha beta", "gamma delta") == 0.0


def test_ev_02a_contamination_guard_detects_shingles_and_urls() -> None:
    claim = GoldenClaim(
        id="t-01",
        claim_text="Raising the minimum wage reduces overall employment in every single state.",
        type=ClaimType.ECONOMIC,
        expected_verdict=Verdict.DISPUTED,
        source_of_truth_url="https://en.wikipedia.org/wiki/Minimum_wage",
        split="dev",
    )
    clean = {"prompts/judge.py": "Example: 'Coffee cures colds.' -> FALSE. Weigh evidence carefully."}
    assert find_contamination([claim], clean) == []
    leaked = {
        "prompts/judge.py": 'EXAMPLE = """raising the MINIMUM wage reduces overall\nemployment in every"""'
    }
    assert any("shingle" in f for f in find_contamination([claim], leaked))
    url_leak = {"prompts/x.py": "see en.wikipedia.org/wiki/Minimum_wage for details"}
    assert any("source URL" in f for f in find_contamination([claim], url_leak))


def test_ev_02_contamination_guard_against_real_prompts() -> None:
    texts = collect_prompt_texts()
    if not texts:
        pytest.skip("prompts not present")
    claims = load_golden(resolve_set_path("claims_v1")) + load_golden(GOLDEN_DIR / "claims_extra.json")
    assert find_contamination(claims, texts) == []


def test_audit_agt_f09_entity_masked_template_twin_is_flagged() -> None:
    # AUDIT-AGT-F-09 — a few-shot example that swaps entities into a golden claim's template has
    # no shared 8-word shingle, but the entity-masked content-word overlap flags it
    claim = GoldenClaim(
        id="m-02",
        claim_text="The United States has recorded more COVID-19 deaths than any other country.",
        type=ClaimType.OTHER,
        expected_verdict=Verdict.MISLEADING_CONTEXT,
        source_of_truth_url=None,
        split="dev",
    )
    twin = {
        "prompts/judge.py": '- "Country Z has recorded more flu deaths than any other country" -> MISLEADING'
    }
    findings = find_contamination([claim], twin)
    assert findings and all("template" in f for f in findings)
    unrelated = {
        "prompts/judge.py": '- "Bridge K was completed in 1931 and spans 1.2 kilometres" -> VERIFIED'
    }
    assert find_contamination([claim], unrelated) == []
