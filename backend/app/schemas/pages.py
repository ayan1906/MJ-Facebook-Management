from typing import Optional
from pydantic import BaseModel, Field


class ConnectPagesRequest(BaseModel):
    """Selected Facebook Page IDs to connect to the current workspace."""

    page_ids: list[str] = Field(min_length=1)


class PageAutomationToggle(BaseModel):
    """Toggle Page automation state."""

    automation_enabled: bool


class PageMessengerAutomationToggle(BaseModel):
    """Toggle Page Messenger automation state independently from comments."""

    messenger_automation_enabled: bool


class MissingPermissionInfo(BaseModel):
    """Explains a missing Meta permission and the feature that requires it."""

    permission: str
    feature: str


class AvailablePageOut(BaseModel):
    """Safe discovered Facebook Page DTO (never includes access tokens)."""

    fb_page_id: str
    name: str
    category: Optional[str] = None
    picture_url: Optional[str] = None
    tasks: list[str] = []
    already_connected: bool = False
    can_reconnect: bool = False


class ConnectedPageOut(BaseModel):
    """Safe connected Facebook Page DTO (never includes access tokens)."""

    id: str
    fb_page_id: str
    name: str
    category: Optional[str] = None
    profile_picture_url: Optional[str] = None
    connection_status: str
    is_connected: bool
    automation_enabled: bool
    messenger_automation_enabled: bool = False
    granted_permissions: list[str] = []
    missing_permissions: list[MissingPermissionInfo] = []
    available_page_tasks: list[str] = []
    connected_at: Optional[str] = None
    last_synced_at: Optional[str] = None
    token_type: Optional[str] = None
    token_is_valid: Optional[bool] = None
    token_expires_at: Optional[str] = None
    data_access_expires_at: Optional[str] = None
    token_last_checked_at: Optional[str] = None
    last_health_check_status: Optional[str] = None
    webhook_subscribed: bool = False
    webhook_subscribed_fields: list[str] = []
    webhook_subscribed_at: Optional[str] = None
    webhook_last_error: Optional[str] = None
    automation_ready: bool = False
    automation_blockers: list[str] = []
    messenger_automation_ready: bool = False
    messenger_automation_blockers: list[str] = []
    last_error: Optional[str] = None
