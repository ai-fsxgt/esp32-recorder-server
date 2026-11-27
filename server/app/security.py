from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

SESSION_COOKIE = "recorder_session"
ADMIN_TOKEN_TTL = timedelta(days=7)
SESSION_TTL = timedelta(days=30)

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), password_hash.encode())


def create_token(kind: str, data: dict[str, Any], expires_in: timedelta) -> str:
    payload = {**data, "kind": kind, "exp": datetime.now(UTC) + expires_in}
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_token(kind: str, token: str) -> dict[str, Any] | None:
    """Returns None for invalid or expired tokens and tokens issued for another purpose."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return payload if payload.get("kind") == kind else None


def require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> str:
    payload = decode_token("admin", credentials.credentials) if credentials else None
    if payload is None:
        raise HTTPException(401, "登录已过期，请重新登录")
    return payload["sub"]


def session_user_id(request: Request) -> int | None:
    token = request.cookies.get(SESSION_COOKIE)
    payload = decode_token("session", token) if token else None
    return int(payload["sub"]) if payload else None
