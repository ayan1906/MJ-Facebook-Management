"""phase_07_meta_oauth_and_page_tokens

Revision ID: efaf6732d653
Revises: c4e91a8f2d03
Create Date: 2026-12-20 18:54:38.902699

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'efaf6732d653'
down_revision: Union[str, Sequence[str], None] = 'c4e91a8f2d03'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'meta_oauth_sessions',
        sa.Column('workspace_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('state_token', sa.String(length=128), nullable=False),
        sa.Column('status', sa.String(length=32), server_default='pending', nullable=False),
        sa.Column('encrypted_user_access_token', sa.Text(), nullable=True),
        sa.Column('granted_permissions', sa.Text(), nullable=True),
        sa.Column('discovered_pages_json', sa.Text(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['workspace_id'], ['workspaces.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_meta_oauth_sessions_state_token'), 'meta_oauth_sessions', ['state_token'], unique=True)
    op.create_index(op.f('ix_meta_oauth_sessions_status'), 'meta_oauth_sessions', ['status'], unique=False)
    op.create_index(op.f('ix_meta_oauth_sessions_user_id'), 'meta_oauth_sessions', ['user_id'], unique=False)
    op.create_index(op.f('ix_meta_oauth_sessions_workspace_id'), 'meta_oauth_sessions', ['workspace_id'], unique=False)

    op.add_column('facebook_pages', sa.Column('connected_by_user_id', sa.Uuid(), nullable=True))
    op.add_column('facebook_pages', sa.Column('profile_picture_url', sa.Text(), nullable=True))
    op.add_column('facebook_pages', sa.Column('encrypted_page_access_token', sa.Text(), nullable=True))
    op.add_column('facebook_pages', sa.Column('connection_status', sa.String(length=32), server_default='connected', nullable=False))
    op.add_column('facebook_pages', sa.Column('granted_permissions', sa.Text(), nullable=True))
    op.add_column('facebook_pages', sa.Column('available_page_tasks', sa.Text(), nullable=True))
    op.add_column('facebook_pages', sa.Column('connected_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('facebook_pages', sa.Column('token_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('facebook_pages', sa.Column('token_last_checked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('facebook_pages', sa.Column('last_error', sa.Text(), nullable=True))
    op.create_index(op.f('ix_facebook_pages_connected_by_user_id'), 'facebook_pages', ['connected_by_user_id'], unique=False)
    op.create_index(op.f('ix_facebook_pages_connection_status'), 'facebook_pages', ['connection_status'], unique=False)
    op.create_foreign_key(
        'fk_facebook_pages_connected_by_user_id',
        'facebook_pages',
        'users',
        ['connected_by_user_id'],
        ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('fk_facebook_pages_connected_by_user_id', 'facebook_pages', type_='foreignkey')
    op.drop_index(op.f('ix_facebook_pages_connection_status'), table_name='facebook_pages')
    op.drop_index(op.f('ix_facebook_pages_connected_by_user_id'), table_name='facebook_pages')
    op.drop_column('facebook_pages', 'last_error')
    op.drop_column('facebook_pages', 'token_last_checked_at')
    op.drop_column('facebook_pages', 'token_expires_at')
    op.drop_column('facebook_pages', 'connected_at')
    op.drop_column('facebook_pages', 'available_page_tasks')
    op.drop_column('facebook_pages', 'granted_permissions')
    op.drop_column('facebook_pages', 'connection_status')
    op.drop_column('facebook_pages', 'encrypted_page_access_token')
    op.drop_column('facebook_pages', 'profile_picture_url')
    op.drop_column('facebook_pages', 'connected_by_user_id')
    op.drop_index(op.f('ix_meta_oauth_sessions_workspace_id'), table_name='meta_oauth_sessions')
    op.drop_index(op.f('ix_meta_oauth_sessions_user_id'), table_name='meta_oauth_sessions')
    op.drop_index(op.f('ix_meta_oauth_sessions_status'), table_name='meta_oauth_sessions')
    op.drop_index(op.f('ix_meta_oauth_sessions_state_token'), table_name='meta_oauth_sessions')
    op.drop_table('meta_oauth_sessions')
