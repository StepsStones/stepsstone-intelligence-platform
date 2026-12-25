"""add_google_ads_bid_estimates

Revision ID: c7a9d4e2f1b0
Revises: 285b3dd07f8b
Create Date: 2026-12-25 16:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7a9d4e2f1b0'
down_revision: Union[str, Sequence[str], None] = '285b3dd07f8b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add nullable Google Ads bid estimate columns to keyword_metrics."""
    op.add_column(
        'keyword_metrics',
        sa.Column('low_top_of_page_bid_micros', sa.BigInteger(), nullable=True),
    )
    op.add_column(
        'keyword_metrics',
        sa.Column('high_top_of_page_bid_micros', sa.BigInteger(), nullable=True),
    )


def downgrade() -> None:
    """Remove Google Ads bid estimate columns from keyword_metrics."""
    op.drop_column('keyword_metrics', 'high_top_of_page_bid_micros')
    op.drop_column('keyword_metrics', 'low_top_of_page_bid_micros')
