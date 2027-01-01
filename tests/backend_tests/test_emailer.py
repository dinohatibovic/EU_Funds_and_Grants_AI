"""SMTP and optional Brevo email delivery."""

from __future__ import annotations

from email.message import EmailMessage

from backend.app.services.emailer import send_email


class _FakeSMTP:
    def __init__(self, host, port, timeout=20):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.started_tls = False
        self.logged_in = None
        self.sent = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def starttls(self):
        self.started_tls = True

    def login(self, username, password):
        self.logged_in = (username, password)

    def send_message(self, message: EmailMessage):
        self.sent = message


def test_smtp_uses_display_name_and_starttls(monkeypatch):
    captured = {}

    def factory(host, port, timeout=20):
        smtp = _FakeSMTP(host, port, timeout)
        captured["smtp"] = smtp
        return smtp

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-value")
    monkeypatch.setenv("SMTP_FROM", "sender@example.com")
    monkeypatch.delenv("SMTP_FROM_NAME", raising=False)
    monkeypatch.delenv("EMAIL_FROM_NAME", raising=False)
    monkeypatch.setattr("backend.app.services.emailer.smtplib.SMTP", factory)

    status = send_email("klijent@example.com", "Podsjetnik", "Rok ističe uskoro.")

    smtp = captured["smtp"]
    assert status == "sent"
    assert smtp.host == "smtp.gmail.com"
    assert smtp.port == 587
    assert smtp.started_tls is True
    assert smtp.logged_in == ("sender@example.com", "app-password-value")
    assert smtp.sent["From"] == "GrantAsistent <sender@example.com>"
    assert smtp.sent["To"] == "klijent@example.com"


def test_smtp_from_name_env_overrides_default(monkeypatch):
    captured = {}

    def factory(host, port, timeout=20):
        smtp = _FakeSMTP(host, port, timeout)
        captured["smtp"] = smtp
        return smtp

    monkeypatch.setenv("EMAIL_PROVIDER", "smtp")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_USERNAME", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "app-password-value")
    monkeypatch.setenv("SMTP_FROM", "sender@example.com")
    monkeypatch.setenv("SMTP_FROM_NAME", "Custom Sender")
    monkeypatch.setattr("backend.app.services.emailer.smtplib.SMTP", factory)

    send_email("klijent@example.com", "Tema", "Tijelo")
    assert captured["smtp"].sent["From"] == "Custom Sender <sender@example.com>"


def test_brevo_posts_https_without_logging_secrets(monkeypatch, caplog):
    captured = {}

    class _Response:
        status_code = 201

    def fake_post(url, json=None, headers=None, timeout=20):
        captured["url"] = url
        captured["timeout"] = timeout
        captured["headers"] = headers or {}
        captured["json"] = json or {}
        return _Response()

    monkeypatch.setenv("EMAIL_PROVIDER", "brevo")
    monkeypatch.setenv("BREVO_API_KEY", "secret-brevo-key")
    monkeypatch.setenv("EMAIL_FROM_ADDRESS", "sender@example.com")
    monkeypatch.setenv("EMAIL_FROM_NAME", "GrantAsistent")
    monkeypatch.setattr("backend.app.services.emailer.requests.post", fake_post)

    with caplog.at_level("INFO"):
        status = send_email("klijent@example.com", "Tema", "Tijelo")

    assert status == "sent"
    assert captured["url"] == "https://api.brevo.com/v3/smtp/email"
    assert captured["timeout"] == 20
    assert captured["headers"]["api-key"] == "secret-brevo-key"
    assert captured["json"]["sender"]["email"] == "sender@example.com"
    assert "secret-brevo-key" not in caplog.text
