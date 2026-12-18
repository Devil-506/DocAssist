"""Fail-closed production configuration and bounded file copying."""
from urllib.parse import urlsplit


def validate_production(password, secret, origins, ttl, live_db, live_url, allowed_tables):
    if len(password) < 16 or password == 'changeme':
        raise ValueError('Set DOCASSIST_ADMIN_PASSWORD (at least 16 characters).')
    if len(secret) < 32 or secret == 'dev-secret-change-in-production' or secret == password:
        raise ValueError('Set an independent DOCASSIST_SESSION_SECRET (at least 32 characters).')
    if not origins or any(not valid_origin(origin) for origin in origins):
        raise ValueError('Production CORS_ORIGINS must contain explicit HTTPS origins.')
    if not 1 <= ttl <= 86400:
        raise ValueError('Session TTL must be between 1 and 86400 seconds.')
    if live_db and (not live_url or not allowed_tables):
        raise ValueError('Live SQL requires a read-only connection and explicit table allowlist.')


def valid_origin(value):
    try:
        u = urlsplit(value)
        return (u.scheme == 'https' and bool(u.hostname) and not u.username and
                not u.password and not u.path and not u.query and not u.fragment and '*' not in value)
    except ValueError:
        return False


class UploadTooLarge(ValueError):
    pass


def bounded_copy(source, target, limit):
    if limit <= 0:
        raise ValueError('Upload limit must be positive.')
    total = 0
    while True:
        block = source.read(min(65536, limit - total + 1))
        if not block:
            return total
        total += len(block)
        if total > limit:
            raise UploadTooLarge('Document exceeds the configured size limit.')
        target.write(block)


def spreadsheet_safe(value):
    """Protect untrusted textual CSV cells from spreadsheet formula interpretation."""
    if not isinstance(value, str):
        return value
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value
