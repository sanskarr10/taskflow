from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .models import Priority, TaskStatus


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


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    status: TaskStatus = TaskStatus.todo
    priority: Priority = Priority.medium
    due_date: date | None = None
    tags: list[str] = Field(default_factory=list)

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Title can't be empty")
        return v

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

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Title can't be empty")
        return v

    @field_validator("tags")
    @classmethod
    def normalise_tags(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else clean_tags(v)


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str | None
    status: TaskStatus
    priority: Priority
    due_date: date | None
    tags: list[str]
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @field_validator("tags", mode="before")
    @classmethod
    def none_to_empty(cls, v):
        return v or []


class TaskStats(BaseModel):
    total: int
    by_status: dict[str, int]
    open_by_priority: dict[str, int]
    overdue: int
    due_today: int
    due_soon: int
    completion_rate: int


class TagCount(BaseModel):
    tag: str
    count: int
