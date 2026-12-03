"""Sends email through SMTP when SMTP_HOST is configured.

Without it: in development the email is printed to the console; in test it is kept in `outbox`;
in production nothing is sent and an error is logged.
"""
import asyncio
import html
import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

log = logging.getLogger("notes.mail")

# Emails "sent" while running tests without SMTP (newest last).
outbox: list[dict] = []


def is_email_configured() -> bool:
    """True when real email delivery is configured."""
    return bool(settings.SMTP_HOST)


def escape_html(text: str) -> str:
    """Escapes untrusted text (e.g. a user's name) for HTML email bodies."""
    return html.escape(str(text), quote=True)


def _send_smtp(message: EmailMessage) -> None:
    factory = smtplib.SMTP_SSL if settings.SMTP_SECURE else smtplib.SMTP
    with factory(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
        if not settings.SMTP_SECURE:
            try:
                server.starttls()
            except smtplib.SMTPNotSupportedError:
                pass
        if settings.SMTP_USER:
            server.login(settings.SMTP_USER, settings.SMTP_PASS or "")
        server.send_message(message)


async def send_mail(*, to: str, subject: str, text: str, html_body: str) -> None:
    """Sends one email.

    Raises:
        OSError / smtplib.SMTPException: If the SMTP server cannot be reached or rejects the message.
    """
    if settings.SMTP_HOST:
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = settings.MAIL_FROM, to, subject
        message.set_content(text)
        message.add_alternative(html_body, subtype="html")
        await asyncio.to_thread(_send_smtp, message)
        return
    if settings.NODE_ENV == "test":
        outbox.append({"to": to, "subject": subject, "text": text, "html": html_body})
        return
    if not settings.is_production:
        print(f"\n──── Email (SMTP not configured, printed instead) ────\nTo: {to}\nSubject: {subject}\n\n{text}\n"
              "─────────────────────────────────────────────────────\n")
        return
    log.error("Email to %s not sent: SMTP is not configured", to)
