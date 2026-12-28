"""phase_c_keyword_metadata

Revision ID: e9a2b3c4d5e6
Revises: d8f1a2b3c4d5
Create Date: 2026-12-28 10:48:00.000000

Adds search_intent, target_geo_constant, language_constant, and priority
metadata columns to keyword_master (additive, reversible, zero data loss).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e9a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "d8f1a2b3c4d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "keyword_master",
        sa.Column(
            "search_intent",
            sa.String(length=50),
            nullable=False,
            server_default="property_discovery",
        ),
    )
    op.add_column(
        "keyword_master",
        sa.Column("target_geo_constant", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "keyword_master",
        sa.Column(
            "language_constant",
            sa.String(length=64),
            nullable=False,
            server_default="languageConstants/1000",
        ),
    )
    op.add_column(
        "keyword_master",
        sa.Column(
            "priority",
            sa.String(length=20),
            nullable=False,
            server_default="medium",
        ),
    )
    op.create_index("ix_keyword_master_search_intent", "keyword_master", ["search_intent"])
    op.create_index("ix_keyword_master_priority", "keyword_master", ["priority"])
    op.create_index(
        "ix_keyword_master_target_geo_constant", "keyword_master", ["target_geo_constant"]
    )


def downgrade() -> None:
    op.drop_index("ix_keyword_master_target_geo_constant", table_name="keyword_master")
    op.drop_index("ix_keyword_master_priority", table_name="keyword_master")
    op.drop_index("ix_keyword_master_search_intent", table_name="keyword_master")
    op.drop_column("keyword_master", "priority")
    op.drop_column("keyword_master", "language_constant")
    op.drop_column("keyword_master", "target_geo_constant")
    op.drop_column("keyword_master", "search_intent")
