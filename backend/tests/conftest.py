import os

# Must be set before the app is imported.
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")  # override to run the suite against MySQL
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-0123456789"
os.environ["AUTO_MIGRATE"] = "false"  # tests build the schema from the models; test_migrations.py covers Alembic

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

PASSWORD = "password123"


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


class Account:
    """A signed-up user plus convenience calls, so tests read like the scenario they describe."""

    def __init__(self, client, email, name=None):
        self.client = client
        self.email = email
        body = {"email": email, "password": PASSWORD}
        if name:
            body["name"] = name
        r = client.post("/api/auth/register", json=body)
        assert r.status_code == 201, r.text
        self.id = r.json()["id"]
        self.headers = self.login()
        workspaces = client.get("/api/workspaces", headers=self.headers).json()
        self.workspace_id = workspaces[0]["id"]  # the personal workspace created at sign-up

    def login(self, password=PASSWORD):
        r = self.client.post("/api/auth/login", data={"username": self.email, "password": password})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def get(self, path, **kw):
        return self.client.get(path, headers=self.headers, **kw)

    def post(self, path, json=None, **kw):
        return self.client.post(path, json=json, headers=self.headers, **kw)

    def patch(self, path, json=None, **kw):
        return self.client.patch(path, json=json, headers=self.headers, **kw)

    def put(self, path, json=None, **kw):
        return self.client.put(path, json=json, headers=self.headers, **kw)

    def delete(self, path, **kw):
        return self.client.delete(path, headers=self.headers, **kw)

    # --- workspace-scoped shortcuts
    def tasks_url(self, wid=None):
        return f"/api/workspaces/{wid or self.workspace_id}/tasks"

    def make_task(self, wid=None, **fields):
        fields.setdefault("title", "A task")
        r = self.post(self.tasks_url(wid), fields)
        assert r.status_code == 201, r.text
        return r.json()

    def list_tasks(self, query="", wid=None):
        r = self.get(f"{self.tasks_url(wid)}?{query}")
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture()
def make_account(client):
    return lambda email, name=None: Account(client, email, name)


@pytest.fixture()
def alice(make_account):
    return make_account("alice@example.com", "Alice")


def team(make_account, roles):
    """Create accounts in alice's workspace: roles is {"bob": "member", ...}. Returns (alice, {name: Account})."""
    owner = make_account("alice@example.com", "Alice")
    people = {}
    for name, role in roles.items():
        person = make_account(f"{name}@example.com", name.title())
        r = owner.post(f"/api/workspaces/{owner.workspace_id}/members", {"email": person.email, "role": role})
        assert r.status_code == 201, r.text
        people[name] = person
    return owner, people
