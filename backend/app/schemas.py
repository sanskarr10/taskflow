from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, PlainSerializer, field_validator

from .models import Priority, Role, TaskStatus

# Timestamps are stored as naive UTC; the trailing "Z" tells browsers how to read them.
UTCDateTime = Annotated[datetime, PlainSerializer(lambda d: d.isoformat() + "Z", return_type=str, when_used="json")]


def clean_tags(values: list[str] | None) -> list[str]:
    """Lower-case, trim, de-duplicate and validate a list of tags."""
    cleaned: list[str] = []
    for raw in values or []:
        tag = raw.strip().lower()
        if not tag:
            continue
        if len(tag) > 24:
            raise ValueError("Each tag can be at most 24 characters")
        if tag not in cleaned:
            cleaned.append(tag)
    if len(cleaned) > 8:
        raise ValueError("Use at most 8 tags per task")
    return cleaned


def _strip_required(v: str | None) -> str | None:
    if v is None:
        return v
    v = v.strip()
    if not v:
        raise ValueError("This field can't be empty")
    return v


# ------------------------------------------------------------------ users


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    name: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def blank_name_is_none(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=100)

    @field_validator("name")
    @classmethod
    def blank_name_is_none(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    name: str | None = None


class UserOut(UserBrief):
    pass


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ------------------------------------------------------------- workspaces


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    _strip = field_validator("name")(_strip_required)


class WorkspaceUpdate(WorkspaceCreate):
    pass


class WorkspaceOut(BaseModel):
    id: int
    name: str
    role: Role
    member_count: int
    created_at: UTCDateTime


class MemberOut(BaseModel):
    user_id: int
    email: EmailStr
    name: str | None
    role: Role
    joined_at: UTCDateTime


class MemberCreate(BaseModel):
    email: EmailStr
    role: Role = Role.member


class MemberUpdate(BaseModel):
    role: Role


class ActivityOut(BaseModel):
    id: int
    action: str
    actor: UserBrief | None
    task_id: int | None
    detail: dict | None
    created_at: UTCDateTime


# ------------------------------------------------------------------ tasks


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus = TaskStatus.todo
    priority: Priority = Priority.medium
    due_date: date | None = None
    tags: list[str] = Field(default_factory=list)
    assignee_id: int | None = None

    _strip_title = field_validator("title")(_strip_required)

    @field_validator("tags")
    @classmethod
    def normalise_tags(cls, v: list[str]) -> list[str]:
        return clean_tags(v)


class TaskUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus | None = None
    priority: Priority | None = None
    due_date: date | None = None
    tags: list[str] | None = None
    assignee_id: int | None = None
    # If set, the update is rejected with 409 when someone else changed the task in the meantime.
    expected_version: int | None = None

    _strip_title = field_validator("title")(_strip_required)

    @field_validator("tags")
    @classmethod
    def normalise_tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else clean_tags(v)


class TaskOut(BaseModel):
    id: int
    workspace_id: int
    title: str
    description: str | None
    status: TaskStatus
    priority: Priority
    due_date: date | None
    tags: list[str]
    assignee: UserBrief | None
    created_by: UserBrief | None
    version: int
    comment_count: int
    completed_at: UTCDateTime | None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)

    _strip = field_validator("body")(_strip_required)


class CommentOut(BaseModel):
    id: int
    body: str
    author: UserBrief | None
    created_at: UTCDateTime


class AssigneeLoad(BaseModel):
    user_id: int | None
    email: str | None
    name: str | None
    open: int
    done: int


class DayCount(BaseModel):
    date: date
    created: int
    completed: int


class TaskStats(BaseModel):
    total: int
    by_status: dict[str, int]
    open_by_priority: dict[str, int]
    overdue: int
    due_today: int
    due_soon: int
    completion_rate: int
    unassigned_open: int
    by_assignee: list[AssigneeLoad]
    throughput: list[DayCount]
    avg_cycle_days: float | None


class TagCount(BaseModel):
    tag: str
    count: int
