"""
Login attempt rate limiting. A single shared password with no throttling
means an attacker with network access can simply try passwords as fast as
the network allows — this closes that gap.

In-memory, keyed by client IP. Same scope note as any in-memory limiter:
correct for a single backend instance; move to a shared store (Redis, a
DB table) if this is ever scaled horizontally behind a load balancer.
"""
from __future__ import annotations

import time

MAX_ATTEMPTS = 5
LOCKOUT_SECONDS = 300  # 5 minutes

_failed_attempts: dict[str, list[float]] = {}


def _prune(timestamps: list[float], now: float) -> list[float]:
    return [t for t in timestamps if now - t < LOCKOUT_SECONDS]


def is_locked_out(ip: str) -> tuple[bool, int]:
    """Returns (locked_out, seconds_until_retry)."""
    now = time.time()
    timestamps = _prune(_failed_attempts.get(ip, []), now)
    _failed_attempts[ip] = timestamps

    if len(timestamps) >= MAX_ATTEMPTS:
        oldest = min(timestamps)
        retry_after = int(LOCKOUT_SECONDS - (now - oldest))
        return True, max(retry_after, 1)
    return False, 0


def record_failed_attempt(ip: str) -> None:
    now = time.time()
    timestamps = _prune(_failed_attempts.get(ip, []), now)
    timestamps.append(now)
    _failed_attempts[ip] = timestamps


def clear_attempts(ip: str) -> None:
    """Called on successful login — a correct password should immediately
    restore full attempts, not leave a legitimate user penalized for
    earlier typos."""
    _failed_attempts.pop(ip, None)
