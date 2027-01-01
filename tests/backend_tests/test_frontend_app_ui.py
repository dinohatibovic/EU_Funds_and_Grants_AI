"""Frontend chips, branding and profile markup stay grounded and escaped."""

import json
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
APP_HTML = FRONTEND / "app.html"
AUTH_HTML = FRONTEND / "auth.html"
INDEX_HTML = FRONTEND / "index.html"
ADMIN_HTML = FRONTEND / "admin.html"
PITCH_HTML = FRONTEND / "pitch.html"


def _extract_function(source: str, signature: str, next_marker: str) -> str:
    start = source.index(signature)
    end = source.index(next_marker, start)
    return source[start:end]


def _run_js(script: str) -> object:
    completed = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_app_html_uses_neutral_branding_and_keeps_disclaimer():
    source = APP_HTML.read_text(encoding="utf-8")
    assert "Pronađite poticaje i grantove za vaš projekat" in source
    assert "AI pretraga poticaja i grantova u BiH" in source
    assert 'class="header-logo" aria-hidden="true">FA</div>' in source
    assert "Pronađite EU fondove za vaš projekat" not in source
    assert "AI pretraga EU fondova za BiH" not in source
    assert ">EU</div>" not in source
    assert "🇪🇺" not in source
    assert (
        "FinAssistBH nije povezan s Evropskom unijom ni s organima vlasti. "
        "Iznos, rok i uslovi prikazuju se samo uz službeni izvor i ljudsku potvrdu. "
        "EU sadržaj: CC BY 4.0."
    ) in source


def test_app_html_replaces_hardcoded_unavailable_chips():
    source = APP_HTML.read_text(encoding="utf-8")
    assert "Poticaji za poljoprivredu u BiH" not in source
    assert "EU fondovi za male vrtiće i obrt" not in source
    assert "Solarna energija — subvencije" not in source
    assert "Grantovi za startupe i digitalizaciju" not in source
    assert "IPA III sredstva za civilno društvo" not in source
    assert "EU4AGRI — kako aplicirati?" not in source
    assert "Koji pozivi su trenutno otvoreni?" in source
    assert "Poticaji za male firme u Tešnju i ZDK" in source
    assert "/grants?page=1&page_size=20" in source
    assert "button.textContent = String(question || '')" in source
    assert "function buildSuggestionQuestions(grants)" in source
    assert "function renderSuggestionChips(questions)" in source


def test_build_suggestion_questions_from_visible_grants():
    source = APP_HTML.read_text(encoding="utf-8")
    helpers = _extract_function(
        source,
        "const FALLBACK_SUGGESTIONS",
        "function renderSuggestionChips(questions)",
    )
    grants = [
        {
            "title": "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
            "category": "Lokalni (Tešanj)",
        }
    ]
    script = (
        helpers
        + "\nconst grants = "
        + json.dumps(grants, ensure_ascii=False)
        + ";\nprocess.stdout.write(JSON.stringify({"
        + "fromGrant: buildSuggestionQuestions(grants),"
        + "empty: buildSuggestionQuestions([]),"
        + "xss: buildSuggestionQuestions([{title: '<img src=x onerror=alert(1)>', category: 'Lokalni (Tešanj)'}])"
        + "}));\n"
    )
    result = _run_js(script)
    chips = result["fromGrant"]
    assert 3 <= len(chips) <= 6
    assert chips[0].endswith(" — ko može aplicirati?")
    assert "TRA Tešanj EXPERTNET" in chips[0]
    assert "Poticaji u općini Tešanj" in chips
    assert result["empty"][:2] == [
        "Koji pozivi su trenutno otvoreni?",
        "Poticaji za male firme u Tešnju i ZDK",
    ]
    assert result["xss"][0].startswith("<img src=x onerror=alert(1)>")


def test_render_suggestion_chips_uses_text_content():
    source = APP_HTML.read_text(encoding="utf-8")
    helpers = _extract_function(
        source,
        "const FALLBACK_SUGGESTIONS",
        "async function refreshOpenCallsNotice()",
    )
    script = (
        helpers
        + """
const buttons = [];
const container = {
  replaceChildren() { buttons.length = 0; },
  appendChild(node) { buttons.push(node); },
};
global.document = {
  getElementById(id) { return id === 'suggestionList' ? container : null; },
  createElement() {
    return {
      className: '',
      type: '',
      attributes: {},
      listeners: {},
      _text: '',
      setAttribute(name, value) { this.attributes[name] = value; },
      addEventListener(name, handler) { this.listeners[name] = handler; },
      set textContent(value) { this._text = String(value); },
      get textContent() { return this._text; },
    };
  },
};
function askSuggestion() {}
renderSuggestionChips(['<img src=x onerror=alert(1)> — ko može aplicirati?']);
process.stdout.write(JSON.stringify(buttons.map((button) => button.textContent)));
"""
    )
    rendered = _run_js(script)
    assert rendered == ["<img src=x onerror=alert(1)> — ko može aplicirati?"]


def test_profile_fields_keep_ids_and_are_styled():
    source = APP_HTML.read_text(encoding="utf-8")
    assert 'id="profilePanel"' in source
    assert "Moj profil" in source
    assert 'id="profileActivity"' in source
    assert 'id="profileMunicipality"' in source
    assert 'id="profileSize"' in source
    assert "Sačuvaj profil" in source
    assert "Dodaj u kalendar" in source
    assert "Uključi obavijesti na ovom uređaju" in source
    assert "iOS 16.4" in source
    assert "calendar.js" in source
    assert "Google kalendar:" in source
    assert "webcal link" in source
    assert "notify_push_deadlines" in source
    assert "profile-form" in source
    assert "localStorage.getItem('finassist_token')" in source
    assert "company_size: document.getElementById('profileSize').value" in source
    assert 'id="freeUsageBadge"' in source
    assert "Preostalo danas:" in source
    assert "/me/usage" in source
    assert "pitch.html#cijene" in source
    assert "Pogledaj pakete" in source
    assert "Demo · 3 AI odgovora" not in source
    assert "demo/ai-answer" not in source
    assert "Registruj se besplatno – 3 AI odgovora dnevno" in source
    assert "auth.html?next=app.html" in source
    assert "Za slanje upita potrebna je besplatna registracija e-mailom." in source
    assert "refreshFreeUsage()" in source
    pitch = PITCH_HTML.read_text(encoding="utf-8")
    assert "Besplatna registracija e-mailom – 3 AI odgovora dnevno" in pitch
    auth = AUTH_HTML.read_text(encoding="utf-8")
    index = INDEX_HTML.read_text(encoding="utf-8")
    assert "app.html?mode=demo" not in auth
    assert "app.html?mode=demo" not in index
    assert "Isprobaj demo" not in auth
    assert "Isprobaj demo" not in index


def test_auth_and_index_headers_drop_eu_badge():
    auth = AUTH_HTML.read_text(encoding="utf-8")
    index = INDEX_HTML.read_text(encoding="utf-8")
    admin = ADMIN_HTML.read_text(encoding="utf-8")
    pitch = PITCH_HTML.read_text(encoding="utf-8")

    assert ">EU</span>" not in auth
    assert "EU Funds & Grants AI Platform" not in auth
    assert ">FA</span>" in auth
    assert "Poticaji i grantovi u BiH" in auth
    assert "Usklađeno s EU izvorima" not in index
    assert 'class="eu-stars"' not in index
    assert "EU zvijezde" not in index
    assert "Nismo povezani s EU ni s organima vlasti. EU sadržaj: CC BY 4.0." in index
    assert "FA" in admin
    assert 'aria-hidden="true">FA</span>' in pitch
    assert "Poticaji i grantovi u BiH" in pitch
    assert "FinAssistBH | Usluge i cijene" in pitch
    assert 'aria-hidden="true">EU</span>' not in pitch
    assert "EU Funds Intelligence" not in pitch
    assert "Investor Pitch" not in pitch
    assert "FinAssistBH nije povezan s Evropskom unijom ni s organima vlasti." in pitch


def test_empty_state_asks_for_sector_and_keeps_current_calls():
    source = APP_HTML.read_text(encoding="utf-8")
    assert "Koji vas sektor zanima?" in source
    assert "Aktuelni pozivi" in source
    assert 'id="sectorList"' in source
    assert 'id="locationList"' in source
    assert "Poljoprivreda" in source
    assert "Proizvodnja i industrija" in source
    assert "Obrt i male firme" in source
    assert "Digitalizacija i IT" in source
    assert "Turizam" in source
    assert "Energija i okoliš" in source
    assert "Zapošljavanje i mladi" in source
    assert "Kultura i sport" in source
    assert "NVO i udruženja" in source
    assert "Obrazovanje i nauka" in source
    assert "Start-up / pokretanje biznisa" in source
    assert "Cijela BiH" in source
    assert "button.textContent = sector.label" in source
    assert "Registruj se besplatno – 3 AI odgovora dnevno" in source
    assert "goToRegistration()" in source


def test_sector_matching_and_honest_empty_copy():
    source = APP_HTML.read_text(encoding="utf-8")
    helpers = _extract_function(
        source,
        "const SECTOR_OPTIONS",
        "function fillActivityIfEmpty(activity)",
    )
    expertnet = {
        "title": "TRA Tešanj EXPERTNET — sufinansiranje digitalizacije MMSP",
        "category": "Lokalni (Tešanj)",
        "description": "Sufinansira usluge digitalizacije za MMSP.",
        "sectors": ["digitalization"],
        "regions": ["BiH"],
    }
    script = (
        "global.document = { getElementById() { return { value: '' }; } };\n"
        + helpers
        + "\nconst grants = "
        + json.dumps([expertnet], ensure_ascii=False)
        + ";\nprocess.stdout.write(JSON.stringify({"
        + "digital: grantsForSector(grants, 'digitalizacija').map(g => g.title),"
        + "agro: grantsForSector(grants, 'poljoprivreda').map(g => g.title),"
        + "question: buildSectorQuestion('poljoprivreda')"
        + "}));\n"
    )
    result = _run_js(script)
    assert result["digital"] == [expertnet["title"]]
    assert result["agro"] == []
    assert "poljoprivredu" in result["question"]
    assert "Bosni i Hercegovini" in result["question"]
    assert "Trenutno nema potvrđenog otvorenog poziva za" in source
    assert "sačuvajte djelatnost i općinu u Moj profil" in source
    assert "fillActivityIfEmpty(sector.activity)" in source


def test_index_hero_uses_bih_flag_map():
    index = INDEX_HTML.read_text(encoding="utf-8")
    assert 'id="bih-map-title"' in index
    assert "Karta Bosne i Hercegovine" in index
    assert 'clipPath id="bih-country-clip"' in index
    assert 'clip-path="url(#bih-country-clip)"' in index
    assert "#002395" in index
    assert "#FECB00" in index
    assert "Natural Earth" in index
    assert "public domain" in index
    assert "Tešanj" in index
    assert "Više mogućnosti za" in index
    assert "Realniji oblik BiH" not in index
    assert "Zeničko-dobojski" not in index
    assert "M118 36" not in index
