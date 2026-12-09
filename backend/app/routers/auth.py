import math
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import record
from ..config import get_settings
from ..database import get_db
from ..deps import get_current_user
from ..metrics import LOGINS
from ..models import Membership, Role, User, Workspace, utcnow
from ..schemas import PasswordChange, Token, UserCreate, UserOut, UserUpdate
from ..security import create_access_token, dummy_hash, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Session = Depends(get_db)):
    email = payload.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(email=email, name=payload.name, password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    # Everyone starts with a personal workspace they own.
    label = payload.name or email.split("@")[0]
    workspace = Workspace(name=f"{label}'s workspace"[:80], created_by_id=user.id)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.owner.value))
    record(db, workspace.id, user, "workspace.created", name=workspace.name)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    settings = get_settings()
    now = utcnow()
    user = db.scalar(select(User).where(User.email == form.username.lower()))

    if user and user.locked_until and user.locked_until > now:
        LOGINS.labels("locked").inc()
        seconds = max(1, math.ceil((user.locked_until - now).total_seconds()))
        minutes = math.ceil(seconds / 60)
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many failed log in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(seconds)},
        )

    password_ok = verify_password(form.password, user.password_hash if user else dummy_hash())
    if not user or not password_ok:
        LOGINS.labels("failure").inc()
        if user:
            user.failed_login_count += 1
            if user.failed_login_count >= settings.lockout_threshold:
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                user.failed_login_count = 0
            db.commit()
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user.failed_login_count = 0
    user.locked_until = None
    db.commit()
    LOGINS.labels("success").inc()
    return Token(access_token=create_access_token(user.id, user.token_version))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(payload: UserUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.name = payload.name
    db.commit()
    db.refresh(user)
    return user


@router.put("/password", response_model=Token)
def change_password(payload: PasswordChange, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    # 400 (not 401) so the client doesn't treat a typo as an expired session.
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    user.token_version += 1  # signs out every other device
    db.commit()
    # The caller keeps working: hand back a token for the new version.
    return Token(access_token=create_access_token(user.id, user.token_version))


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_everywhere(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    user.token_version += 1
    db.commit()
