from conftest import team

from app.models import Comment


def members_url(a, wid=None):
    return f"/api/workspaces/{wid or a.workspace_id}/members"


def test_create_rename_and_list(alice):
    created = alice.post("/api/workspaces", {"name": "  Platform  "})
    assert created.status_code == 201 and created.json()["name"] == "Platform" and created.json()["role"] == "owner"
    wid = created.json()["id"]
    assert [w["name"] for w in alice.get("/api/workspaces").json()] == ["Alice's workspace", "Platform"]
    assert alice.patch(f"/api/workspaces/{wid}", {"name": "Platform team"}).json()["name"] == "Platform team"
    assert alice.post("/api/workspaces", {"name": "   "}).status_code == 422


def test_non_members_cannot_see_a_workspace(make_account):
    alice, stranger = make_account("alice@example.com"), make_account("eve@example.com")
    task = alice.make_task(title="secret")
    base = f"/api/workspaces/{alice.workspace_id}"
    for path in ("", "/members", "/activity", "/tasks", f"/tasks/{task['id']}", "/tasks/stats", "/tasks/tags"):
        assert stranger.get(base + path).status_code == 404, path
    assert stranger.post(f"{base}/tasks", {"title": "x"}).status_code == 404
    assert stranger.delete(base).status_code == 404


def test_workspaces_are_isolated_from_each_other(alice):
    other = alice.post("/api/workspaces", {"name": "Other"}).json()["id"]
    task = alice.make_task(title="in personal")
    # Same user, different workspace: the task id doesn't resolve there.
    assert alice.get(f"{alice.tasks_url(other)}/{task['id']}").status_code == 404
    assert alice.list_tasks(wid=other) == []
    assert [t["title"] for t in alice.list_tasks()] == ["in personal"]


def test_role_permissions(make_account):
    alice, people = team(make_account, {"admin": "admin", "mia": "member", "vic": "viewer"})
    admin, mia, vic = people["admin"], people["mia"], people["vic"]
    wid = alice.workspace_id
    task = mia.make_task(wid, title="mia's task")
    tid = task["id"]

    # viewer: read only
    assert vic.get(alice.tasks_url()).status_code == 200
    assert vic.post(alice.tasks_url(), {"title": "no"}).status_code == 403
    assert vic.patch(f"{alice.tasks_url()}/{tid}", {"title": "no"}).status_code == 403
    assert vic.post(f"{alice.tasks_url()}/{tid}/comments", {"body": "no"}).status_code == 403

    # member: create/edit/comment, but not admin actions
    assert mia.patch(f"{alice.tasks_url()}/{tid}", {"priority": "high"}).status_code == 200
    assert mia.post(f"{alice.tasks_url()}/{tid}/comments", {"body": "ok"}).status_code == 201
    assert mia.get(f"{alice.tasks_url()}/export.csv").status_code == 403
    assert mia.delete(f"{alice.tasks_url()}/completed").status_code == 403
    assert mia.patch(f"/api/workspaces/{wid}", {"name": "x"}).status_code == 403
    assert mia.post(members_url(alice), {"email": "x@example.com"}).status_code == 403

    # admin: manage the workspace but can't delete it
    assert admin.get(f"{alice.tasks_url()}/export.csv").status_code == 200
    assert admin.patch(f"/api/workspaces/{wid}", {"name": "Renamed"}).status_code == 200
    assert admin.delete(f"/api/workspaces/{wid}").status_code == 403
    assert alice.delete(f"/api/workspaces/{wid}").status_code == 204


def test_task_deletion_rights(make_account):
    alice, people = team(make_account, {"mia": "member", "max": "member"})
    mia, max_ = people["mia"], people["max"]
    task = mia.make_task(alice.workspace_id, title="mia's")
    url = f"{alice.tasks_url()}/{task['id']}"
    assert max_.delete(url).status_code == 403  # another member can't delete it
    assert mia.delete(url).status_code == 204  # its creator can
    other = mia.make_task(alice.workspace_id, title="again")
    assert alice.delete(f"{alice.tasks_url()}/{other['id']}").status_code == 204  # so can an admin or owner


def test_member_management_rules(make_account):
    alice, people = team(make_account, {"admin": "admin", "mia": "member"})
    admin, mia = people["admin"], people["mia"]
    newbie = make_account("newbie@example.com")

    assert admin.post(members_url(alice), {"email": newbie.email, "role": "owner"}).status_code == 403
    assert admin.post(members_url(alice), {"email": "ghost@example.com"}).status_code == 404
    added = admin.post(members_url(alice), {"email": newbie.email.upper(), "role": "viewer"})
    assert added.status_code == 201 and added.json()["role"] == "viewer"
    assert admin.post(members_url(alice), {"email": newbie.email}).status_code == 409

    assert admin.patch(f"{members_url(alice)}/{newbie.id}", {"role": "member"}).json()["role"] == "member"
    assert admin.patch(f"{members_url(alice)}/{mia.id}", {"role": "owner"}).status_code == 403
    assert (
        admin.patch(f"{members_url(alice)}/{alice.id}", {"role": "member"}).status_code == 403
    )  # can't touch the owner
    assert admin.delete(f"{members_url(alice)}/{alice.id}").status_code == 403
    assert mia.delete(f"{members_url(alice)}/{newbie.id}").status_code == 403  # members can't remove people
    assert admin.delete(f"{members_url(alice)}/{newbie.id}").status_code == 204
    assert admin.get(f"/api/workspaces/{alice.workspace_id}/members").status_code == 200
    assert newbie.get(f"/api/workspaces/{alice.workspace_id}").status_code == 404  # removed: no more access


def test_a_workspace_always_keeps_an_owner(make_account):
    alice, people = team(make_account, {"admin": "admin"})
    assert alice.patch(f"{members_url(alice)}/{alice.id}", {"role": "admin"}).status_code == 400
    assert alice.delete(f"{members_url(alice)}/{alice.id}").status_code == 400
    # After promoting a second owner, the first can step down or leave.
    assert alice.patch(f"{members_url(alice)}/{people['admin'].id}", {"role": "owner"}).status_code == 200
    assert alice.delete(f"{members_url(alice)}/{alice.id}").status_code == 204
    assert alice.get(f"/api/workspaces/{alice.workspace_id}").status_code == 404


def test_members_can_leave_and_their_tasks_become_unassigned(make_account):
    alice, people = team(make_account, {"mia": "member"})
    mia = people["mia"]
    task = alice.make_task(title="for mia", assignee_id=mia.id)
    assert task["assignee"]["email"] == mia.email
    assert mia.delete(f"{members_url(alice)}/{mia.id}").status_code == 204
    assert alice.get(f"{alice.tasks_url()}/{task['id']}").json()["assignee"] is None
    actions = [a["action"] for a in alice.get(f"/api/workspaces/{alice.workspace_id}/activity").json()]
    assert "member.left" in actions


def test_deleting_a_workspace_removes_everything_in_it(make_account, client, db):
    alice, people = team(make_account, {"mia": "member"})
    task = alice.make_task(title="doomed")
    alice.post(f"{alice.tasks_url()}/{task['id']}/comments", {"body": "bye"})
    assert alice.delete(f"/api/workspaces/{alice.workspace_id}").status_code == 204
    assert db.query(Comment).count() == 0
    assert people["mia"].get(f"/api/workspaces/{alice.workspace_id}").status_code == 404
    assert [w["name"] for w in people["mia"].get("/api/workspaces").json()] == ["Mia's workspace"]


def test_activity_feed(make_account):
    alice, people = team(make_account, {"mia": "member"})
    mia = people["mia"]
    task = mia.make_task(alice.workspace_id, title="Ship it", priority="low")
    url = f"{alice.tasks_url()}/{task['id']}"
    mia.patch(url, {"status": "in_progress", "priority": "high"})
    alice.post(f"{url}/comments", {"body": "nice"})
    alice.delete(url)

    feed = alice.get(f"/api/workspaces/{alice.workspace_id}/activity").json()
    assert [a["action"] for a in feed[:4]] == ["task.deleted", "comment.added", "task.updated", "task.created"]
    updated = feed[2]
    assert updated["actor"]["email"] == mia.email
    assert updated["detail"]["changes"] == {"status": ["todo", "in_progress"], "priority": ["low", "high"]}
    # History outlives the task, and can be filtered to a single task.
    per_task = alice.get(f"/api/workspaces/{alice.workspace_id}/activity?task_id={task['id']}").json()
    assert len(per_task) == 4 and all(a["task_id"] == task["id"] for a in per_task)
    assert len(alice.get(f"/api/workspaces/{alice.workspace_id}/activity?limit=2&offset=1").json()) == 2
