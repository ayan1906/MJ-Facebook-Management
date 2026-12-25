"""add token health metadata columns

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-25 15:10:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add safe token health metadata columns to facebook_pages."""
    op.add_column(
        "facebook_pages",
        sa.Column("data_access_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "facebook_pages",
        sa.Column("token_issued_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("facebook_pages", sa.Column("token_type", sa.String(length=32), nullable=True))
    op.add_column("facebook_pages", sa.Column("token_is_valid", sa.Boolean(), nullable=True))
    op.add_column(
        "facebook_pages",
        sa.Column("last_health_check_status", sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    """Remove token health metadata columns from facebook_pages."""
    op.drop_column("facebook_pages", "last_health_check_status")
    op.drop_column("facebook_pages", "token_is_valid")
    op.drop_column("facebook_pages", "token_type")
    op.drop_column("facebook_pages", "token_issued_at")
    op.drop_column("facebook_pages", "data_access_expires_at")
