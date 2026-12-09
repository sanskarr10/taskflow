"""Create a demo workspace with a small team, tasks, comments and history, through the public API.

    python scripts/seed_demo.py                       # against http://localhost:8000
    python scripts/seed_demo.py --api http://localhost:3000
    DATABASE_URL=... python scripts/seed_demo.py --spread   # also spread task dates over the last 2 weeks

Accounts (password for all: demo-password-1)
    alice@example.com  owner    bob@example.com  member    carol@example.com  viewer
"""

import argparse
import random
import sys
from datetime import date, timedelta

import httpx

PASSWORD = "demo-password-1"
PEOPLE = {
    "alice": ("alice@example.com", "Alice Rao"),
    "bob": ("bob@example.com", "Bob Mehta"),
    "carol": ("carol@example.com", "Carol Iyer"),
}
WORKSPACE = "Platform team"


def day(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


# (title, description, status, priority, due offset in days, tags, assignee, creator)
TASKS = [
    (
        "Fix login rate limiting",
        "Block brute-force attempts on /auth/login",
        "in_progress",
        "high",
        -2,
        ["security", "backend"],
        "bob",
        "alice",
    ),
    (
        "Add Prometheus metrics",
        "Expose /metrics and build a Grafana dashboard",
        "in_progress",
        "medium",
        0,
        ["observability"],
        "alice",
        "alice",
    ),
    (
        "Write Helm chart",
        "Replace the raw manifests with a chart and per-environment values",
        "todo",
        "medium",
        9,
        ["k8s"],
        "bob",
        "alice",
    ),
    (
        "Set up Terraform remote state",
        "S3 bucket with locking, one state per environment",
        "todo",
        "low",
        1,
        ["terraform", "aws"],
        None,
        "bob",
    ),
    ("Migrate sessions to refresh tokens", None, "todo", "high", 5, ["security", "backend"], "alice", "alice"),
    ("Dockerize services", None, "done", "high", None, ["docker"], "alice", "alice"),
    (
        "GitHub Actions pipeline",
        "Test, build, push and deploy on every merge",
        "done",
        "medium",
        None,
        ["ci"],
        "bob",
        "bob",
    ),
    (
        "Alembic migrations",
        "Replace the startup column upgrade",
        "done",
        "high",
        None,
        ["backend", "database"],
        "alice",
        "alice",
    ),
    (
        "Write the on-call runbook",
        "What to do when the API pages us",
        "in_progress",
        "medium",
        3,
        ["docs"],
        "bob",
        "bob",
    ),
    ("Review Terraform plan for staging", None, "todo", "medium", -1, ["terraform"], "alice", "bob"),
    ("Evaluate Argo CD", "GitOps for the Kubernetes deploys", "todo", "low", 14, ["k8s", "ci"], None, "alice"),
    ("Load test the task list endpoint", None, "done", "low", None, ["backend"], "bob", "bob"),
    (
        "Rotate the JWT signing secret",
        "Document the process and schedule it",
        "todo",
        "high",
        2,
        ["security"],
        None,
        "alice",
    ),
    ("Add dashboards for error rate", None, "todo", "medium", 7, ["observability"], None, "bob"),
]

COMMENTS = {
    "Fix login rate limiting": [
        ("bob", "Lockout is in. Still need a per-IP limit at the ingress."),
        ("alice", "Agreed, let's do the ingress limit next sprint."),
    ],
    "Add Prometheus metrics": [("bob", "Use the route template as the label so cardinality stays flat.")],
    "Write Helm chart": [("alice", "Start from the existing manifests in k8s/.")],
}


def fail(message: str):
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def spread_dates(workspace_id: int) -> None:
    """Move task timestamps into the last two weeks so the Insights charts have something to show."""
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import Task

    rng = random.Random(7)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as db:
        for task in db.scalars(select(Task).where(Task.workspace_id == workspace_id)):
            task.created_at = now - timedelta(days=rng.uniform(0.5, 13), hours=rng.uniform(0, 8))
            if task.status.value == "done":
                task.completed_at = min(now, task.created_at + timedelta(days=rng.uniform(0.5, 5)))
        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://localhost:8000", help="base URL of the API (or of the frontend)")
    parser.add_argument(
        "--spread", action="store_true", help="spread task dates over the last 14 days (needs DATABASE_URL)"
    )
    args = parser.parse_args()

    client = httpx.Client(base_url=args.api, timeout=30)
    headers, ids = {}, {}
    for key, (email, name) in PEOPLE.items():
        r = client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "name": name})
        if r.status_code not in (201, 409):
            fail(f"could not register {email}: {r.status_code} {r.text}")
        r = client.post("/api/auth/login", data={"username": email, "password": PASSWORD})
        if r.status_code != 200:
            fail(f"could not log in as {email}: {r.status_code} {r.text}")
        headers[key] = {"Authorization": f"Bearer {r.json()['access_token']}"}
        ids[key] = client.get("/api/auth/me", headers=headers[key]).json()["id"]

    existing = client.get("/api/workspaces", headers=headers["alice"]).json()
    if any(w["name"] == WORKSPACE for w in existing):
        fail(f'the "{WORKSPACE}" workspace already exists; use a fresh database to re-seed')

    workspace_id = client.post("/api/workspaces", json={"name": WORKSPACE}, headers=headers["alice"]).json()["id"]
    for key, role in (("bob", "member"), ("carol", "viewer")):
        r = client.post(
            f"/api/workspaces/{workspace_id}/members",
            json={"email": PEOPLE[key][0], "role": role},
            headers=headers["alice"],
        )
        r.raise_for_status()

    tasks_url = f"/api/workspaces/{workspace_id}/tasks"
    created = {}
    for title, description, status, priority, due, tags, assignee, creator in TASKS:
        body = {
            "title": title,
            "description": description,
            "status": "todo" if status == "done" else status,
            "priority": priority,
            "due_date": day(due) if due is not None else None,
            "tags": tags,
            "assignee_id": ids[assignee] if assignee else None,
        }
        r = client.post(tasks_url, json=body, headers=headers[creator])
        r.raise_for_status()
        task = r.json()
        created[title] = task["id"]
        if status == "done":  # finish it as the assignee so the history reads naturally
            client.patch(
                f"{tasks_url}/{task['id']}", json={"status": "done"}, headers=headers[assignee or creator]
            ).raise_for_status()

    for title, comments in COMMENTS.items():
        for author, text in comments:
            client.post(
                f"{tasks_url}/{created[title]}/comments", json={"body": text}, headers=headers[author]
            ).raise_for_status()

    if args.spread:
        spread_dates(workspace_id)

    print(f'Seeded "{WORKSPACE}" (workspace {workspace_id}) with {len(TASKS)} tasks.')
    print(
        "Log in as alice@example.com (owner), bob@example.com (member) or carol@example.com (viewer), "
        f"password {PASSWORD}"
    )


if __name__ == "__main__":
    main()
