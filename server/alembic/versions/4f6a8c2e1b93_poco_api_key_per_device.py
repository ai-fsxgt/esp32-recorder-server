"""poco api key per device

Revision ID: 4f6a8c2e1b93
Revises: 9d4e2f7a1c58
Create Date: 2026-12-11 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4f6a8c2e1b93'
down_revision: Union[str, Sequence[str], None] = '9d4e2f7a1c58'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('devices', sa.Column('poco_api_key', sa.String(length=255), nullable=True))
    op.add_column('meetings', sa.Column('poco_api_key', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('meetings', 'poco_api_key')
    op.drop_column('devices', 'poco_api_key')
