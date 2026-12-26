import csv
import io
import json
from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.customer_contact import CustomerContact
from app.models.facebook_page import FacebookPage
from app.models.user import User

router = APIRouter(prefix="/customers", tags=["customers"])

ALLOWED_LEAD_STATUSES = ("new", "qualified", "pending", "converted")


class CustomerContactUpdate(BaseModel):
    customer_name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=40)
    email: Optional[str] = Field(default=None, max_length=180)
    address: Optional[str] = Field(default=None, max_length=500)
    lead_status: Optional[str] = Field(default=None, max_length=24)
    notes: Optional[str] = Field(default=None, max_length=2000)
    tags: Optional[list[str]] = None


def _parse_tags(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(t).strip()[:40] for t in parsed if str(t).strip()][:12]
    except ValueError:
        pass
    return []


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formula injection characters (=, +, -, @, tab, CR)."""
    s = str(value or "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _serialize_contact(row: CustomerContact, page_name: str | None = None) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "facebook_page_id": str(row.facebook_page_id) if row.facebook_page_id else None,
        "page_name": page_name,
        "external_user_id": row.external_user_id,
        "customer_name": row.customer_name,
        "phone": row.phone or "",
        "email": row.email or "",
        "address": row.address or "",
        "source_channel": row.source_channel,
        "source_ref_id": row.source_ref_id,
        "lead_status": row.lead_status,
        "tags": _parse_tags(row.tags_json),
        "notes": row.notes or "",
        "last_contacted_at": row.last_contacted_at.isoformat() if row.last_contacted_at else None,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


@router.get("")
def list_customers(
    page_id: Optional[uuid.UUID] = None,
    lead_status: Optional[str] = Query(default=None, alias="status"),
    channel: Optional[str] = None,
    search: Optional[str] = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List workspace-scoped customer contacts/leads with filters and pagination."""
    stmt = (
        select(
            CustomerContact,
            FacebookPage.name.label("page_name"),
            func.count(CustomerContact.id).over().label("total_count"),
        )
        .outerjoin(FacebookPage, FacebookPage.id == CustomerContact.facebook_page_id)
        .where(CustomerContact.workspace_id == current_user.workspace_id)
    )
    if page_id is not None:
        stmt = stmt.where(CustomerContact.facebook_page_id == page_id)
    if lead_status and lead_status != "all":
        stmt = stmt.where(CustomerContact.lead_status == lead_status.lower())
    if channel and channel != "all":
        stmt = stmt.where(CustomerContact.source_channel == channel.lower())
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                CustomerContact.customer_name.ilike(term),
                CustomerContact.phone.ilike(term),
                CustomerContact.email.ilike(term),
                CustomerContact.address.ilike(term),
                CustomerContact.notes.ilike(term),
            )
        )

    rows = db.execute(
        stmt.order_by(
            CustomerContact.last_contacted_at.desc().nullslast(),
            CustomerContact.updated_at.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    total = int(rows[0].total_count) if rows else 0
    return {
        "items": [_serialize_contact(r.CustomerContact, r.page_name) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/export")
def export_customers_csv(
    page_id: Optional[uuid.UUID] = None,
    lead_status: Optional[str] = Query(default=None, alias="status"),
    channel: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Export workspace-scoped captured customer contacts as a safe CSV download."""
    stmt = (
        select(CustomerContact, FacebookPage.name.label("page_name"))
        .outerjoin(FacebookPage, FacebookPage.id == CustomerContact.facebook_page_id)
        .where(CustomerContact.workspace_id == current_user.workspace_id)
    )
    if page_id is not None:
        stmt = stmt.where(CustomerContact.facebook_page_id == page_id)
    if lead_status and lead_status != "all":
        stmt = stmt.where(CustomerContact.lead_status == lead_status.lower())
    if channel and channel != "all":
        stmt = stmt.where(CustomerContact.source_channel == channel.lower())

    rows = db.execute(
        stmt.order_by(CustomerContact.last_contacted_at.desc().nullslast()).limit(5000)
    ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Name", "Phone", "Email", "Address", "Channel", "Page", "Status", "Notes", "Last Contacted"])
    for r in rows:
        c = r.CustomerContact
        writer.writerow([
            _csv_safe(c.customer_name),
            _csv_safe(c.phone),
            _csv_safe(c.email),
            _csv_safe(c.address),
            _csv_safe(c.source_channel),
            _csv_safe(r.page_name),
            _csv_safe(c.lead_status),
            _csv_safe(c.notes),
            _csv_safe(c.last_contacted_at.isoformat() if c.last_contacted_at else ""),
        ])

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mj-customers.csv"'},
    )


@router.patch("/{customer_id}")
def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerContactUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update customer contact details, lead status, tags, or notes."""
    contact = db.scalar(select(CustomerContact).where(CustomerContact.id == customer_id))
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer contact not found.")
    if contact.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    fields = payload.model_fields_set
    if "customer_name" in fields and payload.customer_name is not None:
        contact.customer_name = payload.customer_name.strip()
    if "phone" in fields:
        contact.phone = (payload.phone or "").strip() or None
    if "email" in fields:
        contact.email = (payload.email or "").strip().lower() or None
    if "address" in fields:
        contact.address = (payload.address or "").strip() or None
    if "notes" in fields:
        contact.notes = (payload.notes or "").strip() or None
    if "tags" in fields and payload.tags is not None:
        clean_tags = [str(t).strip()[:40] for t in payload.tags if str(t).strip()][:12]
        contact.tags_json = json.dumps(clean_tags)
    if "lead_status" in fields and payload.lead_status is not None:
        ls = payload.lead_status.strip().lower()
        if ls not in ALLOWED_LEAD_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid lead status. Allowed: {', '.join(ALLOWED_LEAD_STATUSES)}.",
            )
        contact.lead_status = ls

    db.commit()
    db.refresh(contact)
    page_name = None
    if contact.facebook_page_id:
        page_name = db.scalar(
            select(FacebookPage.name).where(FacebookPage.id == contact.facebook_page_id)
        )
    return _serialize_contact(contact, page_name)


@router.delete("/{customer_id}")
def delete_customer(
    customer_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Delete a saved customer contact from the current workspace."""
    contact = db.scalar(select(CustomerContact).where(CustomerContact.id == customer_id))
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Customer contact not found.")
    if contact.workspace_id != current_user.workspace_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied.")

    db.delete(contact)
    db.commit()
    return {"deleted": True, "id": str(customer_id)}
