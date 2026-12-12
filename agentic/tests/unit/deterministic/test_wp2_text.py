# ruff: noqa: RUF001 — ambiguous Unicode characters are the point of these tests
"""WP2 — text utilities (DESIGN §12.7; UT-TXT-01..05)."""

import pytest

from claimtrace_agent.deterministic.text import (
    claim_keywords,
    clean_for_llm,
    content_is_useful,
    detect_context_cues,
    extract_relevant_window,
    find_normalized,
    is_confidently_non_english,
    normalize_for_match,
    normalize_text,
    prefilter_opinions,
    strip_html,
)

pytestmark = pytest.mark.unit


def test_ut_txt_01_normalize_for_match_and_find() -> None:
    assert normalize_for_match("  The “Big”  Dog’s   bone ") == 'the "big" dog\'s bone'
    assert normalize_for_match("2010–2020 — rise") == "2010-2020 - rise"
    assert normalize_for_match("GDP grew[12] by 3%[nb 1]") == "gdp grew by 3%"
    assert normalize_for_match("zero​width­soft") == "zerowidthsoft"
    assert normalize_for_match("non breaking") == "non breaking"
    haystack = "Officials said the “unemployment rate fell” to 4.1%[3] in\nMarch."
    assert find_normalized(haystack, 'the "unemployment rate fell" to 4.1% in March')
    assert find_normalized(haystack, "UNEMPLOYMENT   RATE")
    assert not find_normalized(haystack, "unemployment rose")
    assert not find_normalized(haystack, "in")  # needle < 3 chars
    assert not find_normalized(haystack, "  ​ ")


def test_normalize_text() -> None:
    assert normalize_text("a​ b\n\n c﻿") == "a b c"
    assert normalize_text("Café") == "Café"  # NFC


def test_ut_txt_02_prefilter_opinions() -> None:
    text = "Unemployment fell to 4%. I think this is great. Wages rose 3% in 2024."
    assert prefilter_opinions(text) == "Unemployment fell to 4%. Wages rose 3% in 2024."
    assert prefilter_opinions("In my opinion taxes should fall.") == "In my opinion taxes should fall."
    # deliberately narrow: "will" / "suggest" are kept (v1)
    kept = "Temperatures will reach 40C. Studies suggest a link."
    assert prefilter_opinions(kept) == kept
    assert prefilter_opinions("We BELIEVE it. Fact one is here.") == "Fact one is here."


def test_ut_txt_02_clean_for_llm() -> None:
    wiki = (
        "The Eiffel Tower (/ˈaɪfəl/ EYE-fəl; French: Tour Eiffel [tuʁ ɛfɛl]) "
        "is 330 metres tall.[1][2] It opened in 1889[citation needed]. Paris [ˈpaʁi] ⓘ is nearby."
    )
    cleaned = clean_for_llm(wiki)
    assert cleaned == "The Eiffel Tower is 330 metres tall. It opened in 1889. Paris is nearby."
    assert clean_for_llm("Rate is 5%[nb 3] now [note 2].") == "Rate is 5% now."


def test_ut_txt_03_strip_html() -> None:
    html_doc = """<html><head><title>T</title><style>.a{color:red}</style>
    <script>var x = "secret";</script></head><body>
    <header>Site header</header><nav>Menu Home</nav>
    <article><h1>Report</h1><p>Inflation&nbsp;fell to 3&#37; &amp; wages rose.</p></article>
    <aside>Ad</aside><form>Search</form><footer>Copyright</footer></body></html>"""
    text = strip_html(html_doc)
    assert "Inflation fell to 3% & wages rose." in text
    assert "Report" in text
    for gone in ("secret", "color:red", "Site header", "Menu Home", "Ad", "Search", "Copyright"):
        assert gone not in text
    assert strip_html("<p>unclosed <b>bold") == "unclosed bold"


def test_ut_txt_03_extract_relevant_window() -> None:
    filler = [f"Filler sentence number {i} talks about gardening and weather today." for i in range(30)]
    target = "The unemployment rate in Country Z fell to 4.1 percent in March 2026."
    text = " ".join([*filler[:20], target, *filler[20:]])
    window = extract_relevant_window(text, "Country Z unemployment fell to 4.1 percent", 400)
    assert target in window
    assert len(window) <= 400
    assert window.startswith(filler[0])  # opening sentence prepended for context when deep
    assert extract_relevant_window("short", "anything", 100) == "short"
    assert extract_relevant_window("x" * 50, "anything", 10) == "x" * 10
    assert extract_relevant_window("whatever", "claim", 0) == ""


def test_ut_txt_03_content_is_useful() -> None:
    keywords = claim_keywords("Country Z unemployment fell to 4.1 percent")
    good = ("The unemployment figures for Country Z were published today. " * 5).strip()
    assert content_is_useful(good, keywords)
    assert not content_is_useful("unemployment Country", keywords)  # < 200 chars
    off_topic = "Gardening advice for the spring season with lots of tips. " * 5
    assert not content_is_useful(off_topic, keywords)
    bot = "Checking your browser before accessing the site. Country unemployment " * 5
    assert not content_is_useful(bot, keywords)
    captcha = "Please complete the CAPTCHA to continue. Country unemployment percent figures. " * 4
    assert not content_is_useful(captcha, keywords)
    one_keyword = ("Only unemployment is mentioned here, nothing else that matches anything. " * 4).strip()
    assert not content_is_useful(one_keyword, keywords)
    assert content_is_useful("a" * 250, [])


def test_claim_keywords() -> None:
    assert claim_keywords("The GDP of Country Z grew 3% in 2024, more than its neighbours GDP") == [
        "country",
        "grew",
        "3",
        "2024",
        "neighbours",
    ]
    assert claim_keywords("Rate was 4.1 percent") == ["rate", "4.1", "percent"]


@pytest.mark.parametrize(
    ("text", "cue", "present"),
    [
        ("Country Z has 120 million people", "number", True),
        ("Exports doubled in 2010", "number", True),
        ("Exports doubled recently", "number", False),
        ("Unemployment is 5% now", "percentage", True),
        ("Turnout was sixty percent", "percentage", True),
        ("Turnout was high", "percentage", False),
        ("Drug Q is safer than Drug P", "comparative", True),
        ("There were fewer deaths", "comparative", True),
        ("Drug Q is safe", "comparative", False),
        ("Country Z has the most EVs", "superlative", True),
        ("This is the tallest tower", "superlative", True),
        ("It set a record in March", "superlative", True),
        ("The interest rate is 5", "superlative", False),
        ("Electric cars produce zero emissions", "absolute", True),
        ("Vaccines never cause autism", "absolute", True),
        ("Nobody died", "absolute", True),
        ("Cars produce emissions", "absolute", False),
        ("Smoking causes cancer", "causal", True),
        ("Exercise leads to longer life", "causal", True),
        ("Obesity is linked to diabetes", "causal", True),
        ("Exercise is popular", "causal", False),
        ("Crime is rising in Country Z", "trend", True),
        ("Prices have increased since 2020", "trend", True),
        ("Over the last decade wages grew", "trend", True),
        ("Prices are high", "trend", False),
        ("Country Z is the top exporter", "ranking", True),
        ("Country Z was the first to land", "ranking", True),
        ("It is the #1 brand", "ranking", True),
        ("Country Z exports cars", "ranking", False),
    ],
)
def test_ut_txt_04_detect_context_cues(text: str, cue: str, present: bool) -> None:
    assert (cue in detect_context_cues(text)) is present


def test_ut_txt_04_cue_order_and_dedup() -> None:
    cues = detect_context_cues("The largest 3 cities saw rising crime, more than all others since 2010")
    assert cues == ["number", "comparative", "superlative", "absolute", "trend"]
    assert detect_context_cues("Paris is in France") == []


def test_ut_txt_05_language_gate() -> None:
    assert is_confidently_non_english("Electric vehicles produce zero emissions.") is False
    french = (
        "La tour Eiffel est une tour de fer puddlé de 330 mètres de hauteur située à Paris, "
        "à l'extrémité nord-ouest du parc du Champ-de-Mars en bordure de la Seine dans le "
        "septième arrondissement. Elle a été construite par Gustave Eiffel et ses collaborateurs."
    )
    assert is_confidently_non_english(french) is True
    assert is_confidently_non_english("Hola amigo") is False  # < 20 letters
    english = "The unemployment rate in the United States fell to four percent in the spring of last year."
    assert is_confidently_non_english(english) is False
