"""Bearer token authentication with SHA-256 token hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ALLOWED_DIETS, User

bearer_scheme = HTTPBearer(auto_error=False)


def generate_token() -> str:
    """Generate a cryptographically strong opaque Bearer token."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest of a raw Bearer token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_isolated_user(
    db: Session,
    *,
    diet: str,
    allergens: list[str] | None = None,
    city: str,
    budget: int | None = None,
) -> tuple[User, str]:
    """Create a fresh isolated User row and return (user, raw_token)."""
    normalized_diet = diet.strip().lower()
    if normalized_diet not in ALLOWED_DIETS:
        raise ValueError(
            f"Unsupported diet '{diet}'. Allowed: {', '.join(ALLOWED_DIETS)}"
        )

    normalized_allergens = sorted(
        {a.strip().lower() for a in (allergens or []) if a and a.strip()}
    )
    if budget is not None and budget < 0:
        raise ValueError("budget must be a non-negative integer or null")

    raw_token = generate_token()
    token_digest = hash_token(raw_token)
    user = User(
        id=f"u_{uuid.uuid4().hex[:16]}",
        diet=normalized_diet,
        allergens=normalized_allergens,
        city=city.strip(),
        budget=budget,
        token_hash=token_digest,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, raw_token


def get_user_by_token(db: Session, raw_token: str) -> User | None:
    """Resolve a User from a raw Bearer token via SHA-256 hash lookup."""
    if not raw_token or not raw_token.strip():
        return None
    digest = hash_token(raw_token.strip())
    user = db.scalar(select(User).where(User.token_hash == digest))
    if user is None:
        return None
    if not hmac.compare_digest(user.token_hash, digest):
        return None
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency enforcing valid Bearer token authentication."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = get_user_by_token(db, credentials.credentials)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def serialize_user(user: User) -> dict:
    """Return public user profile without token_hash."""
    return {
        "user_id": user.id,
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "city": user.city,
        "budget": user.budget,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }
