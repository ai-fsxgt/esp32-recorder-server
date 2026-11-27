"""drop devices.pending_uploads

Revision ID: 520d9cbbc260
Revises: e2ac1a3ff338
Create Date: 2026-11-27 23:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '520d9cbbc260'
down_revision: Union[str, Sequence[str], None] = 'e2ac1a3ff338'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column('devices', 'pending_uploads')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('devices', sa.Column('pending_uploads', sa.Integer(), nullable=True))
