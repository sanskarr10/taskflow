import os

os.environ["DATABASE_URL"] = "sqlite:///./test.db"
os.environ["JWT_SECRET"] = "test-secret"

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.database import Base, ensure_schema, engine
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


def make_task(client, h, **fields):
    r = client.post("/api/tasks", json=fields, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- basics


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
    assert client.get("/api/tasks/stats").status_code == 401


def test_task_crud(client):
    h = auth_headers(client)
    created = client.post("/api/tasks", json={"title": "Write tests"}, headers=h)
    assert created.status_code == 201
    body = created.json()
    assert body["priority"] == "medium" and body["tags"] == [] and body["due_date"] is None
    tid = body["id"]

    assert len(client.get("/api/tasks", headers=h).json()) == 1

    upd = client.patch(f"/api/tasks/{tid}", json={"status": "done"}, headers=h)
    assert upd.json()["status"] == "done"
    assert upd.json()["completed_at"] is not None
    assert client.get("/api/tasks?status=todo", headers=h).json() == []
    assert len(client.get("/api/tasks?status=done", headers=h).json()) == 1

    reopened = client.patch(f"/api/tasks/{tid}", json={"status": "todo"}, headers=h)
    assert reopened.json()["completed_at"] is None

    assert client.delete(f"/api/tasks/{tid}", headers=h).status_code == 204
    assert client.get(f"/api/tasks/{tid}", headers=h).status_code == 404


def test_users_cannot_see_each_others_tasks(client):
    h1 = auth_headers(client, "one@example.com")
    h2 = auth_headers(client, "two@example.com")
    tid = client.post("/api/tasks", json={"title": "private"}, headers=h1).json()["id"]
    assert client.get(f"/api/tasks/{tid}", headers=h2).status_code == 404
    assert client.get("/api/tasks", headers=h2).json() == []
    assert client.patch(f"/api/tasks/{tid}", json={"title": "x"}, headers=h2).status_code == 404
    assert client.delete("/api/tasks/completed", headers=h2).json() == {"deleted": 0}


# ---------------------------------------------------------------- new task fields


def test_priority_due_date_and_tags(client):
    h = auth_headers(client)
    t = make_task(
        client, h, title="Ship v1", priority="high", due_date="2026-12-24", tags=["  Backend ", "backend", "DevOps"]
    )
    assert t["priority"] == "high"
    assert t["due_date"] == "2026-12-24"
    assert t["tags"] == ["backend", "devops"]  # trimmed, lower-cased, de-duplicated

    # due_date can be cleared by sending null; omitted fields stay untouched.
    upd = client.patch(f"/api/tasks/{t['id']}", json={"due_date": None}, headers=h).json()
    assert upd["due_date"] is None and upd["priority"] == "high" and upd["tags"] == ["backend", "devops"]

    # title can't be blanked.
    assert client.patch(f"/api/tasks/{t['id']}", json={"title": "   "}, headers=h).status_code == 422


def test_validation_errors(client):
    h = auth_headers(client)
    assert client.post("/api/tasks", json={"title": "x", "priority": "urgent"}, headers=h).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "tags": ["a" * 25]}, headers=h).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "tags": [str(i) for i in range(9)]}, headers=h).status_code == 422
    assert client.post("/api/tasks", json={"title": "x", "due_date": "not-a-date"}, headers=h).status_code == 422


# ---------------------------------------------------------------- search / filter / sort


def test_search_filter_and_sort(client):
    h = auth_headers(client)
    make_task(client, h, title="Fix login bug", priority="high", due_date="2026-12-10")
    make_task(client, h, title="Write docs", description="API reference", priority="low")
    make_task(client, h, title="Deploy 100% release", priority="medium", due_date="2026-12-05")

    def titles(query):
        return [t["title"] for t in client.get(f"/api/tasks?{query}", headers=h).json()]

    assert titles("q=login") == ["Fix login bug"]
    assert titles("q=reference") == ["Write docs"]  # matches description
    assert titles("q=100%25") == ["Deploy 100% release"]  # '%' is literal, not a wildcard
    assert titles("q=%25") == ["Deploy 100% release"]
    assert titles("priority=low") == ["Write docs"]

    assert titles("sort=priority_desc") == ["Fix login bug", "Deploy 100% release", "Write docs"]
    assert titles("sort=due_asc") == ["Deploy 100% release", "Fix login bug", "Write docs"]  # no date -> last
    assert titles("sort=title_asc") == ["Deploy 100% release", "Fix login bug", "Write docs"]
    assert client.get("/api/tasks?sort=bogus", headers=h).status_code == 422

    # Overdue relative to the client's date; done tasks never count as overdue.
    assert titles("overdue=true&today=2026-12-06") == ["Deploy 100% release"]
    assert sorted(titles("overdue=true&today=2026-12-20")) == ["Deploy 100% release", "Fix login bug"]
    done_id = client.get("/api/tasks?q=Deploy", headers=h).json()[0]["id"]
    client.patch(f"/api/tasks/{done_id}", json={"status": "done"}, headers=h)
    assert titles("overdue=true&today=2026-12-06") == []


# ---------------------------------------------------------------- stats / tags / export / bulk


def test_stats(client):
    h = auth_headers(client)
    today = date(2026, 12, 6)
    make_task(client, h, title="late", due_date=(today - timedelta(days=2)).isoformat(), priority="high")
    make_task(client, h, title="today", due_date=today.isoformat())
    make_task(client, h, title="soon", due_date=(today + timedelta(days=3)).isoformat(), priority="low")
    make_task(client, h, title="later", due_date=(today + timedelta(days=30)).isoformat())
    make_task(client, h, title="finished", status="done", due_date=(today - timedelta(days=9)).isoformat())
    make_task(client, h, title="working", status="in_progress")

    s = client.get("/api/tasks/stats?today=2026-12-06", headers=h).json()
    assert s["total"] == 6
    assert s["by_status"] == {"todo": 4, "in_progress": 1, "done": 1}
    assert (s["overdue"], s["due_today"], s["due_soon"]) == (1, 1, 1)
    assert s["open_by_priority"] == {"low": 1, "medium": 3, "high": 1}
    assert s["completion_rate"] == 17


def test_stats_empty(client):
    h = auth_headers(client)
    s = client.get("/api/tasks/stats", headers=h).json()
    assert s["total"] == 0 and s["completion_rate"] == 0


def test_tags_endpoint(client):
    h = auth_headers(client)
    make_task(client, h, title="a", tags=["api", "bug"])
    make_task(client, h, title="b", tags=["api"])
    assert client.get("/api/tasks/tags", headers=h).json() == [
        {"tag": "api", "count": 2},
        {"tag": "bug", "count": 1},
    ]


def test_export_csv_neutralises_formulas(client):
    h = auth_headers(client)
    make_task(client, h, title="=HYPERLINK(\"http://evil\")", tags=["x"], priority="high")
    r = client.get("/api/tasks/export.csv", headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("id,title,description,status,priority")
    assert "'=HYPERLINK" in lines[1]
    assert not any(cell.startswith("=") for cell in lines[1].split(","))


def test_clear_completed(client):
    h = auth_headers(client)
    make_task(client, h, title="keep")
    make_task(client, h, title="gone 1", status="done")
    make_task(client, h, title="gone 2", status="done")
    assert client.delete("/api/tasks/completed", headers=h).json() == {"deleted": 2}
    assert [t["title"] for t in client.get("/api/tasks", headers=h).json()] == ["keep"]


# ---------------------------------------------------------------- account


def test_change_password(client):
    h = auth_headers(client)
    wrong = client.put("/api/auth/password", json={"current_password": "nope-nope", "new_password": "newpassword1"}, headers=h)
    assert wrong.status_code == 400
    ok = client.put("/api/auth/password", json={"current_password": "password123", "new_password": "newpassword1"}, headers=h)
    assert ok.status_code == 204
    assert client.post("/api/auth/login", data={"username": "a@example.com", "password": "password123"}).status_code == 401
    assert client.post("/api/auth/login", data={"username": "a@example.com", "password": "newpassword1"}).status_code == 200


# ---------------------------------------------------------------- schema upgrade


def test_schema_upgrade_adds_missing_columns(tmp_path):
    """A database created by v1.0 (no priority/due_date/tags) is upgraded in place."""
    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255), password_hash VARCHAR(255), created_at DATETIME)"))
        conn.execute(
            text(
                "CREATE TABLE tasks (id INTEGER PRIMARY KEY, title VARCHAR(200), description TEXT, status VARCHAR(11), "
                "created_at DATETIME, updated_at DATETIME, owner_id INTEGER)"
            )
        )
        conn.execute(text("INSERT INTO tasks (id, title, status, owner_id) VALUES (1, 'old task', 'todo', 1)"))

    added = ensure_schema(eng)
    assert set(added) == {"priority", "due_date", "tags", "completed_at"}
    assert {c["name"] for c in inspect(eng).get_columns("tasks")} >= set(added)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT priority FROM tasks WHERE id = 1")).scalar() == "medium"
    assert ensure_schema(eng) == []  # idempotent
