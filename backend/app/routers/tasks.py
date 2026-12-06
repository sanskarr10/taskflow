import csv
import io
from collections import Counter
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import case, delete, func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import get_current_user
from ..models import Priority, Task, TaskStatus, User, utcnow
from ..schemas import TagCount, TaskCreate, TaskOut, TaskStats, TaskUpdate

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

PRIORITY_RANK = case(
    (Task.priority == Priority.high.value, 3),
    (Task.priority == Priority.medium.value, 2),
    else_=1,
)

SORTS = {
    "created_desc": lambda: [Task.created_at.desc()],
    "created_asc": lambda: [Task.created_at.asc()],
    # Tasks without a due date go last.
    "due_asc": lambda: [Task.due_date.is_(None), Task.due_date.asc(), Task.created_at.desc()],
    "priority_desc": lambda: [PRIORITY_RANK.desc(), Task.created_at.desc()],
    "title_asc": lambda: [func.lower(Task.title).asc()],
}
SortKey = Literal["created_desc", "created_asc", "due_asc", "priority_desc", "title_asc"]


def _get_owned_task(db: Session, task_id: int, user: User) -> Task:
    task = db.get(Task, task_id)
    if task is None or task.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return task


def _set_status(task: Task, new_status: TaskStatus) -> None:
    """Change status and keep completed_at in step with it."""
    if new_status == TaskStatus.done and task.status != TaskStatus.done:
        task.completed_at = utcnow()
    elif new_status != TaskStatus.done:
        task.completed_at = None
    task.status = new_status


# NOTE: fixed paths (/stats, /tags, /export.csv, /completed) must be declared before /{task_id}.


@router.get("", response_model=list[TaskOut])
def list_tasks(
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    priority: Priority | None = None,
    q: str | None = Query(default=None, max_length=100, description="Search title and description"),
    overdue: bool = False,
    today: date | None = Query(default=None, description="The client's local date, used for 'overdue'"),
    sort: SortKey = "created_desc",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(Task).where(Task.owner_id == user.id)
    if status_filter:
        stmt = stmt.where(Task.status == status_filter)
    if priority:
        stmt = stmt.where(Task.priority == priority.value)
    if overdue:
        stmt = stmt.where(Task.due_date < (today or date.today()), Task.status != TaskStatus.done)
    if q and q.strip():
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        stmt = stmt.where(Task.title.ilike(pattern, escape="\\") | Task.description.ilike(pattern, escape="\\"))
    stmt = stmt.order_by(*SORTS[sort]()).limit(limit).offset(offset)
    return db.scalars(stmt).all()


@router.get("/stats", response_model=TaskStats)
def task_stats(
    today: date | None = Query(default=None, description="The client's local date"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    today = today or date.today()
    rows = db.execute(select(Task.status, Task.priority, Task.due_date).where(Task.owner_id == user.id)).all()

    by_status = {s.value: 0 for s in TaskStatus}
    open_by_priority = {p.value: 0 for p in Priority}
    overdue = due_today = due_soon = 0
    for task_status, priority, due in rows:
        by_status[task_status.value] += 1
        if task_status == TaskStatus.done:
            continue
        open_by_priority[priority] = open_by_priority.get(priority, 0) + 1
        if due is None:
            continue
        if due < today:
            overdue += 1
        elif due == today:
            due_today += 1
        elif due <= today + timedelta(days=7):
            due_soon += 1

    total = len(rows)
    return TaskStats(
        total=total,
        by_status=by_status,
        open_by_priority=open_by_priority,
        overdue=overdue,
        due_today=due_today,
        due_soon=due_soon,
        completion_rate=round(by_status["done"] / total * 100) if total else 0,
    )


@router.get("/tags", response_model=list[TagCount])
def list_tags(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    counter: Counter[str] = Counter()
    for (tags,) in db.execute(select(Task.tags).where(Task.owner_id == user.id)):
        counter.update(tags or [])
    return [TagCount(tag=t, count=c) for t, c in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


def _csv_safe(value: str) -> str:
    """Stop spreadsheet apps from running a cell that starts with a formula character."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@router.get("/export.csv")
def export_csv(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    tasks = db.scalars(select(Task).where(Task.owner_id == user.id).order_by(Task.id)).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "title", "description", "status", "priority", "due_date", "tags", "created_at", "completed_at"])
    for t in tasks:
        writer.writerow(
            [
                t.id,
                _csv_safe(t.title),
                _csv_safe(t.description or ""),
                t.status.value,
                t.priority,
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
def clear_completed(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    result = db.execute(delete(Task).where(Task.owner_id == user.id, Task.status == TaskStatus.done))
    db.commit()
    return {"deleted": result.rowcount}


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    data = payload.model_dump()
    task = Task(
        title=data["title"],
        description=(data["description"] or "").strip() or None,
        priority=payload.priority.value,
        due_date=payload.due_date,
        tags=payload.tags,
        owner_id=user.id,
    )
    _set_status(task, payload.status)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _get_owned_task(db, task_id, user)


@router.patch("/{task_id}", response_model=TaskOut)
def update_task(
    task_id: int,
    payload: TaskUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    task = _get_owned_task(db, task_id, user)
    changes = payload.model_dump(exclude_unset=True)

    # title/status/priority/tags can't be cleared; description and due_date can (send null).
    if changes.get("title") is not None:
        task.title = changes["title"]
    if "description" in changes:
        task.description = (changes["description"] or "").strip() or None
    if changes.get("priority") is not None:
        task.priority = payload.priority.value
    if "due_date" in changes:
        task.due_date = changes["due_date"]
    if changes.get("tags") is not None:
        task.tags = changes["tags"]
    if changes.get("status") is not None:
        _set_status(task, payload.status)

    db.commit()
    db.refresh(task)
    return task


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = _get_owned_task(db, task_id, user)
    db.delete(task)
    db.commit()
