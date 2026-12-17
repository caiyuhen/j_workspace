"""health plan validation log

Revision ID: c3f8a1d6e742
Revises: a7c1f9e2b4d3
Create Date: 2026-11-04 19:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c3f8a1d6e742'
down_revision: Union[str, None] = 'a7c1f9e2b4d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'health_plan',
        sa.Column(
            'validation_log',
            sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column('health_plan', 'validation_log')
