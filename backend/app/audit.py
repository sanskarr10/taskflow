from sqlalchemy.orm import Session

from .models import Activity, User


def record(db: Session, workspace_id: int, actor: User | None, action: str, task_id: int | None = None, **detail):
    """Add an audit entry to the current transaction (committed together with the change itself)."""
    db.add(
        Activity(
            workspace_id=workspace_id,
            actor_id=actor.id if actor else None,
            task_id=task_id,
            action=action,
            detail=detail or None,
        )
    )
