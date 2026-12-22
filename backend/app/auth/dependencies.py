from typing import Sequence, Union
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User, UserRole
from app.auth.security import decode_access_token

security_scheme = HTTPBearer(auto_error=True)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    db: Session = Depends(get_db)
) -> User:
    """Validate JWT token from Authorization header and return current User."""
    token = credentials.credentials
    payload = decode_access_token(token)
    email: str = payload.get("sub")
    if email is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token payload missing subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.email == email).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


class RoleChecker:
    """Dependency that checks if the authenticated user has one of the allowed roles."""

    def __init__(
        self,
        allowed_roles: Sequence[Union[str, UserRole]],
        require_verified_ngo: bool = False,
    ):
        self.allowed_roles = [
            r.value if isinstance(r, UserRole) else str(r) for r in allowed_roles
        ]
        self.require_verified_ngo = require_verified_ngo

    def __call__(self, current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Operation not permitted. Required role: {', '.join(self.allowed_roles)}, "
                    f"current role: {current_user.role}"
                ),
            )
        if (
            self.require_verified_ngo
            and current_user.role == UserRole.NGO.value
            and not current_user.is_verified
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="NGO account is not verified by an admin",
            )
        return current_user


def require_role(*roles: Union[str, UserRole]) -> RoleChecker:
    """Enforce required roles on protected endpoints."""
    return RoleChecker(roles, require_verified_ngo=False)


def require_verified_role(*roles: Union[str, UserRole]) -> RoleChecker:
    """Enforce required roles and ensure NGO accounts are admin-verified."""
    return RoleChecker(roles, require_verified_ngo=True)
