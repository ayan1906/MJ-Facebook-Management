from typing import Any, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_super_admin
from app.database.session import get_db
from app.models.platform_setting import PlatformSetting
from app.models.user import User
from app.services.audit_service import record_audit_log

router = APIRouter(prefix="/settings", tags=["admin-settings"])


class GlobalSettingsUpdate(BaseModel):
    maintenance_mode: Optional[bool] = None
    allow_new_registrations: Optional[bool] = None
    default_plan_code: Optional[str] = None


def _get_or_create_settings(db: Session) -> PlatformSetting:
    setting = db.scalar(select(PlatformSetting).where(PlatformSetting.key == "global"))
    if setting is None:
        setting = PlatformSetting(key="global")
        db.add(setting)
        db.commit()
        db.refresh(setting)
    return setting


@router.get("")
def get_global_settings(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return global platform control settings."""
    setting = _get_or_create_settings(db)
    return {
        "maintenance_mode": setting.maintenance_mode,
        "allow_new_registrations": setting.allow_new_registrations,
        "default_plan_code": setting.default_plan_code,
        "updated_at": setting.updated_at.isoformat(),
    }


@router.patch("")
def update_global_settings(
    payload: GlobalSettingsUpdate,
    admin_user: User = Depends(require_super_admin),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update global platform control settings and log the change."""
    setting = _get_or_create_settings(db)
    if payload.maintenance_mode is not None:
        setting.maintenance_mode = payload.maintenance_mode
    if payload.allow_new_registrations is not None:
        setting.allow_new_registrations = payload.allow_new_registrations
    if payload.default_plan_code is not None:
        setting.default_plan_code = payload.default_plan_code.strip().lower()
    setting.updated_by_id = admin_user.id

    record_audit_log(
        db,
        admin_user_id=admin_user.id,
        action_type="update_global_settings",
        target_type="platform_setting",
        target_id="global",
        result="success",
        metadata={
            "maintenance_mode": setting.maintenance_mode,
            "allow_new_registrations": setting.allow_new_registrations,
            "default_plan_code": setting.default_plan_code,
        },
    )
    db.commit()
    return {
        "maintenance_mode": setting.maintenance_mode,
        "allow_new_registrations": setting.allow_new_registrations,
        "default_plan_code": setting.default_plan_code,
    }
