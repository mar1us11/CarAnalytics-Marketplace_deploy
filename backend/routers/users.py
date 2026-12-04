from datetime import datetime, timedelta, timezone
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
import jwt
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import PasswordResetToken, User, UserSession
from schemas import (
    ForgotPasswordRequest,
    MessageResponse,
    PasswordChange,
    ResetPasswordRequest,
    UserCreate,
    UserLogin,
    UserResponse,
    UserUpdate,
)
from security import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    PASSWORD_RESET_EXPIRE_MINUTES,
    create_access_token,
    create_password_reset_token,
    create_refresh_token,
    create_session_family_id,
    decode_access_token_claims,
    get_absolute_session_expiration,
    get_password_reset_expiration,
    get_refresh_token_expiration,
    hash_password,
    hash_password_reset_token,
    hash_refresh_token,
    verify_password,
    verify_password_constant_time,
)
from services.auth_email import build_password_reset_url, email_delivery_configured, send_password_reset_email
from services.rate_limit import auth_rate_limiter, get_client_ip

router = APIRouter(
    prefix="/users",
    tags=["users"],
)

ACCESS_COOKIE_NAME = "access_token"
REFRESH_COOKIE_NAME = "refresh_token"
# The deployed frontend and API use different sites; keep cross-site cookies
# enabled by default while allowing local development to override them.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").strip().lower() == "true"
COOKIE_SAMESITE = os.getenv("COOKIE_SAMESITE", "none").strip().lower()
REFRESH_COOKIE_PATH = os.getenv("REFRESH_COOKIE_PATH", "/").strip() or "/"

MAX_ACTIVE_SESSIONS_PER_USER = int(os.getenv("MAX_ACTIVE_SESSIONS_PER_USER", "10"))
REFRESH_REUSE_GRACE_SECONDS = 10


def _ensure_aware_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    refresh_expires_at: datetime,
    now: datetime,
) -> None:
    refresh_max_age = max(1, int((refresh_expires_at - now).total_seconds()))
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=refresh_max_age,
        path=REFRESH_COOKIE_PATH,
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
    )


def _prune_user_sessions(db: Session, user_id: int, now: datetime) -> None:
    """Remove expired/stale revoked sessions and cap active sessions per user."""
    stale_cutoff = now - timedelta(days=7)
    db.query(UserSession).filter(
        UserSession.user_id == user_id,
        (
            (UserSession.expires_at <= now)
            | ((UserSession.revoked_at.isnot(None)) & (UserSession.revoked_at <= stale_cutoff))
        ),
    ).delete(synchronize_session=False)

    active_sessions = (
        db.query(UserSession)
        .filter(
            UserSession.user_id == user_id,
            UserSession.revoked_at.is_(None),
        )
        .order_by(UserSession.created_at.desc(), UserSession.id.desc())
        .all()
    )
    if len(active_sessions) > MAX_ACTIVE_SESSIONS_PER_USER:
        for old_session in active_sessions[MAX_ACTIVE_SESSIONS_PER_USER:]:
            old_session.revoked_at = now


def _revoke_all_user_sessions(db: Session, user: User, now: datetime) -> None:
    user.token_version = int(user.token_version or 0) + 1
    db.query(UserSession).filter(
        UserSession.user_id == user.id,
        UserSession.revoked_at.is_(None),
    ).update({UserSession.revoked_at: now}, synchronize_session=False)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    user_data: UserCreate,
    request: Request,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    auth_rate_limiter.check(f"register:ip:{client_ip}", limit=10, window_seconds=900)

    normalized_email = user_data.email.strip().lower()
    existing_user = db.query(User).filter(func.lower(User.email) == normalized_email).first()

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    user = User(
        name=user_data.name.strip(),
        email=normalized_email,
        password=hash_password(user_data.password),
        phone=user_data.phone,
        seller_type=user_data.seller_type,
        token_version=0,
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


@router.post("/login")
def login_user(
    user_data: UserLogin,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    normalized_email = user_data.email.strip().lower()
    auth_rate_limiter.check(f"login:ip:{client_ip}", limit=15, window_seconds=900)
    auth_rate_limiter.check(f"login:email:{normalized_email}", limit=10, window_seconds=900)

    user = db.query(User).filter(func.lower(User.email) == normalized_email).first()
    password_ok = verify_password_constant_time(user_data.password, user.password if user else None)

    if not user or not password_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    now = datetime.now(timezone.utc)
    refresh_token = create_refresh_token()
    refresh_token_hash = hash_refresh_token(refresh_token)
    absolute_expires_at = get_absolute_session_expiration(now)
    refresh_expires_at = get_refresh_token_expiration(absolute_expires_at, now)

    session = UserSession(
        user_id=user.id,
        family_id=create_session_family_id(),
        refresh_token_hash=refresh_token_hash,
        expires_at=refresh_expires_at,
        absolute_expires_at=absolute_expires_at,
    )

    db.add(session)
    db.flush()
    _prune_user_sessions(db, user.id, now)
    db.commit()

    access_token = create_access_token(
        user.id,
        token_version=int(user.token_version or 0),
        session_id=session.id,
    )

    _set_auth_cookies(
        response,
        access_token=access_token,
        refresh_token=refresh_token,
        refresh_expires_at=refresh_expires_at,
        now=now,
    )

    return {
        "message": "Login successful",
        "token_type": "cookie",
    }


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
):
    token = request.cookies.get(ACCESS_COOKIE_NAME)

    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    try:
        claims = decode_access_token_claims(token)
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    user = db.query(User).filter(User.id == claims["user_id"]).first()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    if int(user.token_version or 0) != claims["token_version"]:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked",
        )

    session_id = claims.get("session_id")
    if session_id is not None:
        session = db.query(UserSession).filter(
            UserSession.id == session_id,
            UserSession.user_id == user.id,
        ).first()
        now = datetime.now(timezone.utc)
        abs_exp = _ensure_aware_utc(session.absolute_expires_at) if session else None
        idle_exp = _ensure_aware_utc(session.expires_at) if session else None
        if (
            session is None
            or session.revoked_at is not None
            or (idle_exp is not None and idle_exp <= now)
            or (abs_exp is not None and abs_exp <= now)
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been revoked or expired",
            )

    return user


@router.post("/refresh")
def refresh_access_token(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)

    if not refresh_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token missing",
        )

    token_hash = hash_refresh_token(refresh_token)
    session = db.query(UserSession).filter(
        UserSession.refresh_token_hash == token_hash,
    ).first()

    if session is None:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    now = datetime.now(timezone.utc)

    # Reuse detection: if a previously rotated/revoked token is replayed beyond the
    # short multi-tab grace period, revoke the entire token family.
    if session.revoked_at is not None:
        revoked_at = _ensure_aware_utc(session.revoked_at)
        if (
            session.family_id
            and revoked_at is not None
            and (now - revoked_at).total_seconds() > REFRESH_REUSE_GRACE_SECONDS
        ):
            db.query(UserSession).filter(
                UserSession.family_id == session.family_id,
                UserSession.revoked_at.is_(None),
            ).update({UserSession.revoked_at: now}, synchronize_session=False)
            db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token",
        )

    idle_exp = _ensure_aware_utc(session.expires_at)
    abs_exp = _ensure_aware_utc(session.absolute_expires_at) or idle_exp

    if (idle_exp is not None and idle_exp <= now) or (abs_exp is not None and abs_exp <= now):
        session.revoked_at = now
        db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token expired",
        )

    user = db.query(User).filter(User.id == session.user_id).first()

    if user is None:
        _clear_auth_cookies(response)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    session.revoked_at = now
    new_refresh_token = create_refresh_token()
    new_expires_at = get_refresh_token_expiration(abs_exp, now)

    new_session = UserSession(
        user_id=user.id,
        family_id=session.family_id or create_session_family_id(),
        refresh_token_hash=hash_refresh_token(new_refresh_token),
        expires_at=new_expires_at,
        absolute_expires_at=abs_exp,
    )

    db.add(new_session)
    db.flush()
    new_access_token = create_access_token(
        user.id,
        token_version=int(user.token_version or 0),
        session_id=new_session.id,
    )
    db.commit()

    _set_auth_cookies(
        response,
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        refresh_expires_at=new_expires_at,
        now=now,
    )

    return {
        "message": "Session refreshed",
    }


@router.post("/logout")
def logout_user(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    revoked_any = False

    refresh_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if refresh_token:
        token_hash = hash_refresh_token(refresh_token)
        session = db.query(UserSession).filter(
            UserSession.refresh_token_hash == token_hash,
            UserSession.revoked_at.is_(None),
        ).first()
        if session:
            session.revoked_at = now
            revoked_any = True

    if not revoked_any:
        access_token = request.cookies.get(ACCESS_COOKIE_NAME)
        if access_token:
            try:
                claims = decode_access_token_claims(access_token)
                sid = claims.get("session_id")
                if sid is not None:
                    session = db.query(UserSession).filter(
                        UserSession.id == sid,
                        UserSession.user_id == claims["user_id"],
                        UserSession.revoked_at.is_(None),
                    ).first()
                    if session:
                        session.revoked_at = now
                        revoked_any = True
            except (jwt.InvalidTokenError, ValueError, TypeError):
                pass

    if revoked_any:
        db.commit()

    _clear_auth_cookies(response)

    return {
        "message": "Logged out successfully",
    }


@router.post("/logout-all", response_model=MessageResponse)
def logout_all_sessions(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    _revoke_all_user_sessions(db, current_user, now)
    db.commit()
    _clear_auth_cookies(response)
    return {"message": "Logged out of all devices"}


@router.post("/forgot-password", response_model=MessageResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    normalized_email = payload.email.strip().lower()
    auth_rate_limiter.check(f"forgot:ip:{client_ip}", limit=8, window_seconds=900)
    auth_rate_limiter.check(f"forgot:email:{normalized_email}", limit=4, window_seconds=900)

    # Check before looking up the account so unavailable delivery never reveals
    # whether an address is registered or claims a link was sent when it cannot be.
    if not email_delivery_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password reset email is temporarily unavailable. Please try again later.",
        )

    user = db.query(User).filter(func.lower(User.email) == normalized_email).first()
    if user is not None:
        now = datetime.now(timezone.utc)
        # Invalidate any previously issued unused reset links for this user.
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        ).update({PasswordResetToken.used_at: now}, synchronize_session=False)

        raw_token = create_password_reset_token()
        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_password_reset_token(raw_token),
            expires_at=get_password_reset_expiration(now),
        )
        db.add(reset_record)
        db.commit()

        reset_url = build_password_reset_url(raw_token)
        # Complete delivery before responding so request-based Cloud Run CPU
        # allocation cannot suspend the email task after the response.
        send_password_reset_email(
            to_email=user.email,
            user_name=user.name,
            reset_url=reset_url,
            expire_minutes=PASSWORD_RESET_EXPIRE_MINUTES,
        )

    # Uniform response prevents leaking whether an email address is registered.
    return {
        "message": "If an account with that email exists, a password reset link has been sent.",
    }


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    client_ip = get_client_ip(request)
    auth_rate_limiter.check(f"reset:ip:{client_ip}", limit=10, window_seconds=900)

    now = datetime.now(timezone.utc)
    token_hash = hash_password_reset_token(payload.token.strip())
    reset_record = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == token_hash,
        PasswordResetToken.used_at.is_(None),
    ).first()

    expires_at = _ensure_aware_utc(reset_record.expires_at) if reset_record else None
    if reset_record is None or expires_at is None or expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset link is invalid or has expired.",
        )

    user = db.query(User).filter(User.id == reset_record.user_id).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset link is invalid or has expired.",
        )

    user.password = hash_password(payload.new_password)
    reset_record.used_at = now
    # Invalidate any other unused reset tokens and revoke all existing sessions.
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used_at.is_(None),
    ).update({PasswordResetToken.used_at: now}, synchronize_session=False)
    _revoke_all_user_sessions(db, user, now)
    db.commit()

    _clear_auth_cookies(response)
    return {"message": "Password has been reset successfully."}


@router.get("/me", response_model=UserResponse)
def get_current_user_profile(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.put("/me", response_model=UserResponse)
def update_current_user_profile(
    user_data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user_data.email is not None:
        normalized_email = user_data.email.strip().lower()
        existing_user = db.query(User).filter(
            func.lower(User.email) == normalized_email,
            User.id != current_user.id,
        ).first()

        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )

        current_user.email = normalized_email

    if user_data.name is not None:
        current_user.name = user_data.name.strip()

    if user_data.phone is not None:
        current_user.phone = user_data.phone

    if user_data.seller_type is not None:
        current_user.seller_type = user_data.seller_type

    db.commit()
    db.refresh(current_user)

    return current_user


@router.put("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_current_user_password(
    password_data: PasswordChange,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    auth_rate_limiter.check(f"pwchange:user:{current_user.id}", limit=8, window_seconds=900)

    if not verify_password(password_data.current_password, current_user.password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    current_user.password = hash_password(password_data.new_password)
    now = datetime.now(timezone.utc)
    _revoke_all_user_sessions(db, current_user, now)
    db.commit()

    _clear_auth_cookies(response)
    return None
