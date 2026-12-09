import csv
import io
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session, joinedload

from ..audit import record
from ..database import get_db
from ..deps import get_current_user, require_role
from ..metrics import TASKS_COMPLETED, TASKS_CREATED
from ..models import ROLE_RANK, Comment, Membership, Priority, Role, Task, TaskStatus, User, utcnow
from ..schemas import (
    AssigneeLoad,
    CommentCreate,
    CommentOut,
    DayCount,
    TagCount,
    TaskCreate,
    TaskOut,
    TaskStats,
    TaskUpdate,
    UserBrief,
)

router = APIRouter(prefix="/api/workspaces/{workspace_id}/tasks", tags=["tasks"])

PRIORITY_RANK = case(
    (Task.priority == Priority.high.value, 3),
    (Task.priority == Priority.medium.value, 2),
    else_=1,
)

SORTS = {
    "created_desc": lambda: [Task.created_at.desc(), Task.id.desc()],
    "created_asc": lambda: [Task.created_at.asc(), Task.id.asc()],
    # Tasks without a due date go last.
    "due_asc": lambda: [Task.due_date.is_(None), Task.due_date.asc(), Task.created_at.desc()],
    "priority_desc": lambda: [PRIORITY_RANK.desc(), Task.created_at.desc()],
    "title_asc": lambda: [func.lower(Task.title).asc()],
}
SortKey = Literal["created_desc", "created_asc", "due_asc", "priority_desc", "title_asc"]


# ---------------------------------------------------------------- helpers


def _load_task(db: Session, workspace_id: int, task_id: int) -> Task:
    task = db.scalar(
        select(Task)
        .where(Task.id == task_id, Task.workspace_id == workspace_id)
        .options(joinedload(Task.assignee), joinedload(Task.creator))
    )
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return task


def _serialize(db: Session, tasks: list[Task]) -> list[TaskOut]:
    counts = {}
    if tasks:
        counts = dict(
            db.execute(
                select(Comment.task_id, func.count())
                .where(Comment.task_id.in_([t.id for t in tasks]))
                .group_by(Comment.task_id)
            ).all()
        )
    return [
        TaskOut(
            id=t.id,
            workspace_id=t.workspace_id,
            title=t.title,
            description=t.description,
            status=t.status,
            priority=t.priority,
            due_date=t.due_date,
            tags=t.tags or [],
            assignee=UserBrief.model_validate(t.assignee) if t.assignee else None,
            created_by=UserBrief.model_validate(t.creator) if t.creator else None,
            version=t.version,
            comment_count=counts.get(t.id, 0),
            completed_at=t.completed_at,
            created_at=t.created_at,
            updated_at=t.updated_at,
        )
        for t in tasks
    ]


def _check_assignee(db: Session, workspace_id: int, assignee_id: int | None) -> User | None:
    if assignee_id is None:
        return None
    member = db.scalar(
        select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == assignee_id)
    )
    if member is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The assignee must be a member of this workspace.")
    return db.get(User, assignee_id)


def _set_status(task: Task, new_status: TaskStatus) -> None:
    """Change status and keep completed_at in step with it."""
    if new_status == TaskStatus.done and task.status != TaskStatus.done:
        task.completed_at = utcnow()
        TASKS_COMPLETED.inc()
    elif new_status != TaskStatus.done:
        task.completed_at = None
    task.status = new_status


def _who(user: User | None) -> str | None:
    return user.email if user else None


# NOTE: fixed paths (/stats, /tags, /export.csv, /completed) must be declared before /{task_id}.


@router.get("", response_model=list[TaskOut])
def list_tasks(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    priority: Priority | None = None,
    assignee: str | None = Query(default=None, description="'me', 'unassigned' or a user id"),
    q: str | None = Query(default=None, max_length=100, description="Search title and description"),
    overdue: bool = False,
    today: date | None = Query(default=None, description="The client's local date, used for 'overdue'"),
    sort: SortKey = "created_desc",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    m: Membership = Depends(require_role(Role.viewer)),
    db: Session = Depends(get_db),
):
    stmt = select(Task).where(Task.workspace_id == m.workspace_id)
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    if priority:
        stmt = stmt.where(Task.priority == priority.value)
    if assignee == "me":
        stmt = stmt.where(Task.assignee_id == m.user_id)
    elif assignee == "unassigned":
        stmt = stmt.where(Task.assignee_id.is_(None))
    elif assignee:
        if not assignee.isdigit():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "assignee must be 'me', 'unassigned' or a user id"
            )
        stmt = stmt.where(Task.assignee_id == int(assignee))
    if overdue:
        stmt = stmt.where(Task.due_date < (today or date.today()), Task.status != TaskStatus.done)
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(Task.title.ilike(pattern, escape="\\") | Task.description.ilike(pattern, escape="\\"))
    stmt = stmt.options(joinedload(Task.assignee), joinedload(Task.creator))
    stmt = stmt.order_by(*SORTS[sort]()).limit(limit).offset(offset)
    return _serialize(db, db.scalars(stmt).all())


@router.get("/stats", response_model=TaskStats)
def task_stats(
    today: date | None = Query(default=None, description="The client's local date"),
    m: Membership = Depends(require_role(Role.viewer)),
    db: Session = Depends(get_db),
):
    today = today or date.today()
    rows = db.execute(
        select(
            Task.status,
            Task.priority,
            Task.due_date,
            Task.assignee_id,
            Task.created_at,
            Task.completed_at,
        ).where(Task.workspace_id == m.workspace_id)
    ).all()

    by_status = {s.value: 0 for s in TaskStatus}
    open_by_priority = {p.value: 0 for p in Priority}
    overdue = due_today = due_soon = unassigned_open = 0
    load: dict[int | None, list[int]] = defaultdict(lambda: [0, 0])  # assignee -> [open, done]

    # Charts use a 14-day window ending on the client's "today". Timestamps are stored in UTC, so a day
    # boundary can differ from the viewer's local midnight by a few hours.
    days = [today - timedelta(days=i) for i in range(13, -1, -1)]
    created_per_day: Counter[date] = Counter()
    completed_per_day: Counter[date] = Counter()
    cycle_days: list[float] = []
    cycle_window_start = today - timedelta(days=30)

    for task_status, priority, due, assignee_id, created_at, completed_at in rows:
        by_status[task_status.value] += 1
        created_per_day[created_at.date()] += 1
        is_done = task_status == TaskStatus.done
        load[assignee_id][1 if is_done else 0] += 1
        if is_done:
            if completed_at:
                completed_per_day[completed_at.date()] += 1
                if completed_at.date() >= cycle_window_start:
                    cycle_days.append((completed_at - created_at).total_seconds() / 86400)
            continue
        open_by_priority[priority] = open_by_priority.get(priority, 0) + 1
        if assignee_id is None:
            unassigned_open += 1
        if due is None:
            continue
        if due < today:
            overdue += 1
        elif due == today:
            due_today += 1
        elif due <= today + timedelta(days=7):
            due_soon += 1

    people = {
        u.id: u for u in db.scalars(select(User).where(User.id.in_([uid for uid in load if uid is not None]))).all()
    }
    by_assignee = [
        AssigneeLoad(
            user_id=uid,
            email=people[uid].email if uid in people else None,
            name=people[uid].name if uid in people else None,
            open=counts[0],
            done=counts[1],
        )
        for uid, counts in sorted(load.items(), key=lambda kv: (-kv[1][0], kv[0] is None, kv[0] or 0))
    ]

    total = len(rows)
    return TaskStats(
        total=total,
        by_status=by_status,
        open_by_priority=open_by_priority,
        overdue=overdue,
        due_today=due_today,
        due_soon=due_soon,
        completion_rate=round(by_status["done"] / total * 100) if total else 0,
        unassigned_open=unassigned_open,
        by_assignee=by_assignee,
        throughput=[DayCount(date=d, created=created_per_day[d], completed=completed_per_day[d]) for d in days],
        avg_cycle_days=round(sum(cycle_days) / len(cycle_days), 1) if cycle_days else None,
    )


@router.get("/tags", response_model=list[TagCount])
def list_tags(m: Membership = Depends(require_role(Role.viewer)), db: Session = Depends(get_db)):
    counter: Counter[str] = Counter()
    for (tags,) in db.execute(select(Task.tags).where(Task.workspace_id == m.workspace_id)):
        counter.update(tags or [])
    return [TagCount(tag=t, count=c) for t, c in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


def _csv_safe(value: str) -> str:
    """Stop spreadsheet apps from running a cell that starts with a formula character."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@router.get("/export.csv")
def export_csv(m: Membership = Depends(require_role(Role.admin)), db: Session = Depends(get_db)):
    tasks = db.scalars(
        select(Task)
        .where(Task.workspace_id == m.workspace_id)
        .options(joinedload(Task.assignee), joinedload(Task.creator))
        .order_by(Task.id)
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id", "title", "description", "status", "priority", "assignee", "created_by",
            "due_date", "tags", "created_at", "completed_at",
        ]
    )  # fmt: skip
    for t in tasks:
        writer.writerow(
            [
                t.id,
                _csv_safe(t.title),
                _csv_safe(t.description or ""),
                t.status.value,
                t.priority,
                _who(t.assignee) or "",
                _who(t.creator) or "",
                t.due_date.isoformat() if t.due_date else "",
                _csv_safe("; ".join(t.tags or [])),
                t.created_at.isoformat(),
                t.completed_at.isoformat() if t.completed_at else "",
            ]
        )
    return Response(
        buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="taskflow-tasks.csv"'},
    )


@router.delete("/completed")
def clear_completed(
    m: Membership = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    done_ids = db.scalars(
        select(Task.id).where(Task.workspace_id == m.workspace_id, Task.status == TaskStatus.done)
    ).all()
    if done_ids:
        db.execute(delete(Comment).where(Comment.task_id.in_(done_ids)))
        db.execute(delete(Task).where(Task.id.in_(done_ids)))
        record(db, m.workspace_id, user, "tasks.cleared", count=len(done_ids))
        db.commit()
    return {"deleted": len(done_ids)}


# ------------------------------------------------------------------ CRUD


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    m: Membership = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    assignee = _check_assignee(db, m.workspace_id, payload.assignee_id)
    task = Task(
        title=payload.title,
        description=(payload.description or "").strip() or None,
        priority=payload.priority.value,
        due_date=payload.due_date,
        tags=payload.tags,
        owner_id=user.id,
        workspace_id=m.workspace_id,
        assignee_id=assignee.id if assignee else None,
    )
    _set_status(task, payload.status)
    db.add(task)
    db.flush()
    record(db, m.workspace_id, user, "task.created", task_id=task.id, title=task.title)
    db.commit()
    TASKS_CREATED.inc()
    return _serialize(db, [_load_task(db, m.workspace_id, task.id)])[0]


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: int, m: Membership = Depends(require_role(Role.viewer)), db: Session = Depends(get_db)):
    return _serialize(db, [_load_task(db, m.workspace_id, task_id)])[0]


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    m: Membership = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = _load_task(db, m.workspace_id, task_id)
    if payload.expected_version is not None and payload.expected_version != task.version:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Someone else changed this task while you were editing. Reload it and try again.",
        )
    sent = payload.model_dump(exclude_unset=True)
    old_title = task.title
    changes: dict[str, list] = {}

    # title/status/priority/tags can't be cleared; description, due_date and assignee can (send null).
    if sent.get("title") is not None and sent["title"] != task.title:
        changes["title"] = [task.title, sent["title"]]
        task.title = sent["title"]
    if "description" in sent:
        new_description = (sent["description"] or "").strip() or None
        if new_description != task.description:
            changes["description"] = []  # long text: record that it changed, not the text itself
            task.description = new_description
    if sent.get("priority") is not None and payload.priority.value != task.priority:
        changes["priority"] = [task.priority, payload.priority.value]
        task.priority = payload.priority.value
    if "due_date" in sent and sent["due_date"] != task.due_date:
        changes["due_date"] = [
            task.due_date.isoformat() if task.due_date else None,
            sent["due_date"].isoformat() if sent["due_date"] else None,
        ]
        task.due_date = sent["due_date"]
    if sent.get("tags") is not None and sent["tags"] != (task.tags or []):
        changes["tags"] = [task.tags or [], sent["tags"]]
        task.tags = sent["tags"]
    if "assignee_id" in sent and sent["assignee_id"] != task.assignee_id:
        new_assignee = _check_assignee(db, m.workspace_id, sent["assignee_id"])
        changes["assignee"] = [_who(task.assignee), _who(new_assignee)]
        task.assignee_id = new_assignee.id if new_assignee else None
        task.assignee = new_assignee
    if sent.get("status") is not None and payload.status != task.status:
        changes["status"] = [task.status.value, payload.status.value]
        _set_status(task, payload.status)

    if changes:
        task.version += 1
        record(
            db, m.workspace_id, user, "task.updated",
            task_id=task.id, title=task.title, old_title=old_title, changes=changes,
        )  # fmt: skip
        db.commit()
    return _serialize(db, [_load_task(db, m.workspace_id, task_id)])[0]


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    m: Membership = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = _load_task(db, m.workspace_id, task_id)
    if task.owner_id != user.id and ROLE_RANK[m.role] < ROLE_RANK[Role.admin.value]:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Only the person who created this task, or an admin, can delete it."
        )
    record(db, m.workspace_id, user, "task.deleted", task_id=task.id, title=task.title)
    db.delete(task)
    db.commit()


# --------------------------------------------------------------- comments


def _comment_out(c: Comment) -> CommentOut:
    return CommentOut(
        id=c.id,
        body=c.body,
        author=UserBrief.model_validate(c.author) if c.author else None,
        created_at=c.created_at,
    )


@router.get("/{task_id}/comments", response_model=list[CommentOut])
def list_comments(task_id: int, m: Membership = Depends(require_role(Role.viewer)), db: Session = Depends(get_db)):
    _load_task(db, m.workspace_id, task_id)
    comments = db.scalars(
        select(Comment).where(Comment.task_id == task_id).options(joinedload(Comment.author)).order_by(Comment.id)
    ).all()
    return [_comment_out(c) for c in comments]


@router.post("/{task_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def add_comment(
    task_id: int,
    payload: CommentCreate,
    m: Membership = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = _load_task(db, m.workspace_id, task_id)
    comment = Comment(task_id=task.id, author_id=user.id, body=payload.body)
    db.add(comment)
    record(db, m.workspace_id, user, "comment.added", task_id=task.id, title=task.title)
    db.commit()
    db.refresh(comment)
    return _comment_out(comment)


@router.delete("/{task_id}/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(
    task_id: int,
    comment_id: int,
    m: Membership = Depends(require_role(Role.member)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _load_task(db, m.workspace_id, task_id)
    comment = db.scalar(select(Comment).where(Comment.id == comment_id, Comment.task_id == task_id))
    if comment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comment not found")
    if comment.author_id != user.id and ROLE_RANK[m.role] < ROLE_RANK[Role.admin.value]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the author or an admin can delete a comment.")
    db.delete(comment)
    db.commit()
