from email.message import EmailMessage
import logging
import os
from pathlib import Path
import smtplib

from dotenv import dotenv_values
import httpx


logger = logging.getLogger(__name__)

DEFAULT_BUG_REPORT_EMAIL = "faceauto.team@outlook.com"
WEB3FORMS_API_URL = "https://api.web3forms.com/submit"
BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"


def _get_setting(key: str, default: str = "") -> str:
    if key in os.environ:
        return os.environ[key].strip()
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if env_file.exists():
        val = dotenv_values(env_file).get(key)
        if val is not None:
            return str(val).strip()
    return default


def _send_via_brevo(
    *,
    api_key: str,
    sender_email: str,
    target_email: str,
    report_id: int,
    bug_type: str,
    description: str,
    reporter_email: str | None = None,
    page_url: str | None = None,
    reporter_name: str | None = None,
) -> bool:
    text_body = "\n".join(
        [
            f"Report ID: #{report_id}",
            f"Category: {bug_type}",
            f"Reporter: {reporter_name or 'Guest'}",
            f"Reporter Email: {reporter_email or 'Not provided'}",
            f"Page URL: {page_url or 'Not provided'}",
            "",
            "Description:",
            description,
        ]
    )
    payload = {
        "sender": {"name": "FaceAuto Bug Reporter", "email": sender_email},
        "to": [{"email": target_email}],
        "subject": f"[FaceAuto Bug Report #{report_id}] {bug_type}",
        "textContent": text_body,
    }
    if reporter_email:
        payload["replyTo"] = {"email": reporter_email}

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
            return True
        logger.error(
            "Brevo rejected bug report #%s (status=%s, body=%r).",
            report_id,
            response.status_code,
            response.text[:300],
        )
        return False
    except Exception:
        logger.exception("Failed to send bug report #%s via Brevo.", report_id)
        return False


def _send_via_web3forms(
    *,
    access_key: str,
    report_id: int,
    bug_type: str,
    description: str,
    reporter_email: str | None = None,
    page_url: str | None = None,
    reporter_name: str | None = None,
) -> bool:
    payload = {
        "access_key": access_key,
        "subject": f"[FaceAuto Bug Report #{report_id}] {bug_type}",
        "from_name": "FaceAuto Bug Reporter",
        "report_id": f"#{report_id}",
        "category": bug_type,
        "reporter": reporter_name or "Guest",
        "page_url": page_url or "Not provided",
        "message": "\n".join(
            [
                f"Report ID: #{report_id}",
                f"Category: {bug_type}",
                f"Reporter: {reporter_name or 'Guest'}",
                f"Reporter Email: {reporter_email or 'Not provided'}",
                f"Page URL: {page_url or 'Not provided'}",
                "",
                "Description:",
                description,
            ]
        ),
    }
    if reporter_email:
        payload["replyto"] = reporter_email

    try:
        response = httpx.post(
            WEB3FORMS_API_URL,
            json=payload,
            headers={"Accept": "application/json"},
            timeout=10.0,
        )
        data = response.json() if response.content else {}
        if response.status_code == 200 and data.get("success") is True:
            return True
        logger.error(
            "Web3Forms rejected bug report #%s (status=%s, message=%r).",
            report_id,
            response.status_code,
            data.get("message"),
        )
        return False
    except Exception:
        logger.exception("Failed to send bug report #%s via Web3Forms.", report_id)
        return False


def send_bug_report_email(
    *,
    report_id: int,
    bug_type: str,
    description: str,
    reporter_email: str | None = None,
    page_url: str | None = None,
    reporter_name: str | None = None,
) -> bool:
    """Send a bug report email via Brevo HTTP API (preferred) or SMTP fallback.

    Returns True when sent successfully and False when neither provider is
    configured or delivery fails (errors are logged server-side and never raised).
    """
    target_email = _get_setting("BUG_REPORT_EMAIL") or DEFAULT_BUG_REPORT_EMAIL

    brevo_key = _get_setting("BREVO_API_KEY")
    if brevo_key:
        sender_email = _get_setting("BREVO_SENDER_EMAIL") or target_email
        if _send_via_brevo(
            api_key=brevo_key,
            sender_email=sender_email,
            target_email=target_email,
            report_id=report_id,
            bug_type=bug_type,
            description=description,
            reporter_email=reporter_email,
            page_url=page_url,
            reporter_name=reporter_name,
        ):
            return True

    smtp_host = _get_setting("SMTP_HOST")
    if not smtp_host:
        if not brevo_key:
            logger.warning(
                "Bug report #%s saved to DB; neither BREVO_API_KEY nor SMTP_HOST is configured.",
                report_id,
            )
        return False

    raw_port = _get_setting("SMTP_PORT", "587") or "587"
    try:
        smtp_port = int(raw_port)
    except ValueError:
        logger.error("Invalid SMTP_PORT=%r; skipping email delivery for bug report #%s.", raw_port, report_id)
        return False

    smtp_user = _get_setting("SMTP_USER")
    smtp_password = _get_setting("SMTP_PASSWORD")
    smtp_from = _get_setting("SMTP_FROM") or smtp_user or DEFAULT_BUG_REPORT_EMAIL

    msg = EmailMessage()
    msg["Subject"] = f"[FaceAuto Bug Report #{report_id}] {bug_type}"
    msg["From"] = smtp_from
    msg["To"] = target_email
    if reporter_email:
        msg["Reply-To"] = reporter_email

    body_lines = [
        f"Report ID: #{report_id}",
        f"Category: {bug_type}",
        f"Reporter: {reporter_name or 'Guest'}",
        f"Reporter Email: {reporter_email or 'Not provided'}",
        f"Page URL: {page_url or 'Not provided'}",
        "",
        "Description:",
        description,
    ]
    msg.set_content("\n".join(body_lines))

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
        return True
    except Exception:
        logger.exception("Failed to send bug report #%s email via SMTP.", report_id)
        return False
