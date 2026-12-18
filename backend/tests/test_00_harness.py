"""Validates the test harness itself: isolation, mocking, auth fixture."""


def test_health_is_public(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"ok": True}


def test_protected_route_requires_auth(client):
    res = client.get("/documents")
    assert res.status_code == 401


def test_login_wrong_password(client):
    res = client.post("/auth/login", json={"password": "definitely-wrong"})
    assert res.status_code == 401


def test_login_correct_password_and_use_token(client):
    from tests.conftest import TEST_PASSWORD

    res = client.post("/auth/login", json={"password": TEST_PASSWORD})
    assert res.status_code == 200
    token = res.json()["token"]

    res2 = client.get("/documents", headers={"Authorization": f"Bearer {token}"})
    assert res2.status_code == 200
    assert res2.json() == []


def test_auth_client_fixture_is_preauthenticated(auth_client):
    res = auth_client.get("/documents")
    assert res.status_code == 200


def test_each_test_gets_isolated_storage(auth_client, temp_data_dir):
    """If isolation is broken, a document from a previous test would leak
    in here. This test alone can't prove it, but running the suite twice
    in a row and getting the same result each time is the real check —
    see the upload test for a stronger version of this."""
    res = auth_client.get("/documents")
    assert res.json() == []
