"""
Single-password login for the API.

Set APP_PASSWORD. POST /auth/login returns a signed token that expires; every
clinical endpoint requires it as "Authorization: Bearer <token>". Without
APP_PASSWORD the protected endpoints refuse all requests.

AUTH_SECRET signs the tokens. If unset, a random one is used and everyone is
logged out when the server restarts.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

TOKEN_SECONDS = 8 * 60 * 60
MAX_FAILURES = 5
LOCKOUT_SECONDS = 5 * 60
MAX_TOTAL_FAILURES = 50  # backstop if client addresses are faked

_random_secret = secrets.token_bytes(32)
_failures: dict[str, list[float]] = {}  # per process, keyed by client address
_bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/auth", tags=["Auth"])


def _password() -> str:
    password = os.environ.get("APP_PASSWORD", "")
    if not password:
        raise HTTPException(503, "Login is not configured. Set APP_PASSWORD on the server.")
    return password


def _fallback_secret() -> bytes:
    # Serverless hosts run many short-lived instances, which must agree on a key.
    # The database address holds a password, so derive one from it there.
    if os.environ.get("VERCEL"):
        return hashlib.sha256(("token:" + os.environ.get("DATABASE_URL", "")).encode()).digest()
    return _random_secret


def _sign(expires: int) -> str:
    # The password is part of the key, so changing it ends existing sessions.
    secret = os.environ.get("AUTH_SECRET", "").encode() or _fallback_secret()
    return hmac.new(secret, f"{expires}:{_password()}".encode(), hashlib.sha256).hexdigest()


def issue_token() -> str:
    expires = int(time.time()) + TOKEN_SECONDS
    return f"{expires}.{_sign(expires)}"


def require_auth(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
    _password()
    token = credentials.credentials if credentials else ""
    expires, _, signature = token.partition(".")
    if (not expires.isdigit() or int(expires) < time.time()
            or not hmac.compare_digest(signature.encode(), _sign(int(expires)).encode())):
        raise HTTPException(401, "Please sign in.", headers={"WWW-Authenticate": "Bearer"})


class LoginRequest(BaseModel):
    password: str = Field(max_length=200)


def _client_address(request: Request) -> str:
    # Behind a hosting proxy every request comes from the proxy's own address.
    forwarded = request.headers.get("x-forwarded-for", "")
    if (os.environ.get("TRUST_PROXY") or os.environ.get("VERCEL")) and forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.post("/login")
def login(body: LoginRequest, request: Request) -> dict:
    password = _password()
    client = _client_address(request)
    now = time.time()
    total = sum(1 for times in _failures.values() for t in times if now - t < LOCKOUT_SECONDS)
    recent = [t for t in _failures.get(client, []) if now - t < LOCKOUT_SECONDS]
    if len(recent) >= MAX_FAILURES or total >= MAX_TOTAL_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in a few minutes.")
    if not hmac.compare_digest(body.password.encode(), password.encode()):
        _failures[client] = recent + [now]
        raise HTTPException(401, "Wrong password.")
    _failures.pop(client, None)
    return {"token": issue_token(), "expires_in": TOKEN_SECONDS}
