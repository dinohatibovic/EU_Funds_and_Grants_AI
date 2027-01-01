"""Gemini draft extraction keeps citations and drops invented fields."""

from ai_core.ingestion.gemini_extract import extract_draft_fields, parse_gemini_extraction
from ai_core.ingestion.title_dedup import find_duplicate_call, title_similarity

PAGE = (
    "Javni poziv za digitalizaciju MMSP. "
    "Raspisivač: TRA Tešanj. Rok: 28.01.2027. "
    "Iznos do 7.214,28 KM. Pravo prijave imaju MMSP iz Tešnja."
)
SOURCE = "https://tra.ba/poziv-digital"


def test_parse_keeps_cited_fields_and_drops_uncertain():
    raw = """
    {
      "source_url": "https://tra.ba/poziv-digital",
      "fields": {
        "title": {"value": "Javni poziv za digitalizaciju MMSP", "quote": "Javni poziv za digitalizaciju MMSP", "confidence": 0.93},
        "institution": {"value": "TRA Tešanj", "quote": "TRA Tešanj", "confidence": 0.9},
        "deadline": {"value": "2027-01-28", "quote": "Rok: 28.01.2027.", "confidence": 0.91},
        "amount": {"value": "do 7.214,28 KM", "quote": "Iznos do 7.214,28 KM", "confidence": 0.88},
        "beneficiaries": {"value": "MMSP iz Tešnja", "quote": "Pravo prijave imaju MMSP iz Tešnja.", "confidence": 0.86},
        "sectors": {"value": "digitalizacija", "quote": "ovaj citat ne postoji", "confidence": 0.9},
        "region": {"value": "cijela Evropa", "quote": "Rok: 28.01.2027.", "confidence": 0.2}
      }
    }
    """
    result = parse_gemini_extraction(raw, source_url=SOURCE, page_text=PAGE)
    fields = result["fields"]
    assert result["source_url"] == SOURCE
    assert fields["title"]["value"] == "Javni poziv za digitalizaciju MMSP"
    assert fields["deadline"]["value"] == "2027-01-28"
    assert fields["amount"]["quote"]
    assert fields["sectors"]["value"] == ""
    assert fields["region"]["value"] == ""


def test_wrong_source_url_clears_all_fields():
    raw = '{"source_url": "https://example.org/other", "fields": {"title": {"value": "X", "quote": "Javni poziv za digitalizaciju MMSP", "confidence": 0.9}}}'
    result = parse_gemini_extraction(raw, source_url=SOURCE, page_text=PAGE)
    assert all(field["value"] == "" for field in result["fields"].values())


def test_extract_draft_fields_uses_injected_gemini():
    def fake_generate(prompt, system_prompt=None):
        assert SOURCE in prompt
        assert "Ne izmišljaj" in (system_prompt or "")
        return (
            '{"source_url":"%s","fields":{"title":{"value":"Javni poziv za digitalizaciju MMSP",'
            '"quote":"Javni poziv za digitalizaciju MMSP","confidence":0.95}}}'
            % SOURCE
        )

    result = extract_draft_fields(PAGE, SOURCE, generate=fake_generate)
    assert result["fields"]["title"]["value"].startswith("Javni poziv")
    assert result["fields"]["deadline"]["value"] == ""


def test_dedupe_matches_url_or_similar_title():
    existing = [
        {"id": "g1", "title": "Javni poziv za digitalizaciju MMSP", "url": "https://tra.ba/poziv-digital/"},
        {"id": "g2", "title": "Poticaj za obrt", "url": "https://zeda.ba/obrt"},
    ]
    by_url = find_duplicate_call(
        url="https://www.tra.ba/poziv-digital",
        title="Drugi naslov",
        existing=existing,
    )
    by_title = find_duplicate_call(
        url="https://other.example/poziv",
        title="Javni poziv za digitalizaciju MMSP!",
        existing=existing,
    )
    none = find_duplicate_call(
        url="https://other.example/novo",
        title="Sasvim drugi konkurs za kulturu",
        existing=existing,
    )
    assert by_url["id"] == "g1"
    assert by_title["id"] == "g1"
    assert none is None
    assert title_similarity("ABC", "ABC") == 1.0
