"""Homepage and public pages show live catalog counts, not hardcoded totals."""

import json
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
INDEX_HTML = FRONTEND / "index.html"
APP_HTML = FRONTEND / "app.html"
PITCH_HTML = FRONTEND / "pitch.html"
PREVIEW_JS = FRONTEND / "catalog-preview.js"


def _run_js(script: str) -> object:
    completed = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_public_pages_load_live_catalog_without_hardcoded_counts():
    index = INDEX_HTML.read_text(encoding="utf-8")
    app = APP_HTML.read_text(encoding="utf-8")
    pitch = PITCH_HTML.read_text(encoding="utf-8")
    preview = PREVIEW_JS.read_text(encoding="utf-8")

    assert 'id="catalogLiveStatus"' in index
    assert 'id="catalogLiveList"' in index
    assert "catalog-preview.js" in index
    assert "Pogledaj sve otvorene pozive" in index
    assert "Nismo povezani s EU ni s organima vlasti. EU sadržaj: CC BY 4.0." in index
    assert "aktivnih poziva" not in index.lower()
    assert "31 poziv" not in index
    assert 'id="openCallsCount"' in app
    assert "catalog-preview.js" in app
    assert "countLabel(total)" in app
    assert 'id="pitchCatalogStatus"' in pitch
    assert "catalog-preview.js" in pitch
    assert 'href="./pozivi.html"' in pitch
    assert "EU sadržaj: CC BY 4.0." in pitch
    assert "/grants?page=1&page_size=50" in preview
    assert "Server se možda budi" in preview
    assert "count + ' potvrđenih otvorenih poziva'" in preview
    assert "Izdvojeno" in preview


def test_catalog_preview_helpers_use_live_fields_only():
    source = PREVIEW_JS.read_text(encoding="utf-8")
    grants = [
        {
            "title": "Kasniji rok",
            "category": "Federalni",
            "deadline": "2027-03-01",
            "url": "https://example.org/later",
        },
        {
            "title": "<img src=x onerror=alert(1)>",
            "category": "Lokalni (Tešanj)",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
        },
        {
            "title": "Bez roka",
            "category": "",
            "deadline": "",
            "url": "javascript:alert(1)",
        },
        {
            "title": "Draft kategorija",
            "category": "draft",
            "deadline": "2027-02-01",
            "url": "https://zeda.ba/javni-pozivi/obrt",
        },
    ]
    script = (
        "global.window = global;\n"
        "global.location = { hostname: 'localhost' };\n"
        "global.document = { getElementById() { return null; } };\n"
        + source
        + "\nconst preview = window.FinAssistCatalogPreview;\n"
        + "const grants = "
        + json.dumps(grants, ensure_ascii=False)
        + """
;
process.stdout.write(JSON.stringify({
  one: preview.countLabel(1),
  many: preview.countLabel(4),
  zero: preview.countLabel(0),
  invalid: preview.countLabel('x'),
  preview: preview.previewCalls(grants, '2027-01-01', 2).map((grant) => grant.title),
  days: preview.daysUntilDeadline('2027-01-28', '2027-01-01'),
  deadline: preview.deadlineLabel(grants[1], '2027-01-01'),
  institution: preview.institutionLabel(grants[1]),
  hostFallback: preview.institutionLabel(grants[2]),
  draftHost: preview.institutionLabel(grants[3]),
  unsafe: preview.isSafeHttpUrl(grants[2].url),
  escaped: preview.escapeHtml(grants[1].title)
}));
"""
    )
    result = _run_js(script)
    assert result["one"] == "1 potvrđen otvoreni poziv"
    assert result["many"] == "4 potvrđenih otvorenih poziva"
    assert result["zero"] == "0 potvrđenih otvorenih poziva"
    assert result["invalid"] == ""
    assert result["preview"] == ["<img src=x onerror=alert(1)>", "Draft kategorija"]
    assert result["days"] == 27
    assert result["deadline"] == "Rok: 2027-01-28 · još 27 dana"
    assert result["institution"] == "Lokalni (Tešanj)"
    assert result["hostFallback"] == ""
    assert result["draftHost"] == "zeda.ba"
    assert result["unsafe"] is False
    assert result["escaped"] == "&lt;img src=x onerror=alert(1)&gt;"


def test_catalog_preview_pins_featured_then_domestic_before_eu():
    source = PREVIEW_JS.read_text(encoding="utf-8")
    grants = [
        {
            "id": "eu-soon",
            "title": "Horizon Europe topic",
            "category": "Horizon Europe",
            "deadline": "2027-01-10",
            "url": "https://ec.europa.eu/info/funding-tenders/topic",
            "institution": "European Commission Funding & Tenders Portal",
            "status": "otvoren",
        },
        {
            "id": "zeda",
            "title": "ZEDA refundacija",
            "category": "Kantonalni (ZDK)",
            "deadline": "2027-03-01",
            "url": "https://zeda.ba/javni-pozivi/",
            "status": "otvoren",
        },
        {
            "id": "local_grant_009",
            "title": "TRA Tešanj EXPERTNET",
            "category": "Lokalni (Tešanj)",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
            "featured": True,
            "status": "otvoren",
        },
    ]
    script = (
        "global.window = global;\n"
        "global.location = { hostname: 'localhost' };\n"
        "global.document = { getElementById() { return null; } };\n"
        + source
        + "\nconst preview = window.FinAssistCatalogPreview;\n"
        + "const grants = "
        + json.dumps(grants, ensure_ascii=False)
        + """
;
process.stdout.write(JSON.stringify({
  preview: preview.previewCalls(grants, '2027-01-01', 3).map((grant) => grant.id),
  featured: preview.isFeatured(grants[2])
}));
"""
    )
    result = _run_js(script)
    assert result["preview"] == ["local_grant_009", "zeda", "eu-soon"]
    assert result["featured"] is True
