"""firmware releases per chip revision

Revision ID: 9d4e2f7a1c58
Revises: 3b8e5d1c7f42
Create Date: 2026-12-07 11:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9d4e2f7a1c58'
down_revision: Union[str, Sequence[str], None] = '3b8e5d1c7f42'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Firmware uploaded before this revision was all built for v3.x chips.
    op.add_column('firmware_releases', sa.Column('chip_rev', sa.SmallInteger(), server_default='3', nullable=False))
    op.alter_column('firmware_releases', 'chip_rev', server_default=None)
    op.drop_constraint('firmware_releases_version_key', 'firmware_releases', type_='unique')
    op.create_unique_constraint(
        'firmware_releases_chip_rev_version_key', 'firmware_releases', ['chip_rev', 'version']
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('firmware_releases_chip_rev_version_key', 'firmware_releases', type_='unique')
    op.execute("DELETE FROM firmware_releases WHERE chip_rev <> 3")
    op.create_unique_constraint('firmware_releases_version_key', 'firmware_releases', ['version'])
    op.drop_column('firmware_releases', 'chip_rev')
