from datetime import datetime, timedelta, timezone
from functools import lru_cache

import bcrypt
import jwt

from .config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


@lru_cache
def dummy_hash() -> str:
    """Checked when the email is unknown so the response time doesn't reveal which accounts exist."""
    return hash_password("not-a-real-password")


def create_access_token(user_id: int, token_version: int) -> str:
    s = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(minutes=s.access_token_expire_minutes)
    claims = {"sub": str(user_id), "tv": token_version, "exp": expire}
    return jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_access_token(token: str) -> tuple[int, int]:
    """Returns (user_id, token_version). Raises jwt.PyJWTError, KeyError or ValueError if invalid."""
    s = get_settings()
    payload = jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm])
    return int(payload["sub"]), int(payload["tv"])
