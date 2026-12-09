from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload

from ..audit import record
from ..database import get_db
from ..deps import get_current_user, require_role
from ..models import ROLE_RANK, Activity, Membership, Role, Task, User, Workspace
from ..schemas import (
    ActivityOut,
    MemberCreate,
    MemberOut,
    MemberUpdate,
    UserBrief,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _rank(role: str) -> int:
    return ROLE_RANK[role]


def _owner_count(db: Session, workspace_id: int) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.workspace_id == workspace_id, Membership.role == Role.owner.value)
    )


def _workspace_out(db: Session, workspace: Workspace, role: str) -> WorkspaceOut:
    count = db.scalar(select(func.count()).select_from(Membership).where(Membership.workspace_id == workspace.id))
    return WorkspaceOut(
        id=workspace.id, name=workspace.name, role=role, member_count=count, created_at=workspace.created_at
    )


def _member_out(m: Membership) -> MemberOut:
    return MemberOut(user_id=m.user_id, email=m.user.email, name=m.user.name, role=m.role, joined_at=m.created_at)


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    memberships = db.scalars(
        select(Membership)
        .where(Membership.user_id == user.id)
        .options(joinedload(Membership.workspace))
        .order_by(Membership.id)
    ).all()
    counts = dict(
        db.execute(
            select(Membership.workspace_id, func.count())
            .where(Membership.workspace_id.in_([m.workspace_id for m in memberships]))
            .group_by(Membership.workspace_id)
        ).all()
    )
    return [
        WorkspaceOut(
            id=m.workspace.id,
            name=m.workspace.name,
            role=m.role,
            member_count=counts.get(m.workspace_id, 1),
            created_at=m.workspace.created_at,
        )
        for m in memberships
    ]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(payload: WorkspaceCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    workspace = Workspace(name=payload.name, created_by_id=user.id)
    db.add(workspace)
    db.flush()
    db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.owner.value))
    record(db, workspace.id, user, "workspace.created", name=workspace.name)
    db.commit()
    return _workspace_out(db, workspace, Role.owner.value)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(workspace_id: int, m: Membership = Depends(require_role(Role.viewer)), db: Session = Depends(get_db)):
    return _workspace_out(db, m.workspace, m.role)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def rename_workspace(
    workspace_id: int,
    payload: WorkspaceUpdate,
    m: Membership = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if payload.name != m.workspace.name:
        record(db, workspace_id, user, "workspace.renamed", old=m.workspace.name, new=payload.name)
        m.workspace.name = payload.name
        db.commit()
    return _workspace_out(db, m.workspace, m.role)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(
    workspace_id: int, m: Membership = Depends(require_role(Role.owner)), db: Session = Depends(get_db)
):
    db.delete(m.workspace)  # memberships, tasks, comments and the audit trail go with it
    db.commit()


# ---------------------------------------------------------------- members


@router.get("/{workspace_id}/members", response_model=list[MemberOut])
def list_members(workspace_id: int, _: Membership = Depends(require_role(Role.viewer)), db: Session = Depends(get_db)):
    members = db.scalars(
        select(Membership)
        .where(Membership.workspace_id == workspace_id)
        .options(joinedload(Membership.user))
        .order_by(Membership.id)
    ).all()
    return [_member_out(m) for m in members]


@router.post("/{workspace_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
def add_member(
    workspace_id: int,
    payload: MemberCreate,
    caller: Membership = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if _rank(payload.role.value) > _rank(caller.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't give someone a higher role than your own.")
    target = db.scalar(select(User).where(User.email == payload.email.lower()))
    if target is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "No account uses that email. Ask them to create an account first."
        )
    if db.scalar(select(Membership).where(Membership.workspace_id == workspace_id, Membership.user_id == target.id)):
        raise HTTPException(status.HTTP_409_CONFLICT, "That person is already in this workspace.")
    membership = Membership(workspace_id=workspace_id, user_id=target.id, role=payload.role.value)
    db.add(membership)
    record(db, workspace_id, user, "member.added", email=target.email, role=payload.role.value)
    db.commit()
    db.refresh(membership)
    return _member_out(membership)


def _get_member(db: Session, workspace_id: int, user_id: int) -> Membership:
    target = db.scalar(
        select(Membership)
        .where(Membership.workspace_id == workspace_id, Membership.user_id == user_id)
        .options(joinedload(Membership.user))
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That person isn't in this workspace.")
    return target


@router.patch("/{workspace_id}/members/{user_id}", response_model=MemberOut)
def change_role(
    workspace_id: int,
    user_id: int,
    payload: MemberUpdate,
    caller: Membership = Depends(require_role(Role.admin)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    target = _get_member(db, workspace_id, user_id)
    new_role = payload.role.value
    if _rank(target.role) > _rank(caller.role) or _rank(new_role) > _rank(caller.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't change roles above your own.")
    if target.role == Role.owner.value and new_role != Role.owner.value and _owner_count(db, workspace_id) <= 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "A workspace needs at least one owner. Make someone else an owner first.",
        )
    if target.role != new_role:
        record(db, workspace_id, user, "member.role_changed", email=target.user.email, old=target.role, new=new_role)
        target.role = new_role
        db.commit()
    return _member_out(target)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    workspace_id: int,
    user_id: int,
    caller: Membership = Depends(require_role(Role.viewer)),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    leaving = user_id == user.id
    if not leaving and _rank(caller.role) < _rank(Role.admin.value):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You need the admin role or higher to do this.")
    target = _get_member(db, workspace_id, user_id)
    if not leaving and _rank(target.role) > _rank(caller.role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You can't remove someone with a higher role than yours.")
    if target.role == Role.owner.value and _owner_count(db, workspace_id) <= 1:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "A workspace needs at least one owner. Make someone else an owner first, or delete the workspace.",
        )
    # Their open work goes back to the pool instead of staying assigned to someone who can't see it.
    db.execute(
        update(Task).where(Task.workspace_id == workspace_id, Task.assignee_id == user_id).values(assignee_id=None)
    )
    record(db, workspace_id, user, "member.left" if leaving else "member.removed", email=target.user.email)
    db.delete(target)
    db.commit()


# --------------------------------------------------------------- activity


@router.get("/{workspace_id}/activity", response_model=list[ActivityOut])
def list_activity(
    workspace_id: int,
    task_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: Membership = Depends(require_role(Role.viewer)),
    db: Session = Depends(get_db),
):
    stmt = select(Activity).where(Activity.workspace_id == workspace_id).options(joinedload(Activity.actor))
    if task_id is not None:
        stmt = stmt.where(Activity.task_id == task_id)
    rows = db.scalars(stmt.order_by(Activity.id.desc()).limit(limit).offset(offset)).all()
    return [
        ActivityOut(
            id=a.id,
            action=a.action,
            actor=UserBrief.model_validate(a.actor) if a.actor else None,
            task_id=a.task_id,
            detail=a.detail,
            created_at=a.created_at,
        )
        for a in rows
    ]
