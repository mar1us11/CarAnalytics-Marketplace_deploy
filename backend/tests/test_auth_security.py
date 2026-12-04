"""Unit tests for hardened auth sessions, revocation, rate limiting, and email password reset."""
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi import BackgroundTasks, HTTPException, Response
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from database import Base, ensure_auth_schema
from models import PasswordResetToken, User, UserSession
from routers.users import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    change_current_user_password,
    forgot_password,
    get_current_user,
    login_user,
    logout_all_sessions,
    logout_user,
    refresh_access_token,
    register_user,
    reset_password,
)
from schemas import (
    ForgotPasswordRequest,
    PasswordChange,
    ResetPasswordRequest,
    UserCreate,
    UserLogin,
)
from security import ACCESS_TOKEN_EXPIRE_MINUTES
from services.rate_limit import auth_rate_limiter


def _make_request(cookies: dict[str, str] | None = None, client_ip: str = "127.0.0.1") -> Request:
    headers = []
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers.append((b"cookie", cookie_str.encode("utf-8")))
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/users/test",
        "headers": headers,
        "client": (client_ip, 12345),
    }
    return Request(scope)


def _extract_cookies(response: Response) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for header_name, header_val in response.raw_headers:
        if header_name.lower() == b"set-cookie":
            c = SimpleCookie()
            c.load(header_val.decode("utf-8"))
            for name, morsel in c.items():
                parsed[name] = morsel.value
    return parsed


class AuthSecurityAndResetTests(unittest.TestCase):
    def setUp(self):
        auth_rate_limiter.reset()
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(
            self.engine,
            tables=[User.__table__, UserSession.__table__, PasswordResetToken.__table__],
        )
        ensure_auth_schema(self.engine)
        self.Session = sessionmaker(bind=self.engine)
        self.db = self.Session()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()
        auth_rate_limiter.reset()

    def _register_and_login(self, email="Alice@Example.com", password="Password123!"):
        req = _make_request()
        user = register_user(
            UserCreate(name="Alice", email=email, password=password),
            req,
            self.db,
        )
        resp = Response()
        login_user(
            UserLogin(email=email.upper(), password=password),
            _make_request(),
            resp,
            self.db,
        )
        return user, _extract_cookies(resp)

    def test_short_access_token_lifetime_default(self):
        self.assertLessEqual(ACCESS_TOKEN_EXPIRE_MINUTES, 30)

    def test_case_insensitive_email_registration_and_login(self):
        user, cookies = self._register_and_login("  MixedCase@Example.COM  ", "SecurePass1!")
        self.assertEqual(user.email, "mixedcase@example.com")
        self.assertIn(ACCESS_COOKIE_NAME, cookies)
        self.assertIn(REFRESH_COOKIE_NAME, cookies)

        # Duplicate with different casing must fail with 409
        with self.assertRaises(HTTPException) as ctx:
            register_user(
                UserCreate(name="Other", email="mixedcase@EXAMPLE.com", password="SecurePass1!"),
                _make_request(),
                self.db,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_logout_immediately_invalidates_access_token(self):
        _, cookies = self._register_and_login()

        # Before logout: access cookie works
        me = get_current_user(_make_request(cookies), self.db)
        self.assertEqual(me.email, "alice@example.com")

        # Logout revokes the backing session
        logout_resp = Response()
        logout_user(_make_request(cookies), logout_resp, self.db)

        # Replaying the old (still-unexpired!) access token must now fail with 401
        with self.assertRaises(HTTPException) as ctx:
            get_current_user(_make_request({ACCESS_COOKIE_NAME: cookies[ACCESS_COOKIE_NAME]}), self.db)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_password_change_and_logout_all_invalidate_other_devices(self):
        user, cookies_dev1 = self._register_and_login()

        resp2 = Response()
        login_user(
            UserLogin(email="alice@example.com", password="Password123!"),
            _make_request(client_ip="10.0.0.2"),
            resp2,
            self.db,
        )
        cookies_dev2 = _extract_cookies(resp2)

        # Change password from device 1
        pw_resp = Response()
        change_current_user_password(
            PasswordChange(current_password="Password123!", new_password="NewPassword456!"),
            pw_resp,
            user,
            self.db,
        )

        # Device 2's still-unexpired access token AND refresh token must both be rejected immediately
        with self.assertRaises(HTTPException) as ctx_acc:
            get_current_user(_make_request(cookies_dev2), self.db)
        self.assertEqual(ctx_acc.exception.status_code, 401)

        with self.assertRaises(HTTPException) as ctx_ref:
            refresh_access_token(_make_request(cookies_dev2), Response(), self.db)
        self.assertEqual(ctx_ref.exception.status_code, 401)

        # Login again on two devices and test /logout-all
        resp3 = Response()
        login_user(UserLogin(email="alice@example.com", password="NewPassword456!"), _make_request(), resp3, self.db)
        c3 = _extract_cookies(resp3)
        resp4 = Response()
        login_user(UserLogin(email="alice@example.com", password="NewPassword456!"), _make_request(), resp4, self.db)
        c4 = _extract_cookies(resp4)

        me = get_current_user(_make_request(c3), self.db)
        logout_all_sessions(Response(), me, self.db)

        with self.assertRaises(HTTPException) as ctx_all:
            get_current_user(_make_request(c4), self.db)
        self.assertEqual(ctx_all.exception.status_code, 401)

    def test_refresh_respects_absolute_session_cap_and_detects_token_reuse(self):
        _, cookies1 = self._register_and_login()

        # Move absolute_expires_at to 1 hour from now and rotate -> new expires_at must be capped
        sess = self.db.query(UserSession).first()
        cap = datetime.now(timezone.utc) + timedelta(hours=1)
        sess.absolute_expires_at = cap
        self.db.commit()

        ref_resp = Response()
        refresh_access_token(_make_request(cookies1), ref_resp, self.db)
        cookies2 = _extract_cookies(ref_resp)

        rotated = (
            self.db.query(UserSession)
            .filter(UserSession.revoked_at.is_(None))
            .first()
        )
        self.assertIsNotNone(rotated)
        rot_exp = rotated.expires_at.replace(tzinfo=timezone.utc) if rotated.expires_at.tzinfo is None else rotated.expires_at
        self.assertLessEqual(rot_exp, cap + timedelta(seconds=2))

        # Simulate token theft: replay old cookies1 after the 10-second multi-tab grace window
        sess.revoked_at = datetime.now(timezone.utc) - timedelta(seconds=30)
        self.db.commit()

        with self.assertRaises(HTTPException) as ctx_reuse:
            refresh_access_token(_make_request(cookies1), Response(), self.db)
        self.assertEqual(ctx_reuse.exception.status_code, 401)

        # Entire family (including cookies2!) must now be revoked
        with self.assertRaises(HTTPException) as ctx_family:
            refresh_access_token(_make_request(cookies2), Response(), self.db)
        self.assertEqual(ctx_family.exception.status_code, 401)

    def test_login_rate_limiting_returns_429(self):
        self._register_and_login("bob@example.com", "Password123!")
        hit_429 = False
        for _ in range(15):
            try:
                login_user(
                    UserLogin(email="bob@example.com", password="wrong"),
                    _make_request(client_ip="192.0.2.55"),
                    Response(),
                    self.db,
                )
            except HTTPException as exc:
                if exc.status_code == 429:
                    hit_429 = True
                    self.assertIn("Retry-After", exc.headers)
                    break
        self.assertTrue(hit_429, "Expected 429 Too Many Requests after repeated failed logins")

    @patch("routers.users.email_delivery_configured", return_value=True)
    def test_forgot_and_reset_password_end_to_end(self, _configured):
        user, old_cookies = self._register_and_login("carol@example.com", "OldPassword1!")

        # 1. Unknown email gets identical 200 OK without scheduling an email
        bg_unknown = BackgroundTasks()
        res_unknown = forgot_password(
            ForgotPasswordRequest(email="nobody@example.com"),
            _make_request(client_ip="198.51.100.1"),
            bg_unknown,
            self.db,
        )
        self.assertEqual(len(bg_unknown.tasks), 0)

        # 2. Known email gets identical 200 OK, stores hashed token, and queues email task
        captured_urls = []
        bg_known = BackgroundTasks()
        with patch("routers.users.send_password_reset_email") as mock_send:
            res_known = forgot_password(
                ForgotPasswordRequest(email="CAROL@example.com"),
                _make_request(client_ip="198.51.100.2"),
                bg_known,
                self.db,
            )
            self.assertEqual(res_known["message"], res_unknown["message"])
            self.assertEqual(len(bg_known.tasks), 1)
            task = bg_known.tasks[0]
            captured_urls.append(task.kwargs["reset_url"])
            task.func(*task.args, **task.kwargs)
            mock_send.assert_called_once()

        reset_url = captured_urls[0]
        raw_token = reset_url.split("token=", 1)[1]

        # DB must NOT store plaintext token
        token_row = self.db.query(PasswordResetToken).filter(PasswordResetToken.user_id == user.id).first()
        self.assertIsNotNone(token_row)
        self.assertNotEqual(token_row.token_hash, raw_token)

        # 3. Reset password with valid token succeeds & revokes old sessions
        reset_resp = Response()
        res_reset = reset_password(
            ResetPasswordRequest(token=raw_token, new_password="BrandNewPassword9!"),
            _make_request(client_ip="198.51.100.3"),
            reset_resp,
            self.db,
        )
        self.assertIn("reset", res_reset["message"].lower())

        # Old access cookie is immediately invalid
        with self.assertRaises(HTTPException) as ctx_old:
            get_current_user(_make_request(old_cookies), self.db)
        self.assertEqual(ctx_old.exception.status_code, 401)

        # Reusing the same reset token must fail with 400
        with self.assertRaises(HTTPException) as ctx_replay:
            reset_password(
                ResetPasswordRequest(token=raw_token, new_password="AnotherPassword9!"),
                _make_request(client_ip="198.51.100.3"),
                Response(),
                self.db,
            )
        self.assertEqual(ctx_replay.exception.status_code, 400)

        # Old password fails, new password succeeds
        with self.assertRaises(HTTPException) as ctx_old_pw:
            login_user(
                UserLogin(email="carol@example.com", password="OldPassword1!"),
                _make_request(client_ip="198.51.100.4"),
                Response(),
                self.db,
            )
        self.assertEqual(ctx_old_pw.exception.status_code, 401)

        new_login_resp = Response()
        login_res = login_user(
            UserLogin(email="carol@example.com", password="BrandNewPassword9!"),
            _make_request(client_ip="198.51.100.4"),
            new_login_resp,
            self.db,
        )
        self.assertEqual(login_res["message"], "Login successful")


if __name__ == "__main__":
    unittest.main()
