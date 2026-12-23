import hashlib
import hmac
import secrets
from datetime import timedelta, timezone, datetime
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session
from app.config import settings
from app.db import get_db
from app.models import Session as UserSession, User, now

_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
SESSION_SECONDS = 60 * 60 * 12


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError):
        return False


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def fernet() -> Fernet:
    if not settings.encryption_key:
        raise RuntimeError("ENCRYPTION_KEY no está configurada")
    return Fernet(settings.encryption_key.encode())


def encrypt(value: str) -> str:
    return fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return fernet().decrypt(value.encode()).decode()


def set_session(response: Response, db: Session, user: User) -> None:
    token, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    record = UserSession(owner_id=user.id, token_hash=digest(token), csrf_hash=digest(csrf),
                         expires_at=now() + timedelta(seconds=SESSION_SECONDS))
    db.add(record)
    db.commit()
    shared = dict(secure=settings.session_cookie_secure, samesite="strict", max_age=SESSION_SECONDS,
                  path="/", domain=settings.cookie_domain)
    response.set_cookie("control_session", token, httponly=True, **shared)
    response.set_cookie("control_csrf", csrf, httponly=False, **shared)


def clear_session(response: Response) -> None:
    response.delete_cookie("control_session", path="/", domain=settings.cookie_domain)
    response.delete_cookie("control_csrf", path="/", domain=settings.cookie_domain)


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get("control_session")
    if not token:
        raise HTTPException(401, "Inicia sesión")
    session = db.query(UserSession).filter_by(token_hash=digest(token)).first()
    if not session or session.expires_at.replace(tzinfo=timezone.utc) <= now():
        raise HTTPException(401, "Sesión caducada")
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        csrf = request.headers.get("x-csrf-token", "")
        if not csrf or not hmac.compare_digest(digest(csrf), session.csrf_hash):
            raise HTTPException(403, "Token CSRF inválido")
    user = db.get(User, session.owner_id)
    if not user:
        raise HTTPException(401, "Sesión inválida")
    return user
