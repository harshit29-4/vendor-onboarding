"""Real email, with a pretend Gmail."""

import smtplib

import pytest

from app import mail, settings


class PretendGmail:
    sent, error = [], None

    def __init__(self, host, port, timeout, context):
        assert (host, port) == ("smtp.gmail.com", 465)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def login(self, address, password):
        assert (address, password) == ("demo@gmail.example", "abcdefghijklmnop")
        if self.error:
            raise self.error

    def send_message(self, email):
        self.sent.append(email)


@pytest.fixture
def gmail(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ENV_FILE", tmp_path / "none")
    for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD", "TEST_INBOX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", PretendGmail)
    monkeypatch.setattr(PretendGmail, "sent", [])
    monkeypatch.setattr(PretendGmail, "error", None)
    return monkeypatch


def set_up(gmail, **more):
    values = {"GMAIL_ADDRESS": "demo@gmail.example", "GMAIL_APP_PASSWORD": "abcd efgh ijkl mnop"}
    for name, value in {**values, **more}.items():
        gmail.setenv(name, value)


def test_without_settings_there_is_no_real_email(gmail):
    assert mail.send("a@b.example", "Hello", "Text") is None
    gmail.setenv("GMAIL_ADDRESS", "demo@gmail.example")
    assert mail.send("a@b.example", "Hello", "Text") is None


@pytest.mark.parametrize("inbox", [None, "inbox@test.example"])
def test_an_email_goes_only_to_the_test_inbox(gmail, inbox):
    set_up(gmail, **({"TEST_INBOX": inbox} if inbox else {}))
    result = mail.send("vendor@firm.example", "Hello\nBcc: x@y.example", "Dear vendor",
                       "http://x/reply/1")
    [email] = PretendGmail.sent
    assert email["To"] == (inbox or "demo@gmail.example")
    assert email["Bcc"] is None and email["Cc"] is None
    text = email.get_content()
    assert "In real use it goes to vendor@firm.example" in text
    assert "Dear vendor" in text and "http://x/reply/1" in text
    assert "real email" in result and (inbox or "demo@gmail.example") not in result


@pytest.mark.parametrize("error, words", [
    (smtplib.SMTPAuthenticationError(535, b"no"), "app password"),
    (TimeoutError(), "could not be reached"), (smtplib.SMTPDataError(550, b"no"), "refused")])
def test_a_failed_email_is_reported_and_not_raised(gmail, error, words):
    set_up(gmail)
    gmail.setattr(PretendGmail, "error", error)
    result = mail.send("a@b.example", "Hello", "Text")
    assert "not sent" in result and words in result
    assert "abcd" not in result
