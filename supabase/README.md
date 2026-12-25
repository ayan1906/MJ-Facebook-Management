# Supabase SQL Schema

1. Open your Supabase Dashboard → **SQL Editor** → **New query**.
2. Copy the contents of [schema.sql](file:///c:/Users/Ayan/Desktop/MJ%20FB%20Management/ai-page-manager/supabase/schema.sql) and paste it into the editor.
3. Click **Run**.

This creates all 10 application tables (`workspaces`, `users`, `facebook_pages`, `comments`, `messenger_conversations`, `messenger_messages`, `reply_logs`, `knowledge_items`, `reply_settings`, `subscriptions`) along with the `on_auth_user_created` trigger so new Supabase Auth sign-ups automatically create a workspace, owner user, and default reply settings.
