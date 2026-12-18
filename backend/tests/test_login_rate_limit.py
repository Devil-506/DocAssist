"""Login brute-force protection."""
from tests.conftest import TEST_PASSWORD


def test_successful_login_not_rate_limited(client):
    for _ in range(3):
        res = client.post("/auth/login", json={"password": TEST_PASSWORD})
        assert res.status_code == 200


def test_repeated_failures_get_locked_out(client):
    for _ in range(5):
        res = client.post("/auth/login", json={"password": "wrong"})
        assert res.status_code == 401

    res = client.post("/auth/login", json={"password": "wrong"})
    assert res.status_code == 429
    assert "Retry-After" in res.headers

    res = client.post("/auth/login", json={"password": TEST_PASSWORD})
    assert res.status_code == 429


def test_successful_login_clears_previous_failures(client):
    for _ in range(3):
        client.post("/auth/login", json={"password": "wrong"})

    res = client.post("/auth/login", json={"password": TEST_PASSWORD})
    assert res.status_code == 200

    for _ in range(4):
        res = client.post("/auth/login", json={"password": "wrong"})
        assert res.status_code == 401


def test_rate_limit_ignores_spoofed_forwarded_header_by_default(client):
    """DOCASSIST_TRUST_PROXY_HEADERS is off by default, so a client can't
    dodge the lockout by sending a different X-Forwarded-For on every
    request -- the real connection's own address is what gets bucketed,
    and that doesn't change just because the header does."""
    for _ in range(5):
        client.post("/auth/login", json={"password": "wrong"}, headers={"X-Forwarded-For": "1.2.3.4"})

    res = client.post("/auth/login", json={"password": "wrong"}, headers={"X-Forwarded-For": "9.9.9.9"})
    assert res.status_code == 429


def test_rate_limit_trusts_forwarded_header_only_when_configured(client, monkeypatch):
    """With DOCASSIST_TRUST_PROXY_HEADERS on (meaning: this deployment's
    own reverse proxy is the only thing allowed to set the header), a
    different forwarded IP is correctly treated as a different bucket.
    This is the trusted-proxy deployment this flag exists for -- the
    *default* (previous test) is what protects a direct-to-internet
    deployment from the same header being forgeable by anyone."""
    import app.main as main_module

    monkeypatch.setattr(main_module, "TRUST_PROXY_HEADERS", True)

    for _ in range(5):
        client.post("/auth/login", json={"password": "wrong"}, headers={"X-Forwarded-For": "1.2.3.4"})
    res = client.post("/auth/login", json={"password": "wrong"}, headers={"X-Forwarded-For": "1.2.3.4"})
    assert res.status_code == 429  # that bucket is locked out

    res = client.post("/auth/login", json={"password": "wrong"}, headers={"X-Forwarded-For": "9.9.9.9"})
    assert res.status_code == 401  # a different forwarded IP is a different bucket, not locked out


def test_rate_limit_state_does_not_leak_between_tests(client):
    """If test isolation were broken (e.g. the rate limiter module wasn't
    included in the per-test reload chain), failed attempts from the
    previous test would still be counted here and this would immediately
    401 or 429 instead of succeeding cleanly."""
    res = client.post("/auth/login", json={"password": TEST_PASSWORD})
    assert res.status_code == 200
