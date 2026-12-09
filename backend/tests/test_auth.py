from datetime import timedelta

import pytest
from conftest import PASSWORD

from app.config import Settings
from app.models import User, utcnow


def test_register_creates_personal_workspace(client, make_account):
    a = make_account("alice@example.com", "Alice")
    workspaces = a.get("/api/workspaces").json()
    assert len(workspaces) == 1
    assert workspaces[0]["role"] == "owner" and workspaces[0]["member_count"] == 1
    assert workspaces[0]["name"] == "Alice's workspace"
    assert a.get("/api/auth/me").json() == {"id": a.id, "email": "alice@example.com", "name": "Alice"}


def test_register_validation_and_duplicates(client):
    ok = {"email": "a@example.com", "password": PASSWORD}
    assert client.post("/api/auth/register", json=ok).status_code == 201
    assert client.post("/api/auth/register", json={**ok, "email": "A@Example.com"}).status_code == 409
    assert (
        client.post("/api/auth/register", json={**ok, "email": "b@example.com", "password": "short"}).status_code == 422
    )
    assert client.post("/api/auth/register", json={**ok, "email": "not-an-email"}).status_code == 422


def test_login_and_protected_routes(client, alice):
    bad = client.post("/api/auth/login", data={"username": alice.email, "password": "wrong-password"})
    assert bad.status_code == 401
    unknown = client.post("/api/auth/login", data={"username": "nobody@example.com", "password": PASSWORD})
    assert unknown.status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    assert client.get("/api/workspaces").status_code == 401


def test_update_display_name(alice):
    assert alice.patch("/api/auth/me", {"name": "  Alice B  "}).json()["name"] == "Alice B"
    assert alice.patch("/api/auth/me", {"name": "   "}).json()["name"] is None


def test_account_locks_after_repeated_failures_and_recovers(client, alice, db):
    for _ in range(5):
        r = client.post("/api/auth/login", data={"username": alice.email, "password": "wrong-password"})
        assert r.status_code == 401
    # Locked: even the right password is refused, with a Retry-After hint.
    locked = client.post("/api/auth/login", data={"username": alice.email, "password": PASSWORD})
    assert locked.status_code == 429
    assert "Try again in" in locked.json()["detail"]
    assert int(locked.headers["Retry-After"]) > 0

    # Once the lock expires the user can log in and the counter resets.
    user = db.get(User, alice.id)
    user.locked_until = utcnow() - timedelta(seconds=1)
    db.commit()
    assert client.post("/api/auth/login", data={"username": alice.email, "password": PASSWORD}).status_code == 200


def test_successful_login_resets_failure_count(client, alice, db):
    for _ in range(3):
        client.post("/api/auth/login", data={"username": alice.email, "password": "wrong-password"})
    alice.login()
    for _ in range(4):  # would exceed the threshold if the earlier failures still counted
        client.post("/api/auth/login", data={"username": alice.email, "password": "wrong-password"})
    assert client.post("/api/auth/login", data={"username": alice.email, "password": PASSWORD}).status_code == 200


def test_change_password_revokes_other_sessions(client, alice):
    old_headers = alice.headers
    wrong = alice.put("/api/auth/password", {"current_password": "nope-nope", "new_password": "newpassword1"})
    assert wrong.status_code == 400
    ok = alice.put("/api/auth/password", {"current_password": PASSWORD, "new_password": "newpassword1"})
    assert ok.status_code == 200
    new_headers = {"Authorization": f"Bearer {ok.json()['access_token']}"}

    assert client.get("/api/auth/me", headers=old_headers).status_code == 401  # old session is dead
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200  # this session keeps working
    assert client.post("/api/auth/login", data={"username": alice.email, "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", data={"username": alice.email, "password": "newpassword1"}).status_code == 200


def test_logout_everywhere(client, alice):
    second_device = alice.login()
    assert alice.post("/api/auth/logout-all").status_code == 204
    assert client.get("/api/auth/me", headers=second_device).status_code == 401
    assert client.get("/api/auth/me", headers=alice.headers).status_code == 401
    assert alice.login()  # logging in again works


def test_production_refuses_weak_jwt_secret():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        Settings(environment="production", jwt_secret="change-me-in-production").validate_for_runtime()
    with pytest.raises(RuntimeError):
        Settings(environment="production", jwt_secret="too-short").validate_for_runtime()
    Settings(environment="production", jwt_secret="x" * 40).validate_for_runtime()
    Settings(environment="development", jwt_secret="change-me-in-production").validate_for_runtime()
