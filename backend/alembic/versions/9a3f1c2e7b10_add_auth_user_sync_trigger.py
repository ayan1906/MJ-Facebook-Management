"""add_auth_user_sync_trigger

Revision ID: 9a3f1c2e7b10
Revises: 4bc28e7be762
Create Date: 2026-12-20 10:22:30.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "9a3f1c2e7b10"
down_revision: Union[str, Sequence[str], None] = "4bc28e7be762"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create PostgreSQL trigger to auto-provision workspace and user on auth.users insert."""
    op.execute(
        """
        CREATE OR REPLACE FUNCTION public.handle_new_auth_user()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_email text;
            v_full_name text;
            v_display_name text;
            v_slug_base text;
            v_workspace_id uuid;
            v_existing_user_id uuid;
        BEGIN
            v_email := lower(trim(COALESCE(NEW.email, '')));
            IF v_email = '' THEN
                RETURN NEW;
            END IF;

            SELECT id INTO v_existing_user_id
            FROM public.users
            WHERE supabase_user_id = NEW.id OR email = v_email
            LIMIT 1;

            IF v_existing_user_id IS NOT NULL THEN
                UPDATE public.users
                SET supabase_user_id = COALESCE(supabase_user_id, NEW.id),
                    updated_at = now()
                WHERE id = v_existing_user_id;
                RETURN NEW;
            END IF;

            v_full_name := NULLIF(trim(COALESCE(NEW.raw_user_meta_data->>'full_name', '')), '');
            v_display_name := COALESCE(v_full_name, split_part(v_email, '@', 1), 'My');
            v_slug_base := regexp_replace(lower(v_display_name), '[^a-z0-9]+', '-', 'g');
            v_slug_base := trim(both '-' FROM v_slug_base);
            IF v_slug_base = '' THEN
                v_slug_base := 'workspace';
            END IF;

            v_workspace_id := gen_random_uuid();

            INSERT INTO public.workspaces (id, name, slug, created_at, updated_at)
            VALUES (
                v_workspace_id,
                left(v_display_name || '''s Workspace', 120),
                left(v_slug_base, 80) || '-' || substr(replace(gen_random_uuid()::text, '-', ''), 1, 8),
                now(),
                now()
            );

            INSERT INTO public.users (
                id,
                workspace_id,
                supabase_user_id,
                email,
                full_name,
                role,
                is_active,
                created_at,
                updated_at
            )
            VALUES (
                gen_random_uuid(),
                v_workspace_id,
                NEW.id,
                v_email,
                v_full_name,
                'owner',
                true,
                now(),
                now()
            );

            INSERT INTO public.reply_settings (
                id,
                workspace_id,
                comment_auto_reply,
                messenger_auto_reply,
                ai_reply_mode,
                reply_delay_seconds,
                created_at,
                updated_at
            )
            VALUES (
                gen_random_uuid(),
                v_workspace_id,
                true,
                true,
                'balanced',
                5,
                now(),
                now()
            );

            RETURN NEW;
        END;
        $$;
        """
    )

    op.execute(
        """
        DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
        CREATE TRIGGER on_auth_user_created
            AFTER INSERT ON auth.users
            FOR EACH ROW
            EXECUTE FUNCTION public.handle_new_auth_user();
        """
    )


def downgrade() -> None:
    """Remove auth.users sync trigger and function."""
    op.execute("DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;")
    op.execute("DROP FUNCTION IF EXISTS public.handle_new_auth_user();")
