import os

os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["JWT_SECRET"] = "test-secret"

import pytest
from fastapi.testclient import TestClient

from app.database import Base, engine
from app.main import app


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c


def auth_headers(client, email="a@example.com", password="password123"):
    client.post("/api/auth/register", json={"email": email, "password": password})
    r = client.post("/api/auth/login", data={"username": email, "password": password})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200


def test_register_and_login(client):
    r = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123"})
    assert r.status_code == 201
    dup = client.post("/api/auth/register", json={"email": "a@example.com", "password": "password123"})
    assert dup.status_code == 409
    bad = client.post("/api/auth/login", data={"username": "a@example.com", "password": "wrongpass1"})
    assert bad.status_code == 401
    h = auth_headers(client)
    assert client.get("/api/auth/me", headers=h).json()["email"] == "a@example.com"


def test_tasks_require_auth(client):
    assert client.get("/api/tasks").status_code == 401


def test_task_crud(client):
    h = auth_headers(client)
    created = client.post("/api/tasks", json={"title": "Write tests"}, headers=h)
    assert created.status_code == 201
    tid = created.json()["id"]

    assert len(client.get("/api/tasks", headers=h).json()) == 1

    upd = client.patch(f"/api/tasks/{tid}", json={"status": "done"}, headers=h)
    assert upd.json()["status"] == "done"
    assert client.get("/api/tasks?status=todo", headers=h).json() == []
    assert len(client.get("/api/tasks?status=done", headers=h).json()) == 1

    assert client.delete(f"/api/tasks/{tid}", headers=h).status_code == 204
    assert client.get(f"/api/tasks/{tid}", headers=h).status_code == 404


def test_users_cannot_see_each_others_tasks(client):
    h1 = auth_headers(client, "one@example.com")
    h2 = auth_headers(client, "two@example.com")
    tid = client.post("/api/tasks", json={"title": "private"}, headers=h1).json()["id"]
    assert client.get(f"/api/tasks/{tid}", headers=h2).status_code == 404
    assert client.get("/api/tasks", headers=h2).json() == []
