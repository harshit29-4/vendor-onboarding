"""Sends a message as a real email through Gmail, to one test inbox and to nobody else.

The sample vendors have made-up addresses that cannot receive mail, and visitors must never
be able to write to strangers from this account. So the vendor's own address is only named in
the text. Without the settings, messages stay in the simulated outbox.
"""

import smtplib
import ssl
from email.message import EmailMessage

from app import settings

HOST, PORT, SECONDS = "smtp.gmail.com", 465, 15


def send(to, subject, body, link=None):
    """Returns one line for the case history, or None if Gmail is not set up.

    The settings are read each time, so they work without a restart. A failed email never
    stops the case.
    """
    address = settings.get("GMAIL_ADDRESS")
    # Google shows the app password in groups of four. The spaces are not part of it.
    password = (settings.get("GMAIL_APP_PASSWORD") or "").replace(" ", "")
    inbox = settings.get("TEST_INBOX") or address
    if not address or not password:
        return None
    email = EmailMessage()
    email["Subject"] = " ".join(subject.split())
    email["From"], email["To"] = address, inbox
    note = f"Test email from the vendor onboarding demo. In real use it goes to {to}."
    email.set_content("\n\n".join(filter(None, [note, body, link and f"Reply here: {link}"])))
    try:
        with smtplib.SMTP_SSL(HOST, PORT, timeout=SECONDS,
                              context=ssl.create_default_context()) as server:
            server.login(address, password)
            server.send_message(email)
    except smtplib.SMTPAuthenticationError:
        return "The real email was not sent: Gmail did not accept the address or the app password"
    except (smtplib.SMTPException, OSError):
        return "The real email was not sent: Gmail could not be reached or refused it"
    return f"Sent as a real email to the test inbox {_hidden(inbox)}"


def _hidden(address):
    """The demo can be public, so the page shows only part of the address."""
    name, _, domain = address.partition("@")
    return f"{name[:2]}***@{domain}"
