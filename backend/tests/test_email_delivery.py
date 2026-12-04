"""Email provider failures must never disclose reset tokens or downgrade TLS."""
import contextlib
import io
import os
from pathlib import Path
import smtplib
import sys
import unittest
from unittest.mock import MagicMock, patch

os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import BackgroundTasks, HTTPException
from routers.users import forgot_password
from schemas import ForgotPasswordRequest
from services import auth_email, feedback_email
from services.rate_limit import auth_rate_limiter
from starlette.requests import Request


class EmailDeliveryTests(unittest.TestCase):
    def test_reset_request_fails_uniformly_without_a_provider(self):
        auth_rate_limiter.reset()
        self.addCleanup(auth_rate_limiter.reset)
        db = MagicMock()
        request = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1234)})
        with patch("services.auth_email._get_setting", return_value=""):
            for email in ("existing@example.com", "unknown@example.com"):
                with self.subTest(email=email), self.assertRaises(HTTPException) as caught:
                    forgot_password(ForgotPasswordRequest(email=email), request, BackgroundTasks(), db)
                self.assertEqual(caught.exception.status_code, 503)
        db.query.assert_not_called()

    def test_missing_provider_does_not_log_reset_link(self):
        output = io.StringIO()
        with patch("services.auth_email._get_setting", side_effect=lambda key, default="": default), \
             contextlib.redirect_stdout(output):
            sent = auth_email.send_password_reset_email(
                to_email="user@example.com", user_name="Test", reset_url="https://example.com/reset?token=private-test-token",
            )
        self.assertFalse(sent)
        self.assertNotIn("private-test-token", output.getvalue())

    def test_brevo_reset_uses_configured_sender_and_key(self):
        settings = {"BREVO_API_KEY": "test-api-key", "BREVO_SENDER_EMAIL": "verified@example.com"}
        response = MagicMock(status_code=201)
        with patch("services.auth_email._get_setting", side_effect=lambda key, default="": settings.get(key, default)), \
             patch("services.auth_email.httpx.post", return_value=response) as post:
            self.assertTrue(auth_email.send_password_reset_email(
                to_email="user@example.com", user_name="Test", reset_url="https://example.com/reset?token=test",
            ))
        self.assertEqual(post.call_args.kwargs["headers"]["api-key"], "test-api-key")
        self.assertEqual(post.call_args.kwargs["json"]["sender"]["email"], "verified@example.com")
        self.assertIn("https://example.com/reset?token=test", post.call_args.kwargs["json"]["textContent"])

    def test_brevo_rejection_is_not_treated_as_sent(self):
        settings = {"BREVO_API_KEY": "test-api-key", "BREVO_SENDER_EMAIL": "verified@example.com"}
        response = MagicMock(status_code=401, text='{"code":"unauthorized","message":"Invalid API key"}')
        with patch("services.auth_email._get_setting", side_effect=lambda key, default="": settings.get(key, default)), \
             patch("services.auth_email.httpx.post", return_value=response):
            self.assertFalse(auth_email.send_password_reset_email(
                to_email="user@example.com", user_name="Test", reset_url="https://example.com/reset?token=test",
            ))

    def test_smtp_tls_failure_never_authenticates_or_sends(self):
        settings = {"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587",
                    "SMTP_USER": "test-user", "SMTP_PASSWORD": "test-password"}
        for module in (auth_email, feedback_email):
            with self.subTest(module=module.__name__):
                smtp = MagicMock()
                smtp.starttls.side_effect = smtplib.SMTPNotSupportedError("TLS unavailable")
                factory = MagicMock()
                factory.return_value.__enter__.return_value = smtp
                with patch.object(module, "_get_setting", side_effect=lambda key, default="": settings.get(key, default)), \
                     patch.object(module.smtplib, "SMTP", factory):
                    if module is auth_email:
                        sent = module.send_password_reset_email(
                            to_email="user@example.com", user_name="Test", reset_url="https://example.com/reset?token=test",
                        )
                    else:
                        sent = module.send_bug_report_email(report_id=1, bug_type="ui", description="Test")
                self.assertFalse(sent)
                smtp.login.assert_not_called()
                smtp.send_message.assert_not_called()
