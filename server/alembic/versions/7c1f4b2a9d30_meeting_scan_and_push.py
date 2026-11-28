"""per-meeting scan codes, room members and meeting recipients

Revision ID: 7c1f4b2a9d30
Revises: 520d9cbbc260
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7c1f4b2a9d30'
down_revision: Union[str, Sequence[str], None] = '520d9cbbc260'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('rooms', sa.Column('auto_push', sa.Boolean(), server_default=sa.true(), nullable=False))

    op.add_column('meetings', sa.Column('scan_code', sa.String(length=16), nullable=True))
    # Old meetings point at public share links, which are no longer used.
    op.execute("UPDATE meetings SET scan_code = substr(md5(random()::text || id::text), 1, 12), view_url = NULL")
    op.alter_column('meetings', 'scan_code', nullable=False)
    op.create_unique_constraint('meetings_scan_code_key', 'meetings', ['scan_code'])
    op.alter_column('meetings', 'wav_size', existing_type=sa.BigInteger(), nullable=True)

    op.alter_column('users', 'last_login_at', existing_type=sa.DateTime(timezone=True),
                    server_default=None, nullable=True)
    # Members without a job_number in DingTalk use their numeric userid as the employee number.
    op.execute(
        r"UPDATE users SET job_number = dingtalk_userid WHERE job_number IS NULL AND dingtalk_userid ~ '^\d{4,8}$'"
    )

    op.create_table('room_members',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('room_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('source', sa.String(length=8), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['room_id'], ['rooms.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('room_id', 'user_id')
    )
    op.create_table('meeting_recipients',
    sa.Column('id', sa.BigInteger(), nullable=False),
    sa.Column('meeting_id', sa.BigInteger(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('granted_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('grant_error', sa.String(length=32), nullable=True),
    sa.Column('notified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['meeting_id'], ['meetings.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('meeting_id', 'user_id')
    )
    op.create_index('ix_meeting_recipients_pending', 'meeting_recipients', ['meeting_id'], unique=False,
                    postgresql_where=sa.text('notified_at IS NULL AND grant_error IS NULL'))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_meeting_recipients_pending', table_name='meeting_recipients',
                  postgresql_where=sa.text('notified_at IS NULL AND grant_error IS NULL'))
    op.drop_table('meeting_recipients')
    op.drop_table('room_members')
    op.execute("UPDATE users SET last_login_at = created_at WHERE last_login_at IS NULL")
    op.alter_column('users', 'last_login_at', existing_type=sa.DateTime(timezone=True),
                    server_default=sa.text('now()'), nullable=False)
    op.execute("DELETE FROM meetings WHERE wav_size IS NULL")
    op.alter_column('meetings', 'wav_size', existing_type=sa.BigInteger(), nullable=False)
    op.drop_constraint('meetings_scan_code_key', 'meetings', type_='unique')
    op.drop_column('meetings', 'scan_code')
    op.drop_column('rooms', 'auto_push')
