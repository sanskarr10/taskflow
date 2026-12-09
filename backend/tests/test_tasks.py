from datetime import date, timedelta

from conftest import team


def test_task_crud(alice):
    body = alice.make_task(title="Write tests")
    assert body["priority"] == "medium" and body["tags"] == [] and body["due_date"] is None
    assert body["assignee"] is None and body["created_by"]["email"] == alice.email
    assert body["version"] == 1 and body["comment_count"] == 0
    assert body["created_at"].endswith("Z")  # timestamps are explicit UTC
    url = f"{alice.tasks_url()}/{body['id']}"

    done = alice.patch(url, {"status": "done"}).json()
    assert done["status"] == "done" and done["completed_at"] is not None and done["version"] == 2
    assert alice.list_tasks("status=todo") == []
    assert len(alice.list_tasks("status=done")) == 1

    reopened = alice.patch(url, {"status": "todo"}).json()
    assert reopened["completed_at"] is None

    assert alice.delete(url).status_code == 204
    assert alice.get(url).status_code == 404


def test_fields_normalisation_and_clearing(alice):
    t = alice.make_task(
        title="  Ship v1 ", priority="high", due_date="2026-12-24", tags=["  Backend ", "backend", "DevOps"]
    )
    assert t["title"] == "Ship v1" and t["priority"] == "high" and t["due_date"] == "2026-12-24"
    assert t["tags"] == ["backend", "devops"]
    url = f"{alice.tasks_url()}/{t['id']}"

    upd = alice.patch(url, {"due_date": None}).json()  # null clears a date; omitted fields stay untouched
    assert upd["due_date"] is None and upd["priority"] == "high" and upd["tags"] == ["backend", "devops"]
    assert alice.patch(url, {"title": "   "}).status_code == 422


def test_no_op_update_does_not_bump_version_or_log(alice):
    t = alice.make_task(title="Same", priority="low")
    url = f"{alice.tasks_url()}/{t['id']}"
    same = alice.patch(url, {"title": "Same", "priority": "low"}).json()
    assert same["version"] == 1
    feed = alice.get(f"/api/workspaces/{alice.workspace_id}/activity?task_id={t['id']}").json()
    assert [a["action"] for a in feed] == ["task.created"]


def test_validation_errors(alice):
    url = alice.tasks_url()
    assert alice.post(url, {"title": "x", "priority": "urgent"}).status_code == 422
    assert alice.post(url, {"title": "x", "tags": ["a" * 25]}).status_code == 422
    assert alice.post(url, {"title": "x", "tags": [str(i) for i in range(9)]}).status_code == 422
    assert alice.post(url, {"title": "x", "due_date": "not-a-date"}).status_code == 422
    assert alice.post(url, {"title": ""}).status_code == 422


def test_assignment(make_account):
    alice, people = team(make_account, {"mia": "member"})
    outsider = make_account("eve@example.com")
    t = alice.make_task(title="Review", assignee_id=people["mia"].id)
    assert t["assignee"]["email"] == "mia@example.com"
    url = f"{alice.tasks_url()}/{t['id']}"

    assert alice.patch(url, {"assignee_id": outsider.id}).status_code == 400  # not in the workspace
    assert alice.post(alice.tasks_url(), {"title": "x", "assignee_id": 9999}).status_code == 400
    assert alice.patch(url, {"assignee_id": alice.id}).json()["assignee"]["email"] == alice.email
    assert alice.patch(url, {"assignee_id": None}).json()["assignee"] is None  # null unassigns


def test_search_filter_and_sort(alice):
    alice.make_task(title="Fix login bug", priority="high", due_date="2026-12-10")
    alice.make_task(title="Write docs", description="API reference", priority="low")
    alice.make_task(title="Deploy 100% release", priority="medium", due_date="2026-12-05")

    def titles(query):
        return [t["title"] for t in alice.list_tasks(query)]

    assert titles("q=login") == ["Fix login bug"]
    assert titles("q=reference") == ["Write docs"]  # matches description
    assert titles("q=100%25") == ["Deploy 100% release"]  # '%' is literal, not a wildcard
    assert titles("q=%25") == ["Deploy 100% release"]
    assert titles("priority=low") == ["Write docs"]

    assert titles("sort=priority_desc") == ["Fix login bug", "Deploy 100% release", "Write docs"]
    assert titles("sort=due_asc") == ["Deploy 100% release", "Fix login bug", "Write docs"]  # no date -> last
    assert titles("sort=title_asc") == ["Deploy 100% release", "Fix login bug", "Write docs"]
    assert titles("sort=created_asc") == ["Fix login bug", "Write docs", "Deploy 100% release"]
    assert alice.get(f"{alice.tasks_url()}?sort=bogus").status_code == 422

    # Overdue is relative to the client's date; done tasks never count as overdue.
    assert titles("overdue=true&today=2026-12-06") == ["Deploy 100% release"]
    assert sorted(titles("overdue=true&today=2026-12-20")) == ["Deploy 100% release", "Fix login bug"]
    done_id = alice.list_tasks("q=Deploy")[0]["id"]
    alice.patch(f"{alice.tasks_url()}/{done_id}", {"status": "done"})
    assert titles("overdue=true&today=2026-12-06") == []


def test_assignee_filters(make_account):
    alice, people = team(make_account, {"mia": "member"})
    mia = people["mia"]
    alice.make_task(title="mine", assignee_id=alice.id)
    alice.make_task(title="hers", assignee_id=mia.id)
    alice.make_task(title="nobody's")

    def titles(person, query):
        return sorted(t["title"] for t in person.list_tasks(query, wid=alice.workspace_id))

    assert titles(alice, "assignee=me") == ["mine"]
    assert titles(mia, "assignee=me") == ["hers"]
    assert titles(alice, "assignee=unassigned") == ["nobody's"]
    assert titles(alice, f"assignee={mia.id}") == ["hers"]
    assert alice.get(f"{alice.tasks_url()}?assignee=bogus").status_code == 422


def test_stats(make_account):
    alice, people = team(make_account, {"mia": "member"})
    today = date(2026, 12, 6)
    day = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    alice.make_task(title="late", due_date=day(-2), priority="high", assignee_id=alice.id)
    alice.make_task(title="today", due_date=day(0), assignee_id=people["mia"].id)
    alice.make_task(title="soon", due_date=day(3), priority="low")
    alice.make_task(title="later", due_date=day(30))
    alice.make_task(title="finished", status="done", due_date=day(-9), assignee_id=alice.id)
    alice.make_task(title="working", status="in_progress")

    s = alice.get(f"{alice.tasks_url()}/stats?today=2026-12-06").json()
    assert s["total"] == 6
    assert s["by_status"] == {"todo": 4, "in_progress": 1, "done": 1}
    assert (s["overdue"], s["due_today"], s["due_soon"]) == (1, 1, 1)
    assert s["open_by_priority"] == {"low": 1, "medium": 3, "high": 1}
    assert s["completion_rate"] == 17
    assert s["unassigned_open"] == 3

    load = {row["email"]: (row["open"], row["done"]) for row in s["by_assignee"]}
    assert load == {alice.email: (1, 1), "mia@example.com": (1, 0), None: (3, 0)}
    assert len(s["throughput"]) == 14 and s["throughput"][-1]["date"] == "2026-12-06"


def test_stats_throughput_and_cycle_time(alice, db):
    from app.models import Task, utcnow

    t = alice.make_task(title="done soon", status="done")
    row = db.get(Task, t["id"])
    row.created_at = utcnow() - timedelta(days=3)  # took about three days
    row.completed_at = utcnow()
    db.commit()
    today = utcnow().date().isoformat()
    s = alice.get(f"{alice.tasks_url()}/stats?today={today}").json()
    assert s["avg_cycle_days"] == 3.0
    assert s["throughput"][-1]["completed"] == 1
    assert s["throughput"][-4]["created"] == 1


def test_stats_empty(alice):
    s = alice.get(f"{alice.tasks_url()}/stats").json()
    assert s["total"] == 0 and s["completion_rate"] == 0 and s["by_assignee"] == [] and s["avg_cycle_days"] is None


def test_tags_endpoint(alice):
    alice.make_task(title="a", tags=["api", "bug"])
    alice.make_task(title="b", tags=["api"])
    assert alice.get(f"{alice.tasks_url()}/tags").json() == [
        {"tag": "api", "count": 2},
        {"tag": "bug", "count": 1},
    ]


def test_export_csv_neutralises_formulas(alice):
    alice.make_task(title='=HYPERLINK("http://evil")', tags=["x"], priority="high", assignee_id=alice.id)
    r = alice.get(f"{alice.tasks_url()}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("id,title,description,status,priority,assignee,created_by")
    assert "'=HYPERLINK" in lines[1] and alice.email in lines[1]
    assert not any(cell.startswith("=") for cell in lines[1].split(","))


def test_clear_completed(alice):
    keep = alice.make_task(title="keep")
    gone = alice.make_task(title="gone", status="done")
    alice.post(f"{alice.tasks_url()}/{gone['id']}/comments", {"body": "bye"})
    assert alice.delete(f"{alice.tasks_url()}/completed").json() == {"deleted": 1}
    assert [t["id"] for t in alice.list_tasks()] == [keep["id"]]
    assert alice.delete(f"{alice.tasks_url()}/completed").json() == {"deleted": 0}


def test_optimistic_concurrency(make_account):
    alice, people = team(make_account, {"mia": "member"})
    mia = people["mia"]
    t = alice.make_task(title="Shared")
    url = f"{alice.tasks_url()}/{t['id']}"

    # Both people open version 1; mia saves first.
    assert mia.patch(url, {"priority": "high", "expected_version": 1}).json()["version"] == 2
    stale = alice.patch(url, {"title": "Alice's edit", "expected_version": 1})
    assert stale.status_code == 409 and "changed this task" in stale.json()["detail"]
    assert alice.get(url).json()["title"] == "Shared"  # nothing was overwritten
    assert alice.patch(url, {"title": "Alice's edit", "expected_version": 2}).status_code == 200
    assert alice.patch(url, {"title": "No version check"}).status_code == 200  # the check is opt-in


def test_comments(make_account):
    alice, people = team(make_account, {"mia": "member", "vic": "viewer"})
    mia, vic = people["mia"], people["vic"]
    t = alice.make_task(title="Discuss")
    base = f"{alice.tasks_url()}/{t['id']}/comments"

    first = mia.post(base, {"body": "  Looks good  "})
    assert first.status_code == 201 and first.json()["body"] == "Looks good"
    assert first.json()["author"]["email"] == mia.email
    assert alice.post(base, {"body": "   "}).status_code == 422
    assert alice.post(base, {"body": "x" * 2001}).status_code == 422
    second = alice.post(base, {"body": "Thanks"}).json()

    assert [c["body"] for c in vic.get(base).json()] == ["Looks good", "Thanks"]  # viewers can read
    assert alice.get(f"{alice.tasks_url()}/{t['id']}").json()["comment_count"] == 2
    assert vic.post(base, {"body": "hi"}).status_code == 403

    assert mia.delete(f"{base}/{second['id']}").status_code == 403  # not hers
    assert alice.delete(f"{base}/{first.json()['id']}").status_code == 204  # admins can moderate
    assert mia.delete(f"{base}/{first.json()['id']}").status_code == 404
    assert alice.get(f"{alice.tasks_url()}/99999/comments").status_code == 404
