from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User, UserRole
from app.schemas.user import NGORegister, UserRegister, UserLogin, UserResponse, Token
from app.auth.security import hash_password, verify_password, create_access_token
from app.auth.dependencies import get_current_user

router = APIRouter(tags=["Authentication"])

PUBLIC_ALLOWED_ROLES = {UserRole.DONOR, UserRole.RECEIVER}


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user_in: UserRegister, db: Session = Depends(get_db)):
    """Public registration endpoint accepting only 'donor' and 'receiver' roles."""
    if user_in.role not in PUBLIC_ALLOWED_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration only allows 'donor' and 'receiver' roles",
        )

    existing_user = db.query(User).filter(User.email == user_in.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    new_user = User(
        email=user_in.email,
        hashed_password=hash_password(user_in.password),
        role=user_in.role.value,
        is_verified=True,
        full_name=user_in.full_name,
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@router.post("/ngo/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register_ngo(ngo_in: NGORegister, db: Session = Depends(get_db)):
    """Register an NGO account in an unverified state until an admin verifies it."""
    existing_user = db.query(User).filter(User.email == ngo_in.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    new_ngo = User(
        email=ngo_in.email,
        hashed_password=hash_password(ngo_in.password),
        role=UserRole.NGO.value,
        is_verified=False,
        full_name=ngo_in.full_name.strip(),
    )
    db.add(new_ngo)
    db.commit()
    db.refresh(new_ngo)
    return new_ngo


@router.post("/login", response_model=Token)
def login(login_in: UserLogin, db: Session = Depends(get_db)):
    """Authenticate user with email and password, returning a JWT containing the user's role."""
    user = db.query(User).filter(User.email == login_in.email).first()
    if not user or not verify_password(login_in.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_payload = {
        "sub": user.email,
        "role": user.role,
        "user_id": user.id,
    }
    access_token = create_access_token(data=token_payload)

    return Token(
        access_token=access_token,
        token_type="bearer",
        role=user.role,
        user_id=user.id,
        is_verified=user.is_verified,
    )


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    """Get current authenticated user profile."""
    return current_user
