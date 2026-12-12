# -*- coding: utf-8 -*-
"""pytest fixtures: real PostgreSQL 16 database via Alembic migrations + API client."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg2://postgres@127.0.0.1:5433/tag_crud_3245_test",
)
os.environ["DATABASE_URL"] = TEST_DB

ADMIN = {"X-User-Id": "00000000-0000-0000-0000-000000000101", "X-User-Role": "knowledge_admin"}
SUPER = {"X-User-Id": "00000000-0000-0000-0000-000000000102", "X-User-Role": "operations_supervisor"}
MEMBER = {"X-User-Id": "00000000-0000-0000-0000-000000000201", "X-User-Role": "member"}


@pytest.fixture(scope="session", autouse=True)
def migrated_db():
    """Migrations exercise the real Alembic path (no create_all shortcut):
    downgrade to base, upgrade to head, so every test run starts clean."""
    env = dict(os.environ, DATABASE_URL=TEST_DB)
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "base"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )
    assert r.returncode == 0, f"alembic upgrade failed:\n{r.stdout}\n{r.stderr}"
    yield


@pytest.fixture()
def client(migrated_db):
    from tag_crud.app import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def seeded_dict(client):
    """A dictionary fixture with max_depth=4, created directly via engine
    (dictionaries themselves are managed by another ticket's surface)."""
    from sqlalchemy import text
    from tag_crud.db import engine
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO taxonomy_dict (id, code, name, max_depth, org_id, site_id) "
            "VALUES ('00000000-0000-0000-0000-00000000d001', 'industry', '行业字典', 4, "
            "'00000000-0000-0000-0000-000000000001', '00000000-0000-0000-0000-000000000002') "
            "ON CONFLICT (code) DO NOTHING"
        ))
    return "industry"
