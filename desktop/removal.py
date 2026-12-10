"""Submission to broker-published privacy email addresses using authenticated TLS."""
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import os
import re
import smtplib
import ssl

from discovery import public_term


@dataclass(frozen=True)
class RemovalChannel:
    recipient: str
    policy: str
    eligibility: str = ""


CHANNELS = {
    "cognism.com": RemovalChannel(
        "privacy@cognism.com", "https://www.cognism.com/en/privacy-policy"),
    "liveramp.com": RemovalChannel(
        "ukprivacy@liveramp.com", "https://liveramp.com/uk/privacy/service-privacy-policy",
        "This email route is for UK residents."),
}


@dataclass(frozen=True)
class MailSettings:
    host: str
    port: int
    sender: str
    username: str
    password: str = field(repr=False)

    @classmethod
    def from_environment(cls):
        host = os.environ.get("CLEARTRACE_SMTP_HOST", "").strip()
        sender = os.environ.get("CLEARTRACE_SMTP_FROM", "").strip()
        username = os.environ.get("CLEARTRACE_SMTP_USER", "").strip() or sender
        password = os.environ.get("CLEARTRACE_SMTP_PASSWORD", "")
        port = os.environ.get("CLEARTRACE_SMTP_PORT", "465")
        if not host or not sender or not password:
            raise ValueError("Set CLEARTRACE_SMTP_HOST, CLEARTRACE_SMTP_FROM and "
                             "CLEARTRACE_SMTP_PASSWORD before launching ClearTrace.")
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", host) or port not in ("465", "587"):
            raise ValueError("Use a mail server hostname and port 465 (TLS) or 587 (STARTTLS).")
        try:
            address = Address(addr_spec=sender)
        except (ValueError, HeaderParseError):
            raise ValueError("Set CLEARTRACE_SMTP_FROM to a single email address.") from None
        if not address.domain or address.addr_spec != sender:
            raise ValueError("Set CLEARTRACE_SMTP_FROM to a single email address.")
        return cls(host, int(port), sender, username, password)


def build_request(domain, subject_name, settings):
    channel = CHANNELS[domain]
    name = public_term(subject_name)
    msg = EmailMessage()
    msg["From"] = settings.sender
    msg["To"] = channel.recipient
    msg["Subject"] = "Personal data deletion and opt-out request"
    msg["Date"] = formatdate()
    msg["Message-ID"] = make_msgid(domain=settings.sender.rsplit("@", 1)[-1])
    msg.set_content(
        f"Hello,\n\nI am requesting deletion of personal data about me and opting out of "
        f"its sale or sharing where applicable. My name is {name}. "
        "Please confirm when you have processed this request. If you need more information "
        "to verify the request, please reply with your official verification process.\n\n"
        "Thank you.\n"
    )
    return msg


def submit_request(message, settings):
    """Return sent, rejected, failed before sending, or delivery unknown."""
    client = None
    sending = False
    try:
        context = ssl.create_default_context()
        if settings.port == 465:
            client = smtplib.SMTP_SSL(settings.host, settings.port, timeout=15, context=context)
        else:
            client = smtplib.SMTP(settings.host, settings.port, timeout=15)
            client.starttls(context=context)
        client.login(settings.username, settings.password)
        sending = True
        client.send_message(message, from_addr=settings.sender, to_addrs=[str(message["To"])])
        return "sent"
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError):
        return "rejected"
    except (OSError, smtplib.SMTPException, UnicodeError):
        return "unknown" if sending else "failed"
    finally:
        if client is not None:
            try:
                client.close()
            except OSError:
                pass
