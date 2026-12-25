import uuid

from fastapi import APIRouter, Depends

from app.core.security import get_current_user, verify_workspace_access
from app.models.user import User
from app.schemas.auth import WorkspaceOut

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.get("/current", response_model=WorkspaceOut)
def get_current_workspace(current_user: User = Depends(get_current_user)) -> WorkspaceOut:
    """Return the authenticated user's active workspace."""
    return WorkspaceOut.model_validate(current_user.workspace)


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace_by_id(
    workspace_id: uuid.UUID = Depends(verify_workspace_access),
    current_user: User = Depends(get_current_user),
) -> WorkspaceOut:
    """Return workspace details only if the user is a member of that workspace."""
    return WorkspaceOut.model_validate(current_user.workspace)
