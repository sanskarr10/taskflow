import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .models import ROLE_RANK, Membership, Role, User
from .security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        user_id, token_version = decode_access_token(token)
    except (jwt.PyJWTError, KeyError, ValueError):
        raise credentials_error from None
    user = db.get(User, user_id)
    # A bumped token_version means the user changed their password or logged out everywhere.
    if user is None or user.token_version != token_version:
        raise credentials_error
    return user


def require_role(minimum: Role):
    """Dependency factory: the caller must belong to the workspace in the URL with at least this role.

    Non-members get 404 (not 403) so workspace ids can't be probed.
    """

    def dependency(
        workspace_id: int,
        user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> Membership:
        membership = db.scalar(
            select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == user.id)
        )
        if membership is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
        if ROLE_RANK[membership.role] < ROLE_RANK[minimum.value]:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"You need the {minimum.value} role or higher to do this.")
        return membership

    return dependency
