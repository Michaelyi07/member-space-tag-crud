"""FastAPI application: tag CRUD endpoints (Dictionary & Tag Center).

Endpoints (order原文 verbatim paths):
  POST   /api/taxonomy/dicts/{dict}/tags   create (status=draft, effective after review)
  PATCH  /api/taxonomy/tags/{id}           update name/definition/aliases/sort_order/parent
                                           (parent change recalculates path & level of the
                                            node and all descendants)
  DELETE /api/taxonomy/tags/{id}           only tags that were never activated (409 otherwise)

Error mapping: service-layer AppError subclasses carry their HTTP status (409
conflict / 422 validation / 404 missing); the boundary translates them to
HTTPException and rolls back the session. RBAC comes from the S2-IAM stub
(iam.py): write endpoints require the knowledge_admin or operations_supervisor
role; everything else gets 403.
"""
from __future__ import annotations

import uuid

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session

from . import service
from .db import get_session
from .errors import AppError
from .iam import get_current_user, require_write_role
from .schemas import TagCreate, TagDeleted, TagOut, TagUpdate

app = FastAPI(
    title="Dictionary & Tag Center: Tag CRUD",
    description=(
        "Create / update / delete endpoints for taxonomy tags. Identity comes "
        "from the S2-IAM stub (see README integration points); every mutation "
        "is written to taxonomy_tag_history through the audit SDK stub."
    ),
)


def _run(session: Session, fn, *args, **kwargs):
    """Run a service action: map AppError -> HTTP, rollback on any failure."""
    try:
        result = fn(session, *args, **kwargs)
        session.commit()
        return result
    except AppError as exc:
        session.rollback()
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        )


@app.post("/api/taxonomy/dicts/{dict_code}/tags", response_model=TagOut, status_code=201)
def create_tag(
    dict_code: str,
    payload: TagCreate,
    session: Session = Depends(get_session),
    user: dict = Depends(require_write_role),
):
    """Create a tag under a dictionary. New tags are status=draft and only take
    effect after review (the review flow itself is a separate ticket)."""
    return _run(session, service.create_tag, dict_code, payload.model_dump(), user)


@app.patch("/api/taxonomy/tags/{tag_id}", response_model=TagOut)
def update_tag(
    tag_id: uuid.UUID,
    payload: TagUpdate,
    session: Session = Depends(get_session),
    user: dict = Depends(require_write_role),
):
    """Update name / definition / aliases / sort_order / parent. Changing the
    parent recalculates path and level for this tag and every descendant."""
    return _run(
        session, service.update_tag, tag_id,
        payload.model_dump(exclude_unset=True),  # 只含客户端显式传入的字段：未传的 parent 不触发重挂
        user,
    )


@app.delete("/api/taxonomy/tags/{tag_id}", response_model=TagDeleted)
def delete_tag(
    tag_id: uuid.UUID,
    session: Session = Depends(get_session),
    user: dict = Depends(require_write_role),
):
    """Delete a tag. Only allowed for draft tags that were never activated;
    tags that ever took effect are refused with 409 Conflict."""
    tag = _run(session, service.delete_tag, tag_id, user)
    return TagDeleted(id=tag.id)
