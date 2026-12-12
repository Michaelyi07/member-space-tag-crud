"""Tag CRUD service: create / update (with subtree reparent) / delete.

AC mapping (order原文 verbatim):
  1. 修改上级后本标签及其子标签的 path 都被更新 -> update_tag subtree rewrite
  2. 删除已生效过的标签返回 409                -> delete_tag ever-activated guard
  3. 非授权角色调用写接口返回 403              -> iam.require_write_role (app layer)

Every mutation writes taxonomy_tag_history through the audit SDK stub.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import sqlalchemy as sa

from . import audit_sdk
from .errors import Conflict, NotFound, Validation
from .models import TaxonomyDict, TaxonomyTag, TaxonomyTagHistory


def _snapshot(tag: TaxonomyTag) -> dict:
    return {
        "code": tag.code,
        "name": tag.name,
        "definition": tag.definition,
        "aliases": tag.aliases,
        "parent_id": str(tag.parent_id) if tag.parent_id else None,
        "sort_order": tag.sort_order,
        "status": tag.status,
        "path": tag.path,
        "level": tag.level,
    }


def _get_live(session: Session, tag_id: uuid.UUID) -> TaxonomyTag:
    tag = session.get(TaxonomyTag, tag_id)
    if tag is None or tag.deleted_at is not None:
        raise NotFound("tag not found", "tag_not_found")
    return tag


def _resolve_dict(session: Session, dict_code: str) -> TaxonomyDict:
    d = session.execute(
        select(TaxonomyDict).where(TaxonomyDict.code == dict_code, TaxonomyDict.deleted_at.is_(None))
    ).scalar_one_or_none()
    if d is None:
        raise NotFound(f"dictionary '{dict_code}' not found", "dict_not_found")
    return d


def create_tag(session: Session, dict_code: str, payload: dict, user: dict) -> TaxonomyTag:
    """POST /api/taxonomy/dicts/{dict}/tags — new tags start as draft."""
    d = _resolve_dict(session, dict_code)

    parent = None
    if payload.get("parent_id") is not None:
        parent = session.get(TaxonomyTag, uuid.UUID(str(payload["parent_id"])))
        if parent is None or parent.deleted_at is not None or parent.dict_id != d.id:
            raise Validation("parent tag not found in this dictionary", "parent_not_found")

    dup = session.execute(
        select(TaxonomyTag).where(
            TaxonomyTag.dict_id == d.id,
            TaxonomyTag.code == payload["code"],
            TaxonomyTag.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise Conflict(
            f"tag code '{payload['code']}' already exists in this dictionary", "tag_code_exists"
        )

    level = 1 if parent is None else parent.level + 1
    if level > d.max_depth:
        raise Validation(
            f"hierarchy depth {level} exceeds dictionary max_depth {d.max_depth}", "max_depth"
        )
    path = "/" + payload["code"] + "/" if parent is None else f"{parent.path}{payload['code']}/"

    tag = TaxonomyTag(
        dict_id=d.id,
        code=payload["code"],
        name=payload["name"],
        parent_id=parent.id if parent else None,
        path=path,
        level=level,
        aliases=payload.get("aliases") or [],
        definition=payload.get("definition"),
        status="draft",  # order wording: 默认状态为 draft，需复核后生效
        sort_order=payload.get("sort_order", 0),
        org_id=user["org_id"],
        site_id=user["site_id"],
        created_by=user["user_id"],
    )
    session.add(tag)
    try:
        session.flush()
    except IntegrityError:
        # Concurrent duplicate code (the live partial-unique index) -> 409.
        session.rollback()
        raise Conflict(
            f"tag code '{payload['code']}' already exists in this dictionary",
            "tag_code_exists",
        )
    audit_sdk.record(
        session,
        tag_id=tag.id,
        change_type="create",
        old_state=None,
        new_state=_snapshot(tag),
        user_id=user["user_id"],
        org_id=user["org_id"],
        site_id=user["site_id"],
    )
    return tag


def update_tag(session: Session, tag_id: uuid.UUID, payload: dict, user: dict) -> TaxonomyTag:
    """PATCH /api/taxonomy/tags/{id} — name/definition/aliases/sort_order/parent.

    Parent change recalculates path and level for the node AND every live
    descendant inside one transaction (subtree prefix rewrite, rows locked
    with FOR UPDATE to serialize concurrent moves).
    """
    tag = _get_live(session, tag_id)
    # Serialize concurrent mutations: lock the moved node before reading state.
    tag = session.execute(
        select(TaxonomyTag).where(TaxonomyTag.id == tag.id).with_for_update()
    ).scalar_one()
    old_state = _snapshot(tag)
    fields_changed = []

    for field in ("name", "definition", "aliases", "sort_order"):
        if payload.get(field) is not None:
            if getattr(tag, field) != payload[field]:
                setattr(tag, field, payload[field])
                fields_changed.append(field)

    if "parent_id" in payload and payload["parent_id"] != tag.parent_id:
        raw_parent = payload["parent_id"]
        parent = None
        if raw_parent is not None:
            parent_id = uuid.UUID(str(raw_parent))
            if parent_id == tag.id:
                raise Validation("a tag cannot be its own parent", "self_parent")
            parent = session.execute(
                select(TaxonomyTag)
                .where(TaxonomyTag.id == parent_id)
                .with_for_update()
            ).scalar_one_or_none()
            if parent is None or parent.deleted_at is not None or parent.dict_id != tag.dict_id:
                raise Validation("parent tag not found in this dictionary", "parent_not_found")
            # Cycle guard: the new parent must not be inside the moved subtree
            # (its path starts with the moved node's path).
            if parent.path.startswith(tag.path):
                raise Validation(
                    "cannot reparent a tag under one of its own descendants", "cycle"
                )

        d = session.get(TaxonomyDict, tag.dict_id)
        new_level = 1 if parent is None else parent.level + 1
        if new_level > d.max_depth:
            raise Validation(
                f"hierarchy depth {new_level} exceeds dictionary max_depth {d.max_depth}",
                "max_depth",
            )

        old_prefix, old_level = tag.path, tag.level
        tag.parent_id = parent.id if parent is not None else None
        tag.path = (
            (parent.path + tag.code + "/") if parent is not None else "/" + tag.code + "/"
        )
        tag.level = new_level

        # Subtree rewrite: every live descendant carries path = old_path + suffix.
        # Locked rows serialize concurrent reparenting so the 409/422 guards hold.
        descendants = session.execute(
            select(TaxonomyTag)
            .where(
                TaxonomyTag.dict_id == tag.dict_id,
                TaxonomyTag.deleted_at.is_(None),
                TaxonomyTag.path.startswith(old_prefix),
                TaxonomyTag.id != tag.id,
            )
            .with_for_update()
        ).scalars().all()
        delta_level = new_level - old_level
        for child in descendants:
            child.path = tag.path + child.path[len(old_prefix):]
            child.level = child.level + delta_level

        fields_changed.append("parent_id")

    if not fields_changed:
        raise Validation("no mutable fields in request", "empty_update")

    session.flush()
    audit_sdk.record(
        session,
        tag_id=tag.id,
        change_type="update",
        old_state=old_state,
        new_state=_snapshot(tag),
        user_id=user["user_id"],
        org_id=user["org_id"],
        site_id=user["site_id"],
    )
    return tag


def _ever_activated(session: Session, tag: TaxonomyTag) -> bool:
    """A tag has 'taken effect' if it is active now OR its append-only history
    shows any state transition touching the active status — evidence-based, not
    tied to one writer's change_type vocabulary:
      - the review-flow sibling (S2-TAX-003) writes change_type='proposal_create'
        with new_state={'status': 'active'} when an approval creates/activates;
      - other writers may use 'activate'.
    Both are covered by scanning old_state/new_state for status='active'."""
    if tag.status == "active":
        return True
    row = session.execute(
        select(TaxonomyTagHistory)
        .where(
            TaxonomyTagHistory.tag_id == tag.id,
            sa.or_(
                TaxonomyTagHistory.change_type == "activate",
                TaxonomyTagHistory.new_state.op("->>")("status") == "active",
                TaxonomyTagHistory.old_state.op("->>")("status") == "active",
            ),
        )
        .limit(1)
    ).scalar_one_or_none()
    return row is not None


def delete_tag(session: Session, tag_id: uuid.UUID, user: dict) -> TaxonomyTag:
    """DELETE /api/taxonomy/tags/{id} — only drafts that were never activated.

    Order wording: DELETE 只允许删除从未生效过的草稿标签. Only status='draft'
    tags qualify (pending_review is in review, not a draft); tags that ever
    took effect are refused with 409 Conflict. Draft tags with live children
    are also refused (their children would be orphaned from the path tree).
    """
    tag = _get_live(session, tag_id)
    if _ever_activated(session, tag):
        raise Conflict(
            "tags that have ever taken effect cannot be deleted "
            "(order rule: DELETE 只允许删除从未生效过的草稿标签)",
            "tag_ever_activated",
        )
    if tag.status != "draft":
        raise Conflict(
            "only draft tags can be deleted (order rule: DELETE 只允许删除从未生效过的草稿标签)",
            "tag_not_draft",
        )
    child = session.execute(
        select(TaxonomyTag)
        .where(TaxonomyTag.parent_id == tag.id, TaxonomyTag.deleted_at.is_(None))
        .limit(1)
    ).scalar_one_or_none()
    if child is not None:
        raise Validation("tag has live child tags; delete or move them first", "has_children")

    tag.deleted_at = datetime.now(timezone.utc)
    audit_sdk.record(
        session,
        tag_id=tag.id,
        change_type="delete",
        old_state=_snapshot(tag),
        new_state=None,
        user_id=user["user_id"],
        org_id=user["org_id"],
        site_id=user["site_id"],
    )
    return tag
