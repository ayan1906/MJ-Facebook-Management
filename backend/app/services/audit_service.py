import json
from typing import Any, Optional
import uuid

from sqlalchemy.orm import Session

from app.models.audit_log import AdminAuditLog


def record_audit_log(
    db: Session,
    *,
    admin_user_id: Optional[uuid.UUID],
    action_type: str,
    target_type: str,
    target_id: Optional[str] = None,
    result: str = "success",
    metadata: Optional[dict[str, Any]] = None,
) -> AdminAuditLog:
    """Persist an immutable Super Admin audit log entry."""
    entry = AdminAuditLog(
        admin_user_id=admin_user_id,
        action_type=action_type,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        result=result,
        metadata_json=json.dumps(metadata, default=str) if metadata else None,
    )
    db.add(entry)
    return entry
