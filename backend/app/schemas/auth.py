from datetime import datetime
from typing import Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field


class WorkspaceOut(BaseModel):
    """Serialized workspace metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: Optional[str] = None
    created_at: datetime


class UserOut(BaseModel):
    """Serialized application user profile."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    supabase_user_id: Optional[uuid.UUID] = None
    email: str
    full_name: Optional[str] = None
    phone: Optional[str] = None
    company_name: Optional[str] = None
    address: Optional[str] = None
    bio: Optional[str] = None
    avatar_url: Optional[str] = None
    role: str
    status: str
    is_active: bool


class ProfileUpdateRequest(BaseModel):
    """Fields a normal user can update on their own profile."""

    full_name: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=40)
    company_name: Optional[str] = Field(default=None, max_length=120)
    address: Optional[str] = Field(default=None, max_length=255)
    bio: Optional[str] = Field(default=None, max_length=1000)
    avatar_url: Optional[str] = Field(default=None, max_length=500)
    workspace_name: Optional[str] = Field(default=None, max_length=120)


class AuthMeResponse(BaseModel):
    """Authenticated user and active workspace response."""

    user: UserOut
    workspace: WorkspaceOut
