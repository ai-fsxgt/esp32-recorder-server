"""meeting scanned participants

Revision ID: a5e9c3d7b216
Revises: 4f6a8c2e1b93
Create Date: 2026-12-22 20:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a5e9c3d7b216'
down_revision: Union[str, Sequence[str], None] = '4f6a8c2e1b93'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('meeting_recipients', sa.Column('scanned_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('meeting_recipients', sa.Column('participant_added_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('meeting_recipients', sa.Column('participant_error', sa.String(length=32), nullable=True))
    op.create_index(
        'ix_meeting_recipients_participants',
        'meeting_recipients',
        ['meeting_id'],
        unique=False,
        postgresql_where=sa.text(
            'scanned_at IS NOT NULL AND participant_added_at IS NULL AND participant_error IS NULL'
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_meeting_recipients_participants', table_name='meeting_recipients')
    op.drop_column('meeting_recipients', 'participant_error')
    op.drop_column('meeting_recipients', 'participant_added_at')
    op.drop_column('meeting_recipients', 'scanned_at')
