"""Admin login prompt and safe post-auth redirects."""

import json
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
ADMIN_HTML = FRONTEND / "admin.html"
AUTH_HTML = FRONTEND / "auth.html"


def _extract_function(source: str, signature: str, next_marker: str) -> str:
    start = source.index(signature)
    end = source.index(next_marker, start)
    return source[start:end]


def test_admin_html_offers_login_and_logout_in_bosnian():
    source = ADMIN_HTML.read_text(encoding="utf-8")
    assert "Samo administratori iz ADMIN_EMAILS." in source
    assert "FinAssistBH nije povezan s EU ni s organima vlasti. EU sadržaj: CC BY 4.0." in source
    assert "auth.html?next=admin.html" in source
    assert "Prijava" in source
    assert "Ovaj nalog nije u ADMIN_EMAILS" in source
    assert "Odjava" in source
    assert "showLoginPrompt" in source
    assert "showForbiddenPrompt" in source
    assert "session-email" in source
    assert "emailEl.textContent" in source
    assert "Prijavite se kao administrator." in source
    assert "Nacrti za provjeru" in source
    assert "Odobri" in source
    assert "Odbij" in source
    assert "/admin/drafts" in source
    assert "Odaberi sve" in source
    assert "Odobri odabrane" in source
    assert "/admin/calls/bulk-approve" in source
    assert "filter-deadline" in source


def test_auth_html_keeps_working_template_strings_and_safe_next():
    source = AUTH_HTML.read_text(encoding="utf-8")
    assert "const url = `${API_BASE}${endpoint}`;" in source
    assert "\\( {API_BASE}" not in source
    assert "function safeNextPage(nextValue)" in source
    assert "ALLOWED_NEXT_PAGES = ['admin.html', 'app.html']" in source
    assert "window.location.href = postAuthRedirect()" in source
    assert source.count("postAuthRedirect()") >= 3


def test_safe_next_page_allows_only_admin_and_app():
    source = AUTH_HTML.read_text(encoding="utf-8")
    helper = _extract_function(
        source,
        "const ALLOWED_NEXT_PAGES",
        "function postAuthRedirect()",
    )
    cases = [
        "admin.html",
        "app.html",
        "https://evil.example/phish",
        "//evil.example",
        "/admin.html",
        "admin.html?x=1",
        "../admin.html",
        "pitch.html",
        "Admin.html",
        "",
        None,
    ]
    script = (
        helper
        + "\nconst cases = "
        + json.dumps(cases)
        + ";\nprocess.stdout.write(JSON.stringify(cases.map(safeNextPage)));\n"
    )
    completed = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    result = json.loads(completed.stdout)
    assert result[0] == "admin.html"
    assert result[1] == "app.html"
    assert result[2:] == ["app.html"] * (len(cases) - 2)
