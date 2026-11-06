"""health plan stage log

Revision ID: 1f6b2c7d8e9f
Revises: c3f8a1d6e742
Create Date: 2026-11-05 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "1f6b2c7d8e9f"
down_revision: Union[str, None] = "c3f8a1d6e742"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "health_plan",
        sa.Column(
            "stage_log",
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("health_plan", "stage_log")
