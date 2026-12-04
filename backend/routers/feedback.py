import logging
import os
from pathlib import Path
from typing import Optional

from dotenv import dotenv_values
import jwt
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from database import get_db
from feedback_schemas import (
    BugReportCreate,
    BugReportResponse,
    ReviewCreate,
    ReviewResponse,
)
from models import BugReport, Review, User
from routers.users import ACCESS_COOKIE_NAME
from security import decode_access_token_claims
from services.feedback_email import send_bug_report_email


router = APIRouter(prefix="/feedback", tags=["feedback"])
logger = logging.getLogger(__name__)


def get_optional_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> Optional[User]:
    token = request.cookies.get(ACCESS_COOKIE_NAME)
    if not token:
        return None
    try:
        claims = decode_access_token_claims(token)
    except (jwt.InvalidTokenError, ValueError, TypeError):
        return None
    user = db.query(User).filter(User.id == claims["user_id"]).first()
    if user is None or int(user.token_version or 0) != claims["token_version"]:
        return None
    return user


def _deliver_bug_report_email(
    *,
    bind,
    report_id: int,
    bug_type: str,
    description: str,
    reporter_email: str | None,
    page_url: str | None,
    reporter_name: str | None,
) -> None:
    try:
        sent = send_bug_report_email(
            report_id=report_id,
            bug_type=bug_type,
            description=description,
            reporter_email=reporter_email,
            page_url=page_url,
            reporter_name=reporter_name,
        )
        if sent and bind is not None:
            with Session(bind=bind) as bg_db:
                row = bg_db.get(BugReport, report_id)
                if row is not None:
                    row.email_sent = True
                    bg_db.commit()
    except Exception:
        logger.exception("Unexpected error during bug report #%s delivery.", report_id)


@router.get("/reviews", response_model=list[ReviewResponse])
def list_reviews(db: Session = Depends(get_db)):
    return (
        db.query(Review)
        .order_by(Review.created_at.desc(), Review.id.desc())
        .limit(50)
        .all()
    )


@router.post("/reviews", response_model=ReviewResponse, status_code=status.HTTP_201_CREATED)
def create_review(
    payload: ReviewCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    resolved_author = current_user.name if current_user and current_user.name else payload.author_name
    review = Review(
        user_id=current_user.id if current_user else None,
        author_name=resolved_author,
        rating=payload.rating,
        feedback=payload.feedback,
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def _get_env_or_dotenv(key: str) -> str:
    if key in os.environ:
        return os.environ[key].strip()
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if env_file.exists():
        return str(dotenv_values(env_file).get(key) or "").strip()
    return ""


@router.post("/bugs", response_model=BugReportResponse, status_code=status.HTTP_201_CREATED)
def create_bug_report(
    payload: BugReportCreate,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    report = BugReport(
        user_id=current_user.id if current_user else None,
        bug_type=payload.type,
        description=payload.description,
        reporter_email=payload.email or (current_user.email if current_user else None),
        page_url=payload.page_url,
        email_sent=False,
    )
    db.add(report)
    db.commit()
    db.refresh(report)

    web3forms_key = _get_env_or_dotenv("WEB3FORMS_ACCESS_KEY") or None
    brevo_key = _get_env_or_dotenv("BREVO_API_KEY")
    smtp_host = _get_env_or_dotenv("SMTP_HOST")

    if brevo_key or smtp_host:
        # Cloud Run may suspend CPU after the response. Finish provider delivery
        # while this request is still active; the report is already persisted.
        _deliver_bug_report_email(
            bind=db.get_bind(),
            report_id=report.id,
            bug_type=report.bug_type,
            description=report.description,
            reporter_email=report.reporter_email,
            page_url=report.page_url,
            reporter_name=current_user.name if current_user else None,
        )

    return BugReportResponse(
        id=report.id,
        status="received",
        created_at=report.created_at,
        web3forms_key=None if (brevo_key or smtp_host) else web3forms_key,
    )
