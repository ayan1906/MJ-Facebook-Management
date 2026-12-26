from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.customer_contact import CustomerContact

logger = logging.getLogger(__name__)

_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# Refuse to treat messages containing sensitive credentials/financial identifiers as contact leads
_SENSITIVE_SKIP_RE = re.compile(
    r"(?i)(?:\bsk-[A-Za-z0-9_-]{8,}|\bAIza[A-Za-z0-9_-]{12,}|\bpassword\b|\bpasswd\b|"
    r"\botp\b|\bcvv\b|\bpin\b|\bpassport\b|\bnid\b|পাসওয়ার্ড|পাসওয়ার্ড|ওটিপি|এনআইডি|কার্ড\s*নাম্বার)"
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Bangladesh mobile numbers (013-019, optional +88 / +880 / 88 / 880, optional spaces/hyphens)
_BD_PHONE_RE = re.compile(r"(?<!\d)(?:\+?880?[\s-]?)?(0?1[3-9](?:[\s-]?\d){8})(?!\d)")

# General international E.164-like phone numbers (10-15 digits with leading +)
_INTL_PHONE_RE = re.compile(r"(?<!\w)(\+[1-9](?:[\s-]?\d){8,14})(?!\d)")

# Labeled address lines only (never guess random city names out of context)
_ADDRESS_RE = re.compile(
    r"(?im)(?:^|[,\n|]\s*)(?:address|addr|delivery\s*address|shipping\s*address|location|ঠিকানা|এড্রেস|ডেলিভারি\s*ঠিকানা|বাসা)\s*[:=-]\s*([^\n|]{4,220})"
)

# Simple 16-digit card pattern guard
_CARD_LIKE_RE = re.compile(r"(?<!\d)(?:\d{4}[\s-]?){3}\d{4}(?!\d)")


@dataclass(frozen=True, slots=True)
class ExtractedContact:
    phone: str | None = None
    email: str | None = None
    address: str | None = None

    @property
    def has_any(self) -> bool:
        return bool(self.phone or self.email or self.address)


def _normalize_digits(text: str) -> str:
    return text.translate(_BANGLA_DIGITS)


def _extract_phone(normalized_text: str) -> str | None:
    if _CARD_LIKE_RE.search(normalized_text):
        return None
    bd_match = _BD_PHONE_RE.search(normalized_text)
    if bd_match:
        digits = re.sub(r"\D", "", bd_match.group(1))
        if len(digits) == 10 and digits.startswith("1"):
            digits = "0" + digits
        if len(digits) == 11 and digits.startswith("01"):
            return digits
    intl_match = _INTL_PHONE_RE.search(normalized_text)
    if intl_match:
        compact = "+" + re.sub(r"\D", "", intl_match.group(1))
        digit_count = len(compact) - 1
        if 10 <= digit_count <= 15:
            return compact
    return None


def _extract_email(text: str) -> str | None:
    match = _EMAIL_RE.search(text)
    if not match:
        return None
    email = match.group(0).strip().lower().rstrip(".,;")
    return email[:180] if email else None


def _extract_address(text: str) -> str | None:
    match = _ADDRESS_RE.search(text)
    if not match:
        return None
    addr = " ".join(match.group(1).split()).strip(" ,.-:;|")
    if len(addr) < 4:
        return None
    return addr[:300]


def extract_contact_details(text: str | None) -> ExtractedContact:
    """Extract volunteered phone, email, and labeled address deterministically (0 AI tokens)."""
    raw = (text or "").strip()
    if not raw or len(raw) < 5:
        return ExtractedContact()
    if _SENSITIVE_SKIP_RE.search(raw):
        return ExtractedContact()

    normalized = _normalize_digits(raw)
    if _CARD_LIKE_RE.search(normalized):
        return ExtractedContact()
    phone = _extract_phone(normalized)
    email = _extract_email(raw)
    address = _extract_address(raw)
    return ExtractedContact(phone=phone, email=email, address=address)


def upsert_customer_contact_from_event(
    db: Session,
    *,
    workspace_id: uuid.UUID,
    facebook_page_id: uuid.UUID | None,
    external_user_id: str | None,
    customer_name: str | None,
    message_text: str | None,
    source_channel: str,
    source_ref_id: str | None = None,
    contacted_at: datetime | None = None,
) -> CustomerContact | None:
    """Extract and upsert customer contact details safely (non-blocking, duplicate-safe)."""
    extracted = extract_contact_details(message_text)
    if not extracted.has_any:
        return None

    now = contacted_at or datetime.now(timezone.utc)
    ext_id = (external_user_id or "").strip() or None
    safe_name = " ".join((customer_name or "").split()).strip()[:150] or "Facebook Customer"

    existing: CustomerContact | None = None
    if ext_id:
        existing = db.scalar(
            select(CustomerContact).where(
                CustomerContact.workspace_id == workspace_id,
                CustomerContact.facebook_page_id == facebook_page_id,
                CustomerContact.external_user_id == ext_id,
            )
        )
    if existing is None and extracted.phone:
        existing = db.scalar(
            select(CustomerContact).where(
                CustomerContact.workspace_id == workspace_id,
                CustomerContact.facebook_page_id == facebook_page_id,
                CustomerContact.phone == extracted.phone,
            )
        )
    if existing is None and extracted.email:
        existing = db.scalar(
            select(CustomerContact).where(
                CustomerContact.workspace_id == workspace_id,
                CustomerContact.facebook_page_id == facebook_page_id,
                CustomerContact.email == extracted.email,
            )
        )

    if existing is not None:
        changed = False
        if extracted.phone and existing.phone != extracted.phone:
            existing.phone = extracted.phone
            changed = True
        if extracted.email and existing.email != extracted.email:
            existing.email = extracted.email
            changed = True
        if extracted.address and existing.address != extracted.address:
            existing.address = extracted.address
            changed = True
        if safe_name not in {"Facebook Customer", "Facebook User", "Messenger User"} and existing.customer_name in {
            "Facebook Customer",
            "Facebook User",
            "Messenger User",
        }:
            existing.customer_name = safe_name
            changed = True
        if not existing.external_user_id and ext_id:
            existing.external_user_id = ext_id
            changed = True
        existing.last_contacted_at = now
        existing.source_channel = source_channel
        if source_ref_id:
            existing.source_ref_id = source_ref_id[:128]
        db.commit()
        if changed:
            logger.info(
                "customer_contact_updated workspace=%s channel=%s has_phone=%s has_email=%s has_addr=%s",
                workspace_id,
                source_channel,
                bool(existing.phone),
                bool(existing.email),
                bool(existing.address),
            )
        return existing

    contact = CustomerContact(
        workspace_id=workspace_id,
        facebook_page_id=facebook_page_id,
        external_user_id=ext_id,
        customer_name=safe_name,
        phone=extracted.phone,
        email=extracted.email,
        address=extracted.address,
        source_channel=source_channel,
        source_ref_id=(source_ref_id or "")[:128] or None,
        lead_status="new",
        last_contacted_at=now,
    )
    db.add(contact)
    db.commit()
    db.refresh(contact)
    logger.info(
        "customer_contact_captured workspace=%s channel=%s has_phone=%s has_email=%s has_addr=%s",
        workspace_id,
        source_channel,
        bool(contact.phone),
        bool(contact.email),
        bool(contact.address),
    )
    return contact
