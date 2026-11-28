"""index meeting recipients by user

Revision ID: 3b8e5d1c7f42
Revises: 7c1f4b2a9d30
Create Date: 2026-11-28 13:30:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = '3b8e5d1c7f42'
down_revision: Union[str, Sequence[str], None] = '7c1f4b2a9d30'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(op.f('ix_meeting_recipients_user_id'), 'meeting_recipients', ['user_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_meeting_recipients_user_id'), table_name='meeting_recipients')
