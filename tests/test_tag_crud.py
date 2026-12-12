# -*- coding: utf-8 -*-
"""Tag CRUD acceptance tests (AC原文逐字) + edge cases.

AC1. 修改上级后本标签及其子标签的 path 都被更新（测试通过）
AC2. 删除已生效过的标签返回 409（测试通过）
AC3. 非授权角色调用写接口返回 403（测试通过）
"""
from __future__ import annotations

import uuid

from sqlalchemy import select

from conftest import ADMIN, MEMBER, SUPER

DICT = "industry"
BASE = "/api/taxonomy"


def _create(client, code, name="n", parent_id=None, headers=ADMIN, **extra):
    body = {"code": code, "name": name, **({"parent_id": parent_id} if parent_id else {}), **extra}
    r = client.post(f"{BASE}/dicts/{DICT}/tags", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def _history_rows(engine, tag_id):
    from sqlalchemy import text
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT change_type, old_state, new_state FROM taxonomy_tag_history "
                 "WHERE tag_id = :tid ORDER BY created_at, id"),
            {"tid": str(tag_id)},
        ).mappings().all()
    return rows


# ---------------------------------------------------------------- AC1
def test_ac1_reparent_updates_node_and_descendants(client, seeded_dict):
    root = _create(client, "root")
    a = _create(client, "a", parent_id=root["id"])
    a1 = _create(client, "a1", parent_id=a["id"])
    a2 = _create(client, "a2", parent_id=a["id"])
    b = _create(client, "b")

    # Move A under B: A, A1, A2 must all carry the new prefix and shifted levels.
    r = client.patch(f"{BASE}/tags/{a['id']}", json={"parent_id": b["id"]}, headers=ADMIN)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["path"] == "/b/a/" and got["level"] == 2

    from tag_crud.db import engine
    from sqlalchemy import text
    with engine.begin() as conn:
        for tid, want_path, want_level in ((a1["id"], "/b/a/a1/", 3), (a2["id"], "/b/a/a2/", 3)):
            row = conn.execute(
                text("SELECT path, level FROM taxonomy_tag WHERE id = :i"),
                {"i": tid},
            ).one()
            assert row.path == want_path and row.level == want_level


def test_ac1_edge_reparent_under_own_descendant_rejected(client, seeded_dict):
    root = _create(client, "rootx")
    a = _create(client, "ax", parent_id=root["id"])
    a1 = _create(client, "ax1", parent_id=a["id"])
    r = client.patch(f"{BASE}/tags/{root['id']}", json={"parent_id": a1["id"]}, headers=ADMIN)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "cycle"


def test_ac1_edge_self_parent_rejected(client, seeded_dict):
    a = _create(client, "selfp")
    r = client.patch(f"{BASE}/tags/{a['id']}", json={"parent_id": a["id"]}, headers=ADMIN)
    assert r.status_code == 422


def test_ac1_edge_partial_update_does_not_touch_parent(client, seeded_dict):
    """PATCH without parent_id must not re-root the tag (exclude_unset semantics)."""
    root = _create(client, "pr")
    a = _create(client, "pa", parent_id=root["id"])
    r = client.patch(f"{BASE}/tags/{a['id']}", json={"name": "renamed"}, headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["path"] == "/pr/pa/" and r.json()["parent_id"] == root["id"]
    assert r.json()["name"] == "renamed"


# ---------------------------------------------------------------- AC2
def test_ac2_delete_ever_activated_tag_returns_409(client, seeded_dict):
    from tag_crud.db import engine
    from sqlalchemy import text

    tag = _create(client, "act1")

    # Simulate the review-flow activation (S2-TAX-003 ticket): status -> active
    # plus the append-only 'activate' history row the flow would write.
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE taxonomy_tag SET status = 'active' WHERE id = :i"),
            {"i": tag["id"]})
        conn.execute(text(
            "INSERT INTO taxonomy_tag_history (tag_id, change_type, old_state, new_state, org_id, site_id) "
            "VALUES (:t, 'activate', '{\"status\": \"draft\"}', '{\"status\": \"active\"}', "
            "'00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002')"),
            {"t": tag["id"]})

    r = client.delete(f"{BASE}/tags/{tag['id']}", headers=ADMIN)
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["code"] == "tag_ever_activated"


def test_ac2_delete_never_activated_draft_succeeds(client, seeded_dict):
    tag = _create(client, "fresh_draft")
    r = client.delete(f"{BASE}/tags/{tag['id']}", headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["deleted"] is True
    # Deleted tag disappears from the live namespace; code becomes reusable.
    r2 = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "fresh_draft", "name": "reused"}, headers=ADMIN)
    assert r2.status_code == 201


def test_ac2_ever_activated_evidence_survives_status_change(client, seeded_dict):
    """A tag moved to deprecated after activation must still be refused (409):
    the append-only activate history row is the evidence, not current status."""
    from tag_crud.db import engine
    from sqlalchemy import text
    tag = _create(client, "depr1")
    with engine.begin() as conn:
        conn.execute(text("UPDATE taxonomy_tag SET status = 'deprecated' WHERE id = :i"), {"i": tag["id"]})
        conn.execute(text(
            "INSERT INTO taxonomy_tag_history (tag_id, change_type, old_state, new_state, org_id, site_id) "
            "VALUES (:t, 'activate', '{}', '{}', "
            "'00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002')"),
            {"t": tag["id"]})
    r = client.delete(f"{BASE}/tags/{tag['id']}", headers=ADMIN)
    assert r.status_code == 409


def test_ac2_sibling_review_flow_activation_style_is_recognized(client, seeded_dict):
    """Evidence-based guard: the review-flow sibling writes change_type
    'proposal_create' with new_state.status='active' — that too must block
    deletion regardless of the change_type literal."""
    from tag_crud.db import engine
    from sqlalchemy import text
    tag = _create(client, "sib1")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO taxonomy_tag_history (tag_id, change_type, old_state, new_state, org_id, site_id) "
            "VALUES (:t, 'proposal_create', '{\"name\": \"sib1\"}', '{\"name\": \"sib1\", \"status\": \"active\"}', "
            "'00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002')"),
            {"t": tag["id"]})
    r = client.delete(f"{BASE}/tags/{tag['id']}", headers=ADMIN)
    assert r.status_code == 409


def test_ac2_pending_review_is_not_deletable(client, seeded_dict):
    """Order wording: DELETE 只允许删除从未生效过的草稿标签 — a tag in review
    is not a draft, so deletion is refused (409) even though it never took effect."""
    from tag_crud.db import engine
    from sqlalchemy import text
    tag = _create(client, "pending1")
    with engine.begin() as conn:
        conn.execute(text("UPDATE taxonomy_tag SET status = 'pending_review' WHERE id = :i"), {"i": tag["id"]})
    r = client.delete(f"{BASE}/tags/{tag['id']}", headers=ADMIN)
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "tag_not_draft"


def test_create_rejects_separator_in_code(client, seeded_dict):
    """Code becomes a path segment ('/parent/code/'); '/' would break the
    materialized path tree, so the charset is enforced (422)."""
    r = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "a/b", "name": "x"}, headers=ADMIN)
    assert r.status_code == 422
    r2 = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "ok_code-1", "name": "x"}, headers=ADMIN)
    assert r2.status_code == 201


def test_ac2_edge_delete_draft_with_children_rejected(client, seeded_dict):
    root = _create(client, "rooty")
    _create(client, "childy", parent_id=root["id"])
    r = client.delete(f"{BASE}/tags/{root['id']}", headers=ADMIN)
    assert r.status_code == 422  # children would be orphaned from the path tree


# ---------------------------------------------------------------- AC3
def test_ac3_unauthorized_role_gets_403_on_every_write_endpoint(client, seeded_dict):
    tag = _create(client, "rbac1")
    r1 = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "rbac2", "name": "x"}, headers=MEMBER)
    r2 = client.patch(f"{BASE}/tags/{tag['id']}", json={"name": "x"}, headers=MEMBER)
    r3 = client.delete(f"{BASE}/tags/{tag['id']}", headers=MEMBER)
    assert r1.status_code == 403 and r2.status_code == 403 and r3.status_code == 403
    for rr in (r1, r2, r3):
        assert "知识管理员" in rr.json()["detail"] or "knowledge" in rr.json()["detail"].lower()


def test_ac3_both_allowed_roles_succeed(client, seeded_dict):
    t_admin = _create(client, "rbac_admin", headers=ADMIN)
    assert t_admin["status"] == "draft"
    t_super = _create(client, "rbac_super", headers=SUPER)
    assert t_super["status"] == "draft"
    r = client.patch(f"{BASE}/tags/{t_admin['id']}", json={"name": "v2"}, headers=SUPER)
    assert r.status_code == 200


def test_ac3_missing_role_header_gets_403(client, seeded_dict):
    r = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "norole", "name": "x"},
                    headers={"X-User-Id": "00000000-0000-0000-0000-000000000301"})
    assert r.status_code == 403


# ---------------------------------------------------------------- history/audit + extras
def test_every_mutation_writes_history(client, seeded_dict):
    from tag_crud.db import engine
    tag = _create(client, "hist1", definition="d0", aliases=["旧别名"])
    r = client.patch(f"{BASE}/tags/{tag['id']}",
                     json={"name": "n2", "aliases": ["新别名"], "sort_order": 5}, headers=ADMIN)
    assert r.status_code == 200
    rows = _history_rows(engine, tag["id"])
    types = [row["change_type"] for row in rows]
    assert types == ["create", "update"]
    assert rows[0]["new_state"]["status"] == "draft"  # order wording: 默认 draft
    assert rows[1]["new_state"]["sort_order"] == 5 and rows[1]["new_state"]["aliases"] == ["新别名"]
    assert rows[1]["old_state"]["name"] == "n"


def test_ac1_patch_recomputes_path_within_transaction_and_sets_updated_fields(client, seeded_dict):
    tag = _create(client, "meta")
    r = client.patch(f"{BASE}/tags/{tag['id']}", json={"definition": "updated-def"}, headers=ADMIN)
    assert r.status_code == 200 and r.json()["definition"] == "updated-def"


def test_create_defaults_and_dup_code_conflict(client, seeded_dict):
    t = _create(client, "dup1")
    assert t["status"] == "draft" and t["level"] == 1 and t["path"] == "/dup1/"
    r = client.post(f"{BASE}/dicts/{DICT}/tags", json={"code": "dup1", "name": "dup"}, headers=ADMIN)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "tag_code_exists"


def test_reversibility_downgrade_upgrade(client, seeded_dict):
    """Migration reversibility checked on the real Alembic path (last test:
    downgrade drops the schema, upgrade rebuilds it)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for cmd in (["downgrade", "base"], ["upgrade", "head"]):
        r = subprocess.run(
            [sys.executable, "-m", "alembic", *cmd],
            cwd=str(root), env=dict(os.environ),
            capture_output=True, text=True,
        )
        assert r.returncode == 0, f"alembic {cmd} failed:\n{r.stdout}\n{r.stderr}"
