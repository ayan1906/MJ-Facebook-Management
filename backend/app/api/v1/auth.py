from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.user import User
from app.schemas.auth import AuthMeResponse, ProfileUpdateRequest, UserOut, WorkspaceOut

router = APIRouter(prefix="/auth", tags=["auth"])


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


@router.get("/me", response_model=AuthMeResponse)
def read_current_user(current_user: User = Depends(get_current_user)) -> AuthMeResponse:
    """Return the authenticated user and their workspace (syncing on first login)."""
    return AuthMeResponse(
        user=UserOut.model_validate(current_user),
        workspace=WorkspaceOut.model_validate(current_user.workspace),
    )


@router.patch("/me", response_model=AuthMeResponse)
def update_current_user_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthMeResponse:
    """Update the authenticated user's profile details and workspace name."""
    fields_set = payload.model_fields_set

    if "avatar_url" in fields_set:
        avatar = _clean_optional(payload.avatar_url)
        if avatar and not (avatar.startswith("https://") or avatar.startswith("http://")):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Avatar URL must start with http:// or https://.",
            )
        current_user.avatar_url = avatar

    if "full_name" in fields_set:
        current_user.full_name = _clean_optional(payload.full_name)
    if "phone" in fields_set:
        current_user.phone = _clean_optional(payload.phone)
    if "company_name" in fields_set:
        current_user.company_name = _clean_optional(payload.company_name)
    if "address" in fields_set:
        current_user.address = _clean_optional(payload.address)
    if "bio" in fields_set:
        current_user.bio = _clean_optional(payload.bio)

    if "workspace_name" in fields_set and current_user.workspace is not None:
        ws_name = _clean_optional(payload.workspace_name)
        if ws_name:
            current_user.workspace.name = ws_name

    db.commit()
    db.refresh(current_user)
    if current_user.workspace is not None:
        db.refresh(current_user.workspace)

    return AuthMeResponse(
        user=UserOut.model_validate(current_user),
        workspace=WorkspaceOut.model_validate(current_user.workspace),
    )
