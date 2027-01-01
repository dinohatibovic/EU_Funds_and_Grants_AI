"""Configurable email delivery. Missing provider logs and no-ops."""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

import requests

logger = logging.getLogger("eu_grants_api")

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
EMAIL_TIMEOUT_SECONDS = 20
DEFAULT_FROM_NAME = "GrantAsistent"


def _from_name() -> str:
    name = (
        os.getenv("SMTP_FROM_NAME")
        or os.getenv("EMAIL_FROM_NAME")
        or DEFAULT_FROM_NAME
    ).strip()
    return name or DEFAULT_FROM_NAME


def send_email(to_email: str, subject: str, body: str) -> str:
    provider = (os.getenv("EMAIL_PROVIDER") or "").strip().lower()
    if not provider or provider in {"none", "log", "noop"}:
        logger.info("Email no-op (%s) to=%s subject=%s", provider or "unset", to_email, subject)
        return "logged"

    if provider == "brevo":
        return _send_brevo(to_email, subject, body)

    if provider == "smtp":
        return _send_smtp(to_email, subject, body)

    logger.warning("Nepoznat EMAIL_PROVIDER=%s — email se ne šalje.", provider)
    return "logged"


def _send_smtp(to_email: str, subject: str, body: str) -> str:
    host = os.getenv("SMTP_HOST")
    port = int(os.getenv("SMTP_PORT") or "587")
    username = os.getenv("SMTP_USERNAME") or ""
    password = os.getenv("SMTP_PASSWORD") or ""
    from_email = os.getenv("SMTP_FROM") or username
    if not host or not from_email:
        logger.warning("SMTP_HOST/SMTP_FROM nisu postavljeni — email se ne šalje.")
        return "logged"
    message = EmailMessage()
    message["From"] = formataddr((_from_name(), from_email))
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)
    with smtplib.SMTP(host, port, timeout=EMAIL_TIMEOUT_SECONDS) as smtp:
        smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)
    return "sent"


def _send_brevo(to_email: str, subject: str, body: str) -> str:
    api_key = (os.getenv("BREVO_API_KEY") or "").strip()
    from_email = (os.getenv("EMAIL_FROM_ADDRESS") or "").strip()
    if not api_key or not from_email:
        logger.warning(
            "BREVO_API_KEY/EMAIL_FROM_ADDRESS nisu postavljeni — email se ne šalje."
        )
        return "logged"

    payload = {
        "sender": {"name": _from_name(), "email": from_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": body,
    }
    try:
        response = requests.post(
            BREVO_API_URL,
            json=payload,
            headers={
                "accept": "application/json",
                "content-type": "application/json",
                "api-key": api_key,
            },
            timeout=EMAIL_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        logger.warning("Brevo slanje nije uspjelo zbog mrežne greške.")
        return "logged"

    if 200 <= response.status_code < 300:
        logger.info("Brevo email poslan to=%s subject=%s", to_email, subject)
        return "sent"
    logger.warning("Brevo slanje nije uspjelo status=%s", response.status_code)
    return "logged"
