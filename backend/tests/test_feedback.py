"""Unit and integration tests for community reviews and bug report submission + SMTP delivery."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import get_db
from models import BugReport, Review, User
from routers import feedback as feedback_route
from security import create_access_token


class FeedbackRouterTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)

        with self.engine.begin() as conn:
            conn.execute(CreateTable(User.__table__))
            conn.execute(CreateTable(Review.__table__))
            conn.execute(CreateTable(BugReport.__table__))

        with Session(self.engine) as db:
            user = User(
                id=1,
                name="Mihai",
                email="mihai@example.test",
                password="hashed-password",
                seller_type="private",
            )
            db.add(user)
            db.commit()

        app = FastAPI()
        app.include_router(feedback_route.router)

        def session_dep():
            with Session(self.engine) as session:
                yield session

        app.dependency_overrides[get_db] = session_dep
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_guest_and_authenticated_reviews_persist_and_return_newest_first(self):
        self.assertEqual(self.client.get("/feedback/reviews").json(), [])

        # Guest anonymous review
        r1 = self.client.post(
            "/feedback/reviews",
            json={"rating": 5, "feedback": "Super platforma pentru verificat masini!"},
        )
        self.assertEqual(r1.status_code, 201, r1.text)
        body1 = r1.json()
        self.assertIsNone(body1["author_name"])
        self.assertEqual(body1["rating"], 5)

        # Guest named review
        r2 = self.client.post(
            "/feedback/reviews",
            json={"rating": 4, "feedback": "Rapid si clar.", "author_name": "  Ana  "},
        )
        self.assertEqual(r2.status_code, 201, r2.text)
        self.assertEqual(r2.json()["author_name"], "Ana")

        # Authenticated user review (cookie overrides submitted author_name)
        token = create_access_token(1)
        r3 = self.client.post(
            "/feedback/reviews",
            json={"rating": 5, "feedback": "Exact ce aveam nevoie!", "author_name": "Ignored"},
            cookies={"access_token": token},
        )
        self.assertEqual(r3.status_code, 201, r3.text)
        self.assertEqual(r3.json()["author_name"], "Mihai")

        listed = self.client.get("/feedback/reviews")
        self.assertEqual(listed.status_code, 200)
        items = listed.json()
        self.assertEqual([item["id"] for item in items], [r3.json()["id"], r2.json()["id"], r1.json()["id"]])

    def test_review_validation_rejects_empty_feedback_or_invalid_rating(self):
        self.assertEqual(
            self.client.post("/feedback/reviews", json={"rating": 0, "feedback": "ok"}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/feedback/reviews", json={"rating": 6, "feedback": "ok"}).status_code,
            422,
        )
        self.assertEqual(
            self.client.post("/feedback/reviews", json={"rating": 5, "feedback": "   "}).status_code,
            422,
        )

    def test_bug_report_sends_via_brevo_http_api(self):
        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.text = '{"messageId":"<123@brevo>"}'

        env = {
            "BREVO_API_KEY": "xkeysib-test-key",
            "BREVO_SENDER_EMAIL": "faceauto.team@outlook.com",
            "WEB3FORMS_ACCESS_KEY": "",
            "SMTP_HOST": "",
        }
        with (
            patch.dict(os.environ, env, clear=False),
            patch("services.feedback_email.httpx.post", return_value=mock_response) as mock_post,
        ):
            res = self.client.post(
                "/feedback/bugs",
                json={
                    "type": "ui",
                    "description": "Dark mode border contrast issue",
                    "email": "user@example.test",
                    "page_url": "http://localhost:5173/",
                },
            )

        self.assertEqual(res.status_code, 201, res.text)
        self.assertNotIn("faceauto.team@outlook.com", res.text)
        self.assertIsNone(res.json()["web3forms_key"])
        mock_post.assert_called_once()
        sent_payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(sent_payload["to"], [{"email": "faceauto.team@outlook.com"}])
        self.assertEqual(sent_payload["replyTo"], {"email": "user@example.test"})
        self.assertIn("Dark mode border contrast issue", sent_payload["textContent"])

        with Session(self.engine) as db:
            saved = db.get(BugReport, res.json()["id"])
            self.assertIsNotNone(saved)
            self.assertTrue(saved.email_sent)

    def test_bug_report_returns_web3forms_key_for_client_delivery(self):
        env = {"BREVO_API_KEY": "", "WEB3FORMS_ACCESS_KEY": "test-web3forms-key", "SMTP_HOST": ""}
        with patch.dict(os.environ, env, clear=False):
            res = self.client.post(
                "/feedback/bugs",
                json={
                    "type": "ui",
                    "description": "Button misaligned on mobile",
                    "email": "user@example.test",
                    "page_url": "http://localhost:5173/",
                },
            )

        self.assertEqual(res.status_code, 201, res.text)
        body = res.json()
        self.assertEqual(body["web3forms_key"], "test-web3forms-key")
        self.assertNotIn("faceauto.team@outlook.com", res.text)

        with Session(self.engine) as db:
            saved = db.get(BugReport, body["id"])
            self.assertIsNotNone(saved)

    def test_bug_email_completes_before_http_response_starts(self):
        env = {"BREVO_API_KEY": "test-key", "SMTP_HOST": ""}
        with patch.dict(os.environ, env), patch(
            "routers.feedback.send_bug_report_email", return_value=True
        ) as send_email:
            async def request_bound_app(scope, receive, send):
                async def checked_send(message):
                    if message["type"] == "http.response.start":
                        send_email.assert_called_once()
                    await send(message)
                await self.client.app(scope, receive, checked_send)

            with TestClient(request_bound_app) as client:
                response = client.post("/feedback/bugs", json={
                    "type": "ui", "description": "Request-bound email delivery check",
                })
            self.assertEqual(response.status_code, 201)

    def test_bug_report_sends_smtp_email_to_default_address_and_persists(self):
        mock_smtp_instance = MagicMock()
        mock_smtp_cls = MagicMock()
        mock_smtp_cls.return_value.__enter__.return_value = mock_smtp_instance

        env = {
            "BREVO_API_KEY": "",
            "WEB3FORMS_ACCESS_KEY": "",
            "SMTP_HOST": "smtp.office365.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "noreply@faceauto.test",
            "SMTP_PASSWORD": "test-password",
            "SMTP_FROM": "noreply@faceauto.test",
        }
        with patch.dict(os.environ, env, clear=False), patch("services.feedback_email.smtplib.SMTP", mock_smtp_cls):
            res = self.client.post(
                "/feedback/bugs",
                json={
                    "type": "ui",
                    "description": "Filter dropdown overlaps on narrow screen",
                    "email": "reporter@example.test",
                    "page_url": "http://localhost:5173/listings",
                },
            )

        self.assertEqual(res.status_code, 201, res.text)
        body = res.json()
        self.assertEqual(body["status"], "received")
        # Ensure target email address is never leaked in API response
        self.assertNotIn("faceauto.team@outlook.com", res.text)

        mock_smtp_cls.assert_called_once_with("smtp.office365.com", 587, timeout=10)
        mock_smtp_instance.starttls.assert_called_once()
        mock_smtp_instance.login.assert_called_once_with("noreply@faceauto.test", "test-password")
        mock_smtp_instance.send_message.assert_called_once()
        sent_msg = mock_smtp_instance.send_message.call_args.args[0]
        self.assertEqual(sent_msg["To"], "faceauto.team@outlook.com")
        self.assertEqual(sent_msg["Reply-To"], "reporter@example.test")
        self.assertIn("Filter dropdown overlaps on narrow screen", sent_msg.get_content())

        with Session(self.engine) as db:
            saved = db.get(BugReport, body["id"])
            self.assertIsNotNone(saved)
            self.assertTrue(saved.email_sent)
            self.assertEqual(saved.bug_type, "ui")

    def test_bug_report_falls_back_to_db_when_smtp_unconfigured(self):
        with patch.dict(os.environ, {"BREVO_API_KEY": "", "WEB3FORMS_ACCESS_KEY": "", "SMTP_HOST": ""}, clear=False):
            res = self.client.post(
                "/feedback/bugs",
                json={"type": "data", "description": "Wrong price on listing 123"},
            )
        self.assertEqual(res.status_code, 201, res.text)
        self.assertNotIn("faceauto.team@outlook.com", res.text)

        with Session(self.engine) as db:
            saved = db.get(BugReport, res.json()["id"])
            self.assertIsNotNone(saved)
            self.assertFalse(saved.email_sent)

    def test_bug_report_falls_back_to_db_when_smtp_raises(self):
        env = {"BREVO_API_KEY": "", "WEB3FORMS_ACCESS_KEY": "", "SMTP_HOST": "smtp.office365.com", "SMTP_PORT": "587"}
        with (
            patch.dict(os.environ, env, clear=False),
            patch("services.feedback_email.smtplib.SMTP", side_effect=OSError("Connection refused")),
        ):
            res = self.client.post(
                "/feedback/bugs",
                json={"type": "performance", "description": "Slow search response"},
            )
        self.assertEqual(res.status_code, 201, res.text)
        self.assertNotIn("Connection refused", res.text)
        self.assertNotIn("faceauto.team@outlook.com", res.text)

        with Session(self.engine) as db:
            saved = db.get(BugReport, res.json()["id"])
            self.assertIsNotNone(saved)
            self.assertFalse(saved.email_sent)


if __name__ == "__main__":
    unittest.main()
