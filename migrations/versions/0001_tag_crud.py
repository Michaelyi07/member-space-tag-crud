"""0001: taxonomy_dict / taxonomy_tag / taxonomy_tag_history

Revision ID: 0001_tag_crud
Revises:
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0001_tag_crud"
down_revision = None
branch_labels = None
depends_on = None

STATUS_CHECK = "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')"


def upgrade() -> None:
    # gen_random_uuid() is built into PostgreSQL 13+ core — no extension needed.

    op.create_table(
        "taxonomy_dict",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("max_depth", sa.Integer(), nullable=False),
    )

    op.create_table(
        "taxonomy_tag",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("dict_id", pg.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_dict.id"), nullable=False, index=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("parent_id", pg.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_tag.id", use_alter=True), nullable=True),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("aliases", pg.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("definition", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.CheckConstraint(STATUS_CHECK, name="ck_taxonomy_tag_status"),
        sa.CheckConstraint("level >= 1", name="ck_taxonomy_tag_level_positive"),
    )
    op.create_index(
        "ux_taxonomy_tag_dict_code_live", "taxonomy_tag", ["dict_id", "code"],
        unique=True, postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ux_taxonomy_tag_dict_path_live", "taxonomy_tag", ["dict_id", "path"],
        unique=True, postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "taxonomy_tag_history",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", pg.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", pg.UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("tag_id", pg.UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_tag.id"), nullable=False, index=True),
        sa.Column("change_type", sa.String(32), nullable=False),
        sa.Column("old_state", pg.JSONB(), nullable=True),
        sa.Column("new_state", pg.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("taxonomy_tag_history")
    op.drop_index("ux_taxonomy_tag_dict_path_live", table_name="taxonomy_tag")
    op.drop_index("ux_taxonomy_tag_dict_code_live", table_name="taxonomy_tag")
    op.drop_table("taxonomy_tag")
    op.drop_table("taxonomy_dict")
