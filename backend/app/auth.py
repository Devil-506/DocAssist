"""
Minimal authentication: one shared password, one signed session token.

This is deliberately not a full user-accounts system — for a prototype
serving one internal team, a single shared password behind a signed,
expiring token is a real security improvement over "wide open to anyone
who has the URL" without the complexity of a users table, password resets,
etc. If this grows into a multi-user tool, replace this module with real
per-user accounts; nothing else in the app needs to change except how a
request proves who it is.

Token format: base64(payload_json) + "." + hmac_sha256(payload, SESSION_SECRET)
No external JWT library needed for this — it's the same idea (signed,
stateless, expiring), just not pulling in a dependency for one field.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import math

from fastapi import Header, HTTPException

from app.config import ADMIN_PASSWORD, SESSION_SECRET, TOKEN_TTL_SECONDS


def _sign(payload_b64: bytes) -> str:
    sig = hmac.new(SESSION_SECRET.encode(), payload_b64, hashlib.sha256).hexdigest()
    return sig


def create_token() -> str:
    payload = {"exp": time.time() + TOKEN_TTL_SECONDS}
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload).encode())
    sig = _sign(payload_b64)
    return f"{payload_b64.decode()}.{sig}"


def verify_password(password: str) -> bool:
    # Constant-time comparison — a plain `==` leaks timing information
    # about how many leading characters matched, which is a real (if
    # minor) side channel for a password check.
    return hmac.compare_digest(password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8"))


def _verify_token(token: str) -> bool:
    try:
        payload_b64_str, sig = token.split(".", 1)
    except ValueError:
        return False

    expected_sig = _sign(payload_b64_str.encode())
    if not hmac.compare_digest(sig.encode("utf-8"), expected_sig.encode("ascii")):
        return False

    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64_str.encode()))
    except Exception:
        return False

    exp = payload.get("exp") if isinstance(payload, dict) else None
    return isinstance(exp, (int, float)) and not isinstance(exp, bool) and math.isfinite(exp) and exp > time.time()


def require_auth(authorization: str | None = Header(default=None)) -> None:
    """FastAPI dependency — add `_: None = Depends(require_auth)` to any
    route that should require a logged-in session."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authentification requise")
    token = authorization[len("Bearer ") :]
    if not _verify_token(token):
        raise HTTPException(status_code=401, detail="Session invalide ou expirée")
