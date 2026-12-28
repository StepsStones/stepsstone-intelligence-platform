"""phase_a_data_accuracy

Revision ID: d8f1a2b3c4d5
Revises: c7a9d4e2f1b0
Create Date: 2026-12-26 18:35:00.000000

Adds structured geographic/language/network/currency/avg metadata, nullable
keyword_metrics.location_id with city-wide partial unique index, keyword_type
classification, and safe non-destructive data hygiene corrections.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d8f1a2b3c4d5"
down_revision: Union[str, Sequence[str], None] = "c7a9d4e2f1b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. keyword_master additive classification columns
    op.add_column(
        "keyword_master",
        sa.Column("keyword_type", sa.String(length=40), nullable=False, server_default="city_wide"),
    )
    op.add_column(
        "keyword_master",
        sa.Column("competitor_brand", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "keyword_master",
        sa.Column("is_close_variant", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "keyword_master",
        sa.Column("canonical_keyword", sa.String(length=255), nullable=True),
    )
    op.create_index("ix_keyword_master_keyword_type", "keyword_master", ["keyword_type"])

    # 2. keyword_metrics additive structured metadata columns (no fabricated values)
    op.add_column("keyword_metrics", sa.Column("geo_scope", sa.String(length=30), nullable=True))
    op.add_column(
        "keyword_metrics", sa.Column("geo_target_constant", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "keyword_metrics", sa.Column("language_constant", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "keyword_metrics", sa.Column("search_network", sa.String(length=40), nullable=True)
    )
    op.add_column(
        "keyword_metrics", sa.Column("currency_code", sa.String(length=10), nullable=True)
    )
    op.add_column(
        "keyword_metrics", sa.Column("google_reported_avg_searches", sa.Integer(), nullable=True)
    )
    op.add_column(
        "keyword_metrics",
        sa.Column(
            "is_snapshot_estimate", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
    )
    op.create_index("ix_keyword_metrics_geo_scope", "keyword_metrics", ["geo_scope"])
    op.create_index(
        "ix_keyword_metrics_geo_target_constant", "keyword_metrics", ["geo_target_constant"]
    )

    # 3. Allow NULL location_id for city-wide / state-wide / non-corridor keywords
    op.alter_column("keyword_metrics", "location_id", existing_type=sa.Integer(), nullable=True)

    # 4. PostgreSQL partial unique index preventing duplicate city-wide rows when location_id IS NULL
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_keyword_metric_citywide_period_source
        ON keyword_metrics (keyword_id, search_period, source_type)
        WHERE location_id IS NULL
        """
    )

    # 5. Backfill geo_target_constant & language_constant strictly from existing provenance strings
    op.execute(
        """
        UPDATE keyword_metrics
        SET
            geo_target_constant = substring(provenance from 'geo=([^;)]+)'),
            language_constant = substring(provenance from 'lang=([^;)]+)')
        WHERE provenance IS NOT NULL
        """
    )

    # 6. Classify existing keyword_master rows accurately (non-destructive)
    op.execute(
        """
        UPDATE keyword_master
        SET keyword_type = 'corridor_specific'
        WHERE location_id IS NOT NULL
        """
    )
    op.execute(
        """
        UPDATE keyword_master
        SET
            category = 'Competitor Branded',
            keyword_type = 'competitor_branded',
            competitor_brand = 'G Square'
        WHERE normalized_keyword = 'gsquare navalur'
        """
    )

    # 7. Separate generic city-wide Chennai keywords from OMR (preserve all 84 historical rows)
    op.execute(
        """
        UPDATE keyword_metrics m
        SET
            location_id = NULL,
            geo_scope = 'city_wide'
        FROM keyword_master km
        WHERE m.keyword_id = km.id
          AND km.location_id IS NULL
        """
    )
    op.execute(
        """
        UPDATE keyword_metrics m
        SET geo_scope = 'corridor_specific'
        FROM keyword_master km
        WHERE m.keyword_id = km.id
          AND km.location_id IS NOT NULL
          AND m.location_id IS NOT NULL
        """
    )


def downgrade() -> None:
    # Restore non-null location_id on city-wide rows before altering column back (prevents rollback failure)
    op.execute(
        """
        UPDATE keyword_metrics
        SET location_id = (SELECT id FROM monitored_locations WHERE normalized_name = 'omr' LIMIT 1)
        WHERE location_id IS NULL
        """
    )
    op.execute(
        """
        UPDATE keyword_master
        SET category = 'Residential Plots'
        WHERE normalized_keyword = 'gsquare navalur'
        """
    )

    op.execute("DROP INDEX IF EXISTS uq_keyword_metric_citywide_period_source")
    op.alter_column("keyword_metrics", "location_id", existing_type=sa.Integer(), nullable=False)

    op.drop_index("ix_keyword_metrics_geo_target_constant", table_name="keyword_metrics")
    op.drop_index("ix_keyword_metrics_geo_scope", table_name="keyword_metrics")
    op.drop_column("keyword_metrics", "is_snapshot_estimate")
    op.drop_column("keyword_metrics", "google_reported_avg_searches")
    op.drop_column("keyword_metrics", "currency_code")
    op.drop_column("keyword_metrics", "search_network")
    op.drop_column("keyword_metrics", "language_constant")
    op.drop_column("keyword_metrics", "geo_target_constant")
    op.drop_column("keyword_metrics", "geo_scope")

    op.drop_index("ix_keyword_master_keyword_type", table_name="keyword_master")
    op.drop_column("keyword_master", "canonical_keyword")
    op.drop_column("keyword_master", "is_close_variant")
    op.drop_column("keyword_master", "competitor_brand")
    op.drop_column("keyword_master", "keyword_type")
