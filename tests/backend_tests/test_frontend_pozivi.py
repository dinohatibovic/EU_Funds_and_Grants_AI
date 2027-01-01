"""Public calls catalog stays branded, escaped and filterable."""

import json
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
POZIVI_HTML = FRONTEND / "pozivi.html"
INDEX_HTML = FRONTEND / "index.html"
APP_HTML = FRONTEND / "app.html"


def _helpers() -> str:
    source = POZIVI_HTML.read_text(encoding="utf-8")
    start = source.index("// ===== CATALOG HELPERS START =====")
    end = source.index("// ===== CATALOG HELPERS END =====")
    constants = """
const NEW_WINDOW_DAYS = 14;
const SOON_WINDOW_DAYS = 30;
const KIND_LABELS = {
    eu: 'EU',
    medjunarodni: 'Međunarodni',
    javni: 'Javni / državni',
    opcina: 'Općina',
    privatni: 'Privatni'
};
const AUDIENCE_LABELS = {
    msp: 'MSP i obrti',
    poljoprivrednici: 'Poljoprivrednici',
    fizicka: 'Fizička lica',
    nvo: 'NVO / udruženja',
    opcine: 'Općine i gradovi',
    studenti: 'Studenti i mladi',
    skole: 'Škole i obrazovne ustanove',
    ostalo: 'Ostalo'
};
const SECTOR_LABELS = {
    digitalization: 'Digitalizacija',
    digitalizacija: 'Digitalizacija',
    green: 'Okoliš i energija',
    research: 'Istraživanje',
    agriculture: 'Poljoprivreda'
};
"""
    return constants + source[start:end]


def _run_js(script: str) -> object:
    completed = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_pozivi_page_keeps_fa_branding_and_public_catalog():
    source = POZIVI_HTML.read_text(encoding="utf-8")
    index = INDEX_HTML.read_text(encoding="utf-8")
    app = APP_HTML.read_text(encoding="utf-8")

    assert "Otvoreni pozivi — FinAssistBH" in source
    assert 'aria-hidden="true">FA</span>' in source
    assert "FinAssistBH nije povezan s Evropskom unijom ni s organima vlasti." in source
    assert "EU sadržaj: CC BY 4.0." in source
    assert "bhgrant" not in source.lower()
    assert "BHgrant" not in source
    assert "/grants?page=" in source
    assert "Otvori poziv" in source
    assert "Izvezi u Excel/CSV" in source
    assert "Samo novi" in source
    assert "Ističe uskoro" in source
    assert "Poništi" in source
    assert "Preporučeno" in source
    assert "Izdvojeno" in source
    assert "finassist_saved_calls" in source
    assert "Dodaj u kalendar" in source
    assert "calendar.js" in source
    assert "Uključi obavijesti na ovom uređaju" in source
    assert "manifest.webmanifest" in source
    assert "/me/saved-calls" in source
    assert 'id="openFilters"' in source
    assert 'id="closeFilters"' in source
    assert "pozivi.html" in index
    assert "Pregledaj otvorene pozive" in index
    assert 'href="pozivi.html"' in app
    assert "auth.html?next=app.html" in app
    assert "Za slanje upita potrebna je besplatna registracija e-mailom." in app


def test_catalog_helpers_escape_filter_sort_and_export():
    helpers = _helpers()
    grants = [
        {
            "id": "local_grant_009",
            "title": "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
            "category": "Lokalni (Tešanj)",
            "budget": "do 80,80% usluge, max 7.214,28 KM po preduzeću",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
            "beneficiary_types": ["SME"],
            "sectors": ["digitalization"],
            "regions": ["BiH"],
            "last_checked_at": "2027-01-01T00:21:45+00:00",
            "featured": True,
        },
        {
            "id": "eu-1",
            "title": "<img src=x onerror=alert(1)>",
            "category": "EU Grant",
            "budget": "€50M",
            "deadline": "2027-03-01",
            "url": "javascript:alert(1)",
            "beneficiary_types": ["SME"],
            "sectors": ["research"],
            "regions": ["BiH"],
            "last_checked_at": "2026-12-01T00:00:00+00:00",
        },
    ]
    script = (
        helpers
        + "\nconst grants = "
        + json.dumps(grants, ensure_ascii=False)
        + """
;
const today = '2027-01-01';
const filteredLocal = grants.filter((grant) => matchesFilters(grant, {
  kind: 'opcina', audience: 'msp', sector: 'digitalization', closingSoon: true, newOnly: true
}, today));
const csv = grantsToCsv(filteredLocal);
process.stdout.write(JSON.stringify({
  escaped: escapeHtml(grants[1].title),
  unsafe: isSafeHttpUrl(grants[1].url),
  safe: isSafeHttpUrl(grants[0].url),
  kindLocal: callKind(grants[0]),
  kindEu: callKind(grants[1]),
  days: daysUntilDeadline(grants[0].deadline, today),
  tone: urgencyTone(27),
  host: sourceHost(grants[0].url),
  place: locationLabel(grants[0]),
  audience: audienceKeys(grants[0]),
  sectors: sectorKeys(grants[0]),
  amount: parseBudgetValue(grants[0].budget),
  newest: isNewCall(grants[0], today, 14),
  stale: isNewCall(grants[1], today, 14),
  soon: isClosingSoon(grants[0], today, 30),
  filteredIds: filteredLocal.map((grant) => grant.id),
  sortedDeadline: sortGrants(grants, 'deadline').map((grant) => grant.id),
  sortedAmount: sortGrants(grants, 'amount').map((grant) => grant.id),
  recommended: sortGrants(grants, 'recommended').map((grant) => grant.id),
  featured: isFeatured(grants[0]),
  csvHasHeader: csv.split('\\n')[0],
  csvHasTitle: csv.includes('TRA Tešanj EXPERTNET'),
  csvOmitsUnsafe: !csv.includes('javascript:alert(1)')
}));
"""
    )
    result = _run_js(script)
    assert result["escaped"] == "&lt;img src=x onerror=alert(1)&gt;"
    assert result["unsafe"] is False
    assert result["safe"] is True
    assert result["kindLocal"] == "opcina"
    assert result["kindEu"] == "eu"
    assert result["days"] == 27
    assert result["tone"] == "soon"
    assert result["host"] == "tra.ba"
    assert result["place"] == "Tešanj"
    assert result["audience"] == ["msp"]
    assert "digitalization" in result["sectors"]
    assert result["amount"] == 80.80
    assert result["newest"] is True
    assert result["stale"] is False
    assert result["soon"] is True
    assert result["filteredIds"] == ["local_grant_009"]
    assert result["sortedDeadline"] == ["local_grant_009", "eu-1"]
    assert result["sortedAmount"][0] == "local_grant_009"
    assert result["recommended"] == ["local_grant_009", "eu-1"]
    assert result["featured"] is True
    assert result["csvHasHeader"].startswith("Naziv,Kategorija")
    assert result["csvHasTitle"] is True
    assert result["csvOmitsUnsafe"] is True


def test_catalog_sort_keeps_featured_domestic_then_eu_and_upcoming_last():
    helpers = _helpers()
    grants = [
        {
            "id": "eu-soon",
            "title": "Horizon Europe topic",
            "category": "Horizon Europe",
            "deadline": "2027-01-10",
            "url": "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/HORIZON-1",
            "institution": "European Commission Funding & Tenders Portal",
            "status": "otvoren",
            "last_checked_at": "2027-01-02T00:00:00+00:00",
        },
        {
            "id": "bih-later",
            "title": "ZEDA refundacija",
            "category": "Kantonalni (ZDK)",
            "deadline": "2027-03-01",
            "url": "https://zeda.ba/javni-pozivi/",
            "status": "otvoren",
            "last_checked_at": "2026-12-20T00:00:00+00:00",
        },
        {
            "id": "bih-upcoming",
            "title": "FMRPO najava",
            "category": "Federalni",
            "deadline": "2027-04-01",
            "url": "https://javnipozivi.fmrpo.gov.ba/",
            "status": "u_pripremi",
            "lifecycle_status": "upcoming",
            "last_checked_at": "2027-01-03T00:00:00+00:00",
        },
        {
            "id": "local_grant_009",
            "title": "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
            "category": "Lokalni (Tešanj)",
            "deadline": "2027-01-28",
            "url": "https://tra.ba/poziv",
            "featured": True,
            "status": "otvoren",
            "last_checked_at": "2027-01-01T00:00:00+00:00",
        },
    ]
    script = (
        helpers
        + "\nconst grants = "
        + json.dumps(grants, ensure_ascii=False)
        + """
;
process.stdout.write(JSON.stringify({
  recommended: sortGrants(grants, 'recommended').map((grant) => grant.id),
  deadline: sortGrants(grants, 'deadline').map((grant) => grant.id),
  groups: grants.map((grant) => catalogGroup(grant))
}));
"""
    )
    result = _run_js(script)
    assert result["recommended"] == [
        "local_grant_009",
        "bih-later",
        "bih-upcoming",
        "eu-soon",
    ]
    assert result["deadline"] == [
        "local_grant_009",
        "bih-later",
        "bih-upcoming",
        "eu-soon",
    ]
    assert result["groups"] == ["international", "domestic", "domestic", "featured"]
