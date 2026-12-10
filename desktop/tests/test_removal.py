import os
import smtplib
import unittest
from unittest.mock import Mock, patch

from removal import MailSettings, build_request, submit_request


ENV = {
    "CLEARTRACE_SMTP_HOST": "smtp.example.test",
    "CLEARTRACE_SMTP_FROM": "zinnelia@example.test",
    "CLEARTRACE_SMTP_PASSWORD": "fictional-password",
}
NAME = "Zinnelia Fictionvale"


class RemovalTests(unittest.TestCase):
    @patch.dict(os.environ, ENV, clear=True)
    def test_build_request_only_for_supported_broker_and_minimizes_content(self):
        settings = MailSettings.from_environment()
        self.assertNotIn(ENV["CLEARTRACE_SMTP_PASSWORD"], repr(settings))
        message = build_request("cognism.com", NAME, settings)
        self.assertEqual(str(message["To"]), "privacy@cognism.com")
        self.assertEqual(str(message["From"]), ENV["CLEARTRACE_SMTP_FROM"])
        self.assertIn(NAME, message.get_content())
        self.assertNotIn(ENV["CLEARTRACE_SMTP_PASSWORD"], message.as_string())
        self.assertEqual(str(build_request("liveramp.com", NAME, settings)["To"]), "ukprivacy@liveramp.com")
        with self.assertRaises(KeyError):
            build_request("other.example", NAME, settings)

    @patch.dict(os.environ, ENV, clear=True)
    def test_config_rejects_plaintext_port_and_malformed_sender(self):
        for field, value in (("CLEARTRACE_SMTP_PORT", "25"), ("CLEARTRACE_SMTP_FROM", "name@@example.test"),
                             ("CLEARTRACE_SMTP_FROM", "name@example.test\nBcc: attacker@example.test")):
            with self.subTest(field=field), patch.dict(os.environ, {field: value}):
                with self.assertRaises(ValueError):
                    MailSettings.from_environment()

    @patch.dict(os.environ, ENV, clear=True)
    @patch("removal.smtplib.SMTP_SSL")
    def test_implicit_tls_authenticates_then_sends_to_exactly_one_broker(self, smtp):
        settings = MailSettings.from_environment()
        message = build_request("cognism.com", NAME, settings)
        self.assertEqual(submit_request(message, settings), "sent")
        client = smtp.return_value
        self.assertEqual(smtp.call_args.args, (settings.host, 465))
        self.assertTrue(smtp.call_args.kwargs["context"].check_hostname)
        self.assertEqual([call[0] for call in client.method_calls], ["login", "send_message", "close"])
        client.send_message.assert_called_once_with(message, from_addr=settings.sender,
                                                    to_addrs=["privacy@cognism.com"])

    @patch.dict(os.environ, {**ENV, "CLEARTRACE_SMTP_PORT": "587"}, clear=True)
    @patch("removal.smtplib.SMTP")
    def test_starttls_is_required_before_authentication(self, smtp):
        settings = MailSettings.from_environment()
        message = build_request("cognism.com", NAME, settings)
        self.assertEqual(submit_request(message, settings), "sent")
        client = smtp.return_value
        self.assertEqual([call[0] for call in client.method_calls],
                         ["starttls", "login", "send_message", "close"])
        client.reset_mock()
        client.starttls.side_effect = smtplib.SMTPNotSupportedError("no TLS")
        self.assertEqual(submit_request(message, settings), "failed")
        client.login.assert_not_called()
        client.send_message.assert_not_called()

    @patch.dict(os.environ, ENV, clear=True)
    def test_disconnect_after_sending_is_ambiguous_and_is_not_retried(self):
        settings = MailSettings.from_environment()
        message = build_request("cognism.com", NAME, settings)
        for error, outcome in [
            (smtplib.SMTPServerDisconnected("connection lost"), "unknown"),
            (smtplib.SMTPDataError(550, b"request rejected"), "rejected"),
        ]:
            with self.subTest(outcome=outcome):
                smtp = Mock()
                smtp.return_value.send_message.side_effect = error
                with patch("removal.smtplib.SMTP_SSL", smtp):
                    self.assertEqual(submit_request(message, settings), outcome)
                smtp.return_value.send_message.assert_called_once()
