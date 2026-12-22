"""Seed script to create the initial admin user from environment variables.

Usage (from /backend):
    python -m app.seed_admin
"""

import os
import sys
from sqlalchemy.orm import Session

from app.config import settings
from app.database import Base, SessionLocal, engine
import app.models  # noqa: F401
from app.models.user import User, UserRole
from app.auth.security import hash_password


def seed_admin_user(
    db: Session,
    email: str | None = None,
    password: str | None = None,
    full_name: str | None = None,
) -> User:
    """Create or ensure a verified admin user using environment credentials."""
    admin_email = (email or os.environ.get("ADMIN_EMAIL") or settings.ADMIN_EMAIL or "").strip()
    admin_password = password or os.environ.get("ADMIN_PASSWORD") or settings.ADMIN_PASSWORD or ""
    admin_name = (
        full_name
        or os.environ.get("ADMIN_FULL_NAME")
        or settings.ADMIN_FULL_NAME
        or "MedRoute Admin"
    ).strip()

    if not admin_email or not admin_password:
        raise ValueError(
            "ADMIN_EMAIL and ADMIN_PASSWORD environment variables must be set to seed an admin."
        )

    existing = db.query(User).filter(User.email == admin_email).first()
    if existing:
        if existing.role != UserRole.ADMIN.value:
            raise ValueError(f"User {admin_email} already exists with non-admin role '{existing.role}'.")
        existing.is_verified = True
        db.commit()
        db.refresh(existing)
        return existing

    admin_user = User(
        email=admin_email,
        hashed_password=hash_password(admin_password),
        role=UserRole.ADMIN.value,
        is_verified=True,
        full_name=admin_name,
    )
    db.add(admin_user)
    db.commit()
    db.refresh(admin_user)
    return admin_user


def main() -> int:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin = seed_admin_user(db)
        print(f"Admin account ready: {admin.email} (id={admin.id})")
        return 0
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
