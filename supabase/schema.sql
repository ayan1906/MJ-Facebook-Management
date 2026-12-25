-- ============================================================================
-- MJ (AI Page Manager) — Supabase PostgreSQL Schema & Auth Sync Trigger
-- Safe to paste and run directly in Supabase Dashboard -> SQL Editor.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Workspaces (multi-tenant root)
CREATE TABLE IF NOT EXISTS public.workspaces (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name varchar(120) NOT NULL,
    slug varchar(120),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_workspaces_slug
    ON public.workspaces (slug);

-- 2. Users (linked to Supabase Auth + Workspace)
CREATE TABLE IF NOT EXISTS public.users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    supabase_user_id uuid,
    email varchar(255) NOT NULL,
    full_name varchar(120),
    role varchar(32) NOT NULL DEFAULT 'owner',
    is_active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_users_workspace_id ON public.users (workspace_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_users_supabase_user_id ON public.users (supabase_user_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON public.users (email);

-- 3. Facebook Pages
CREATE TABLE IF NOT EXISTS public.facebook_pages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    fb_page_id varchar(128) NOT NULL,
    name varchar(200) NOT NULL,
    category varchar(120),
    is_connected boolean NOT NULL DEFAULT true,
    automation_enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_facebook_pages_workspace_id ON public.facebook_pages (workspace_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_facebook_pages_fb_page_id ON public.facebook_pages (fb_page_id);

-- 4. Comments
CREATE TABLE IF NOT EXISTS public.comments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    facebook_page_id uuid NOT NULL REFERENCES public.facebook_pages(id) ON DELETE CASCADE,
    fb_comment_id varchar(128) NOT NULL,
    fb_post_id varchar(128),
    post_title varchar(255),
    customer_name varchar(150) NOT NULL,
    comment_text text NOT NULL,
    reply_status varchar(32) NOT NULL DEFAULT 'pending',
    reply_mode varchar(32) NOT NULL DEFAULT 'auto',
    reply_text text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_comments_workspace_id ON public.comments (workspace_id);
CREATE INDEX IF NOT EXISTS ix_comments_facebook_page_id ON public.comments (facebook_page_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_comments_fb_comment_id ON public.comments (fb_comment_id);
CREATE INDEX IF NOT EXISTS ix_comments_fb_post_id ON public.comments (fb_post_id);
CREATE INDEX IF NOT EXISTS ix_comments_reply_status ON public.comments (reply_status);

-- 5. Messenger Conversations
CREATE TABLE IF NOT EXISTS public.messenger_conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    facebook_page_id uuid NOT NULL REFERENCES public.facebook_pages(id) ON DELETE CASCADE,
    fb_thread_id varchar(128) NOT NULL,
    customer_name varchar(150) NOT NULL,
    ai_auto_reply_enabled boolean NOT NULL DEFAULT true,
    status varchar(32) NOT NULL DEFAULT 'waiting',
    last_message_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_messenger_conversations_workspace_id ON public.messenger_conversations (workspace_id);
CREATE INDEX IF NOT EXISTS ix_messenger_conversations_facebook_page_id ON public.messenger_conversations (facebook_page_id);
CREATE UNIQUE INDEX IF NOT EXISTS ix_messenger_conversations_fb_thread_id ON public.messenger_conversations (fb_thread_id);
CREATE INDEX IF NOT EXISTS ix_messenger_conversations_status ON public.messenger_conversations (status);

-- 6. Messenger Messages
CREATE TABLE IF NOT EXISTS public.messenger_messages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    conversation_id uuid NOT NULL REFERENCES public.messenger_conversations(id) ON DELETE CASCADE,
    sender_type varchar(32) NOT NULL,
    body text NOT NULL,
    delivery_status varchar(32) NOT NULL DEFAULT 'sent',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_messenger_messages_workspace_id ON public.messenger_messages (workspace_id);
CREATE INDEX IF NOT EXISTS ix_messenger_messages_conversation_id ON public.messenger_messages (conversation_id);

-- 7. Reply Logs
CREATE TABLE IF NOT EXISTS public.reply_logs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    platform varchar(32) NOT NULL,
    customer_name varchar(150) NOT NULL,
    original_text text NOT NULL,
    generated_reply text,
    status varchar(32) NOT NULL,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_reply_logs_workspace_id ON public.reply_logs (workspace_id);
CREATE INDEX IF NOT EXISTS ix_reply_logs_platform ON public.reply_logs (platform);
CREATE INDEX IF NOT EXISTS ix_reply_logs_status ON public.reply_logs (status);

-- 8. AI Knowledge Items
CREATE TABLE IF NOT EXISTS public.knowledge_items (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    category varchar(32) NOT NULL,
    title varchar(200) NOT NULL,
    content text NOT NULL,
    price_label varchar(64),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ix_knowledge_items_workspace_id ON public.knowledge_items (workspace_id);
CREATE INDEX IF NOT EXISTS ix_knowledge_items_category ON public.knowledge_items (category);

-- 9. Reply Settings
CREATE TABLE IF NOT EXISTS public.reply_settings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    comment_auto_reply boolean NOT NULL DEFAULT true,
    messenger_auto_reply boolean NOT NULL DEFAULT true,
    default_comment_reply text,
    default_messenger_reply text,
    ai_reply_mode varchar(32) NOT NULL DEFAULT 'balanced',
    reply_delay_seconds integer NOT NULL DEFAULT 5,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_reply_settings_workspace_id ON public.reply_settings (workspace_id);

-- 10. Subscriptions
CREATE TABLE IF NOT EXISTS public.subscriptions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    plan_name varchar(64) NOT NULL DEFAULT 'free',
    status varchar(32) NOT NULL DEFAULT 'active',
    daily_reply_limit integer NOT NULL DEFAULT 100,
    current_period_end timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS ix_subscriptions_workspace_id ON public.subscriptions (workspace_id);
CREATE INDEX IF NOT EXISTS ix_subscriptions_status ON public.subscriptions (status);

-- ============================================================================
-- Auto-Provision Workspace, User & Default Reply Settings on Supabase Sign-Up
-- ============================================================================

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

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW
    EXECUTE FUNCTION public.handle_new_auth_user();
