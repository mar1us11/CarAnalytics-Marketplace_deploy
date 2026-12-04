import hashlib
import logging
import os
from pathlib import Path
import secrets
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
import jwt
from pwdlib import PasswordHash

logger = logging.getLogger(__name__)

env_path = Path(__file__).resolve().parent / ".env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)
else:
    load_dotenv()

_INSECURE_DEFAULT_KEYS = {
    "",
    "default_secret_key_change_in_production",
    "changeme",
    "secret",
}

ENVIRONMENT = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "development").strip().lower()
_raw_secret = os.getenv("SECRET_KEY", "").strip()

if _raw_secret in _INSECURE_DEFAULT_KEYS or len(_raw_secret) < 32:
    if ENVIRONMENT in {"production", "prod"}:
        raise RuntimeError(
            "SECRET_KEY must be set to a strong random value (at least 32 characters) in production."
        )
    if _raw_secret in _INSECURE_DEFAULT_KEYS:
        logger.warning(
            "SECRET_KEY is unset or insecure; generating an ephemeral development key. "
            "Set a strong SECRET_KEY in backend/.env for persistent sessions."
        )
        SECRET_KEY = secrets.token_urlsafe(48)
    else:
        logger.warning("SECRET_KEY is shorter than 32 characters; use a stronger key in production.")
        SECRET_KEY = _raw_secret
else:
    SECRET_KEY = _raw_secret

ALGORITHM = os.getenv("ALGORITHM", "HS256")
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15"))
REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "7"))
SESSION_ABSOLUTE_EXPIRE_DAYS = int(os.getenv("SESSION_ABSOLUTE_EXPIRE_DAYS", "14"))
PASSWORD_RESET_EXPIRE_MINUTES = int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES", "30"))

password_hash = PasswordHash.recommended()
_DUMMY_PASSWORD_HASH = password_hash.hash("faceauto-constant-time-dummy-password-!9xQ")


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


def verify_password_constant_time(password: str, hashed_password: str | None) -> bool:
    """Verify password while mitigating user-existence timing side-channels."""
    if not hashed_password:
        try:
            password_hash.verify(password, _DUMMY_PASSWORD_HASH)
        except Exception:
            pass
        return False
    try:
        return password_hash.verify(password, hashed_password)
    except Exception:
        return False


def create_access_token(
    user_id: int,
    *,
    token_version: int = 0,
    session_id: int | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "type": "access",
        "ver": int(token_version),
        "iat": now,
        "exp": expire,
    }
    if session_id is not None:
        payload["sid"] = int(session_id)
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token_claims(token: str) -> dict:
    payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])

    if payload.get("type") != "access":
        raise ValueError("Invalid access token")

    user_id = payload.get("sub")
    if user_id is None:
        raise ValueError("Invalid token")

    raw_sid = payload.get("sid")
    raw_ver = payload.get("ver", 0)
    return {
        "user_id": int(user_id),
        "token_version": int(raw_ver),
        "session_id": int(raw_sid) if raw_sid is not None else None,
    }


def decode_access_token(token: str) -> int:
    return decode_access_token_claims(token)["user_id"]


def create_refresh_token() -> str:
    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session_family_id() -> str:
    return secrets.token_urlsafe(24)


def create_password_reset_token() -> str:
    return secrets.token_urlsafe(48)


def hash_password_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def get_absolute_session_expiration(now: datetime | None = None) -> datetime:
    base = now or datetime.now(timezone.utc)
    return base + timedelta(days=SESSION_ABSOLUTE_EXPIRE_DAYS)


def get_refresh_token_expiration(
    absolute_expires_at: datetime | None = None,
    now: datetime | None = None,
) -> datetime:
    base = now or datetime.now(timezone.utc)
    sliding_exp = base + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    if absolute_expires_at is not None:
        abs_exp = (
            absolute_expires_at.replace(tzinfo=timezone.utc)
            if absolute_expires_at.tzinfo is None
            else absolute_expires_at
        )
        return min(sliding_exp, abs_exp)
    return sliding_exp


def get_password_reset_expiration(now: datetime | None = None) -> datetime:
    base = now or datetime.now(timezone.utc)
    return base + timedelta(minutes=PASSWORD_RESET_EXPIRE_MINUTES)
