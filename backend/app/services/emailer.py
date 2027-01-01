"""Configurable email delivery. Missing provider logs and no-ops."""

from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger("eu_grants_api")


def send_email(to_email: str, subject: str, body: str) -> str:
    provider = (os.getenv("EMAIL_PROVIDER") or "").strip().lower()
    if not provider or provider in {"none", "log", "noop"}:
        logger.info("Email no-op (%s) to=%s subject=%s", provider or "unset", to_email, subject)
        return "logged"

    if provider == "smtp":
        host = os.getenv("SMTP_HOST")
        port = int(os.getenv("SMTP_PORT") or "587")
        username = os.getenv("SMTP_USERNAME") or ""
        password = os.getenv("SMTP_PASSWORD") or ""
        from_email = os.getenv("SMTP_FROM") or username
        if not host or not from_email:
            logger.warning("SMTP_HOST/SMTP_FROM nisu postavljeni — email se ne šalje.")
            return "logged"
        message = EmailMessage()
        message["From"] = from_email
        message["To"] = to_email
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(host, port, timeout=20) as smtp:
            smtp.starttls()
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
        return "sent"

    logger.warning("Nepoznat EMAIL_PROVIDER=%s — email se ne šalje.", provider)
    return "logged"
