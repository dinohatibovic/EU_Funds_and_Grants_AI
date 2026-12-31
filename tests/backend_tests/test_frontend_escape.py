"""Frontend escapeHtml must neutralize markup and attribute quotes."""

import json
import subprocess
from pathlib import Path

APP_HTML = Path(__file__).resolve().parents[2] / "frontend" / "src" / "app.html"


def _extract_escape_html() -> str:
    source = APP_HTML.read_text(encoding="utf-8")
    start = source.index("function escapeHtml(text)")
    end = source.index("function getTime()", start)
    return source[start:end]


def _run_escape_cases(cases: list[str]) -> list[str]:
    script = (
        _extract_escape_html()
        + "\nconst cases = "
        + json.dumps(cases)
        + ";\nprocess.stdout.write(JSON.stringify(cases.map(escapeHtml)));\n"
    )
    completed = subprocess.run(
        ["node", "-e", script],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(completed.stdout)


def test_escape_html_encodes_markup_and_quotes():
    raw = [
        """<img src=x onerror=alert(1)>""",
        """" onclick="alert(1)""",
        """' onclick='alert(1)""",
        """Tom & "Jerry" <script>""",
    ]
    escaped = _run_escape_cases(raw)

    assert escaped[0] == "&lt;img src=x onerror=alert(1)&gt;"
    assert '"' not in escaped[1]
    assert "&quot;" in escaped[1]
    assert "'" not in escaped[2]
    assert "&#39;" in escaped[2]
    assert escaped[3] == "Tom &amp; &quot;Jerry&quot; &lt;script&gt;"


def test_escape_html_is_safe_inside_double_quoted_attributes():
    payload = 'grant" onclick="alert(1)'
    escaped = _run_escape_cases([payload])[0]
    html = f'<button data-grant-id="{escaped}"></button>'
    assert 'onclick="' not in html
    assert "&quot;" in html


def test_app_html_call_sites_escape_attribute_values():
    source = APP_HTML.read_text(encoding="utf-8")
    assert 'data-grant-id="${escapeHtml(grantId)}"' in source
    assert 'href="${escapeHtml(url)}"' in source
    assert "function escapeHtml(text)" in source
    assert '.replace(/"/g, \'&quot;\')' in source
    assert ".replace(/'/g, '&#39;')" in source
