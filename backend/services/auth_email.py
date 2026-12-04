"""Transactional email delivery for authentication flows (password reset)."""
from email.message import EmailMessage
import html
import logging
import os
from pathlib import Path
import smtplib
from urllib.parse import urlencode

from dotenv import dotenv_values
import httpx

logger = logging.getLogger(__name__)

BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
DEFAULT_SENDER_EMAIL = "faceauto.team@outlook.com"
DEFAULT_FRONTEND_ORIGIN = "http://localhost:5173"


def _get_setting(key: str, default: str = "") -> str:
    if key in os.environ:
        return os.environ[key].strip()
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if env_file.exists():
        val = dotenv_values(env_file).get(key)
        if val is not None:
            return str(val).strip()
    return default


def build_password_reset_url(raw_token: str) -> str:
    origin = (_get_setting("FRONTEND_ORIGIN") or DEFAULT_FRONTEND_ORIGIN).rstrip("/")
    query = urlencode({"token": raw_token})
    return f"{origin}/reset-password?{query}"


def _build_reset_email_bodies(
    *,
    user_name: str | None,
    reset_url: str,
    expire_minutes: int,
) -> tuple[str, str]:
    greeting_name = (user_name or "").strip() or "there"
    safe_name = html.escape(greeting_name)
    safe_url = html.escape(reset_url, quote=True)

    text_body = "\n".join(
        [
            f"Hi {greeting_name},",
            "",
            "We received a request to reset your FaceAuto account password.",
            "Click the link below to set a new password:",
            "",
            reset_url,
            "",
            f"This link is valid for {expire_minutes} minutes and can only be used once.",
            "If you did not request a password reset, you can safely ignore this email.",
            "",
            "— The FaceAuto Team",
        ]
    )

    html_body = f"""<!doctype html>
<html>
  <body style="margin:0;padding:24px;background:#f4f7f9;font-family:Inter,Arial,sans-serif;color:#17202A;">
    <div style="max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:16px;padding:32px;">
      <h2 style="margin:0 0 12px;color:#17202A;font-size:22px;">Reset your FaceAuto password</h2>
      <p style="margin:0 0 16px;color:#475569;font-size:15px;line-height:1.6;">
        Hi {safe_name},
      </p>
      <p style="margin:0 0 24px;color:#475569;font-size:15px;line-height:1.6;">
        We received a request to reset your password. Click the button below to choose a new one:
      </p>
      <p style="margin:0 0 24px;">
        <a href="{safe_url}" style="display:inline-block;padding:12px 22px;background:#14b8a6;color:#ffffff;text-decoration:none;border-radius:10px;font-weight:700;font-size:14px;">
          Reset Password
        </a>
      </p>
      <p style="margin:0 0 12px;color:#64748b;font-size:13px;line-height:1.5;">
        This link expires in <strong>{expire_minutes} minutes</strong> and can only be used once.
        If the button does not work, copy and paste this link into your browser:
      </p>
      <p style="margin:0 0 20px;word-break:break-all;font-size:12px;color:#0d9488;">
        {safe_url}
      </p>
      <hr style="border:none;border-top:1px solid #e2e8f0;margin:20px 0;" />
      <p style="margin:0;color:#94a3b8;font-size:12px;line-height:1.5;">
        If you did not request a password reset, no action is needed — your current password remains unchanged.
      </p>
    </div>
  </body>
</html>"""

    return text_body, html_body


def _send_via_brevo(
    *,
    api_key: str,
    sender_email: str,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str,
) -> bool:
    payload = {
        "sender": {"name": "FaceAuto Security", "email": sender_email},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": text_body,
        "htmlContent": html_body,
    }
    try:
        response = httpx.post(
            BREVO_API_URL,
            json=payload,
            headers={
                "api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=10.0,
        )
        if 200 <= response.status_code < 300:
            print(f"[AUTH EMAIL] Password reset email sent to {to_email} via Brevo.", flush=True)
            return True
        logger.error(
            "Brevo rejected password reset email (status=%s, body=%r).",
            response.status_code,
            response.text[:300],
        )
        print(
            f"[AUTH EMAIL] Brevo rejected password reset email (status={response.status_code}): {response.text[:300]}",
            flush=True,
        )
        return False
    except Exception as exc:
        logger.exception("Failed to send password reset email via Brevo.")
        print(f"[AUTH EMAIL] Failed to send via Brevo: {exc}", flush=True)
        return False


def send_password_reset_email(
    *,
    to_email: str,
    user_name: str | None,
    reset_url: str,
    expire_minutes: int = 30,
) -> bool:
    """Send password reset email via Brevo HTTP API (preferred) or SMTP fallback.

    Returns True when sent successfully, False if no provider is configured or
    delivery fails. Never raises.
    """
    subject = "Reset your FaceAuto password"
    text_body, html_body = _build_reset_email_bodies(
        user_name=user_name,
        reset_url=reset_url,
        expire_minutes=expire_minutes,
    )

    brevo_key = _get_setting("BREVO_API_KEY")
    if brevo_key:
        sender_email = (
            _get_setting("BREVO_SENDER_EMAIL")
            or _get_setting("SMTP_FROM")
            or DEFAULT_SENDER_EMAIL
        )
        if _send_via_brevo(
            api_key=brevo_key,
            sender_email=sender_email,
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        ):
            return True

    smtp_host = _get_setting("SMTP_HOST")
    if not smtp_host:
        if not brevo_key:
            logger.warning(
                "Password reset requested for %s, but neither BREVO_API_KEY nor SMTP_HOST is configured.",
                to_email,
            )
            print(
                f"[AUTH EMAIL] Cannot email {to_email}: neither BREVO_API_KEY nor SMTP_HOST is set in backend/.env.",
                flush=True,
            )
            env_name = (_get_setting("ENVIRONMENT") or _get_setting("APP_ENV") or "development").lower()
            if env_name not in {"production", "prod"}:
                print(
                    f"[AUTH EMAIL][DEV ONLY] Password reset link for {to_email}: {reset_url}",
                    flush=True,
                )
        return False

    raw_port = _get_setting("SMTP_PORT", "587") or "587"
    try:
        smtp_port = int(raw_port)
    except ValueError:
        logger.error("Invalid SMTP_PORT=%r; skipping password reset email.", raw_port)
        return False

    smtp_user = _get_setting("SMTP_USER")
    smtp_password = _get_setting("SMTP_PASSWORD")
    smtp_from = _get_setting("SMTP_FROM") or smtp_user or DEFAULT_SENDER_EMAIL

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as server:
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                server.ehlo()
                try:
                    server.starttls()
                    server.ehlo()
                except smtplib.SMTPException:
                    pass
                if smtp_user and smtp_password:
                    server.login(smtp_user, smtp_password)
                server.send_message(msg)
        print(f"[AUTH EMAIL] Password reset email sent to {to_email} via SMTP ({smtp_host}).", flush=True)
        return True
    except Exception as exc:
        logger.exception("Failed to send password reset email via SMTP.")
        print(f"[AUTH EMAIL] Failed to send via SMTP ({smtp_host}): {exc}", flush=True)
        return False
