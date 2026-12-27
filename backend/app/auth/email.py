"""SMTP delivery for authentication emails."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from backend.app.core.config import get_settings
from shared.exceptions import ProviderUnavailableError


def send_password_reset_email(recipient: str, reset_url: str) -> None:
    settings = get_settings()
    if not settings.mail_enabled:
        raise ProviderUnavailableError("Password reset email is not enabled.")

    required_settings = (
        settings.mail_host,
        settings.mail_username,
        settings.mail_password,
        settings.mail_from,
    )
    if not all(required_settings):
        raise ProviderUnavailableError("Password reset email is not fully configured.")
    if not settings.mail_use_ssl and not settings.mail_use_starttls:
        raise ProviderUnavailableError("SMTP must use SSL or STARTTLS.")

    message = EmailMessage()
    message["Subject"] = "Reset your CodeLens AI password"
    message["From"] = (
        settings.mail_from
        if "<" in settings.mail_from
        else formataddr(("CODELENS_AI", settings.mail_from))
    )
    message["To"] = recipient
    message.set_content(
        "A password reset was requested for your CodeLens AI account.\n\n"
        f"Use this link within 15 minutes to choose a new password:\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )

    context = ssl.create_default_context()
    if settings.mail_use_ssl:
        with smtplib.SMTP_SSL(
            settings.mail_host,
            settings.mail_port,
            timeout=settings.mail_timeout_seconds,
            context=context,
        ) as server:
            server.login(settings.mail_username, settings.mail_password)
            server.send_message(message)
        return

    with smtplib.SMTP(
        settings.mail_host,
        settings.mail_port,
        timeout=settings.mail_timeout_seconds,
    ) as server:
        server.ehlo()
        server.starttls(context=context)
        server.ehlo()
        server.login(settings.mail_username, settings.mail_password)
        server.send_message(message)
