"""SMTP delivery for authentication emails using encrypted PostgreSQL storage."""

from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr

from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.vault.system_smtp import SystemSmtpService
from shared.exceptions import ProviderUnavailableError

_system_smtp = SystemSmtpService()


def send_password_reset_email(
    recipient: str,
    reset_url: str,
    *,
    db: Session | None = None,
) -> None:
    config = _system_smtp.resolve_runtime_smtp_config(db, settings=get_settings())
    if not config.use_ssl and not config.use_starttls:
        raise ProviderUnavailableError("SMTP must use SSL or STARTTLS.")

    message = EmailMessage()
    message["Subject"] = "Reset your CodeLens AI password"
    message["From"] = (
        config.sender
        if "<" in config.sender
        else formataddr(("CODELENS_AI", config.sender))
    )
    message["To"] = recipient
    message.set_content(
        "A password reset was requested for your CodeLens AI account.\n\n"
        f"Use this link within 15 minutes to choose a new password:\n{reset_url}\n\n"
        "If you did not request this, you can ignore this email."
    )

    context = ssl.create_default_context()
    password = config.password
    try:
        if config.use_ssl:
            with smtplib.SMTP_SSL(
                config.host,
                config.port,
                timeout=config.timeout_seconds,
                context=context,
            ) as server:
                server.login(config.username, password)
                server.send_message(message)
            return

        with smtplib.SMTP(
            config.host,
            config.port,
            timeout=config.timeout_seconds,
        ) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(config.username, password)
            server.send_message(message)
    finally:
        password = ""
        config.password = ""
