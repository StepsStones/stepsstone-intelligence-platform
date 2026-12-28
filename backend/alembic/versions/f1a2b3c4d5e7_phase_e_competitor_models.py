"""phase_e_competitor_models

Revision ID: f1a2b3c4d5e7
Revises: e9a2b3c4d5e6
Create Date: 2026-12-28 11:25:00.000000

Adds competitor_brands and competitor_projects tables for Phase E Competitor
Intelligence management (additive, reversible, zero historical data modified).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f1a2b3c4d5e7"
down_revision: Union[str, Sequence[str], None] = "e9a2b3c4d5e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "competitor_brands",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("normalized_name", sa.String(length=150), nullable=False),
        sa.Column("is_own_brand", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("segment_focus", sa.String(length=200), nullable=True),
        sa.Column("website_url", sa.String(length=500), nullable=True),
        sa.Column("source_reference", sa.String(length=500), nullable=True),
        sa.Column("verification_status", sa.String(length=40), nullable=False, server_default="unverified"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_competitor_brands")),
        sa.UniqueConstraint("name", name=op.f("uq_competitor_brands_name")),
        sa.UniqueConstraint("normalized_name", name=op.f("uq_competitor_brands_normalized_name")),
    )
    op.create_index("ix_competitor_brands_is_active", "competitor_brands", ["is_active"])

    op.create_table(
        "competitor_projects",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("brand_id", sa.Integer(), nullable=False),
        sa.Column("project_name", sa.String(length=255), nullable=False),
        sa.Column("location_id", sa.Integer(), nullable=True),
        sa.Column("property_category", sa.String(length=120), nullable=True),
        sa.Column(
            "associated_keywords",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
        sa.Column("website_url", sa.String(length=500), nullable=True),
        sa.Column("source_reference", sa.String(length=500), nullable=True),
        sa.Column("verification_status", sa.String(length=40), nullable=False, server_default="unverified"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["brand_id"], ["competitor_brands.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["location_id"], ["monitored_locations.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_competitor_projects")),
    )
    op.create_index("ix_competitor_projects_brand_id", "competitor_projects", ["brand_id"])
    op.create_index("ix_competitor_projects_location_id", "competitor_projects", ["location_id"])


def downgrade() -> None:
    op.drop_index("ix_competitor_projects_location_id", table_name="competitor_projects")
    op.drop_index("ix_competitor_projects_brand_id", table_name="competitor_projects")
    op.drop_table("competitor_projects")
    op.drop_index("ix_competitor_brands_is_active", table_name="competitor_brands")
    op.drop_table("competitor_brands")
