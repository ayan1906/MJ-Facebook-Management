from functools import lru_cache
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    app_name: str = "AI Page Manager API"
    app_env: str = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    frontend_url: str = "http://localhost:5173"

    # Database & Supabase (kept server-side only)
    database_url: str = ""
    supabase_url: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_secret: str = ""
    knowledge_storage_backend: str = "auto"  # auto | supabase | local
    supabase_knowledge_bucket: str = "mj-private-knowledge"

    # Backend-only Super Admin bootstrap configuration (never hardcoded password)
    super_admin_email: str = "adasr0099@gmail.com"
    super_admin_password: str = ""

    # Meta Graph API & OAuth (server-side only)
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = "http://localhost:8000/api/v1/pages/oauth/meta/callback"
    meta_graph_api_version: str = "v27.0"
    meta_token_encryption_key: str = ""
    meta_webhook_verify_token: str = ""
    meta_health_monitor_enabled: bool = True
    meta_health_check_interval_minutes: int = 360
    meta_comment_sync_enabled: bool = True
    meta_comment_sync_interval_seconds: int = 300
    meta_comment_sync_post_limit: int = 10
    meta_comment_sync_comment_limit: int = 25
    meta_messenger_sync_enabled: bool = True
    meta_messenger_sync_interval_seconds: int = 300
    meta_messenger_sync_conv_limit: int = 15
    meta_messenger_sync_message_limit: int = 10

    # Platform-owned AI prompt enhancer (server-side only, never returned to frontend)
    prompt_helper_provider: str = "xkiro"
    prompt_helper_model: str = "qwen/qwen3-max:free"
    prompt_helper_api_key: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def is_database_configured(self) -> bool:
        """Return True when DATABASE_URL is set."""
        return bool(self.database_url.strip())

    @property
    def is_meta_oauth_configured(self) -> bool:
        """Return True when Meta OAuth credentials are configured."""
        return bool(
            self.meta_app_id.strip()
            and self.meta_app_secret.strip()
            and self.meta_redirect_uri.strip()
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
