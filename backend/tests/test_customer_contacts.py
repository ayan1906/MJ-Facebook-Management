from datetime import datetime, timezone
import json
import uuid

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.main import app as fastapi_app
import app.models  # noqa: F401
from app.models.customer_contact import CustomerContact
from app.models.facebook_page import FacebookPage
from app.models.reply_setting import ReplySetting
from app.models.user import User
from app.models.workspace import Workspace
from app.services import comment_automation_service, messenger_automation_service
from app.services.contact_capture_service import extract_contact_details


@pytest.fixture()
def cc_db(monkeypatch):
    monkeypatch.setenv("META_TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("META_APP_SECRET", "test-app-secret-cc")
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    yield SessionLocal

    Base.metadata.drop_all(engine)
    engine.dispose()
    get_settings.cache_clear()


def _seed(db, name="WS CC", fb_page_id="pg_cc_1"):
    ws = Workspace(name=name, slug=f"{name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:6]}")
    db.add(ws)
    db.flush()
    user = User(supabase_user_id=uuid.uuid4(), workspace_id=ws.id, email=f"{uuid.uuid4().hex[:6]}@ex.com", role="customer")
    db.add(user)
    db.add(ReplySetting(workspace_id=ws.id, comment_auto_reply=False, messenger_auto_reply=False))
    page = FacebookPage(
        workspace_id=ws.id,
        fb_page_id=fb_page_id,
        name="MJ Store",
        is_connected=True,
        connection_status="connected",
        token_is_valid=True,
        encrypted_page_access_token=encrypt_token("EAAG_CC_FAKE"),
        granted_permissions=json.dumps(["pages_show_list", "pages_messaging", "pages_manage_metadata"]),
        webhook_subscribed=True,
        webhook_subscribed_fields=json.dumps(["feed", "messages"]),
    )
    db.add(page)
    db.commit()
    return ws, user, page


def test_extract_contact_details_variants_and_safety():
    # BD phone + email + labeled address
    e1 = extract_contact_details("Amar number +880 1712-345678, email Rahim@Example.COM\nAddress: Mirpur 10, Dhaka")
    assert e1.phone == "01712345678"
    assert e1.email == "rahim@example.com"
    assert e1.address == "Mirpur 10, Dhaka"

    # Bangla digits + Bangla address label
    e2 = extract_contact_details("ফোনঃ ০১৮১১-২২৩৩৪৪\nঠিকানা: উত্তরা সেক্টর ৭, ঢাকা")
    assert e2.phone == "01811223344"
    assert e2.address == "উত্তরা সেক্টর ৭, ঢাকা"

    # Sensitive messages MUST be skipped
    assert not extract_contact_details("My password is 01712345678 a@b.com").has_any
    assert not extract_contact_details("OTP 123456 phone 01712345678").has_any
    assert not extract_contact_details("card 4111 1111 1111 1111 test@ex.com").has_any
    assert not extract_contact_details("Just saying hello!").has_any


def test_messenger_and_comment_capture_dedup_and_merge(cc_db):
    with cc_db() as db:
        ws, _, page = _seed(db)
        now = datetime.now(timezone.utc)

        # First Messenger message shares phone
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "psid_lead_1",
                "meta_message_id": "mid_lead_1",
                "message_type": "text",
                "text": "Call me at 01799887766",
                "event_timestamp": now,
            },
            enrich_profile=False,
        )
        # Second Messenger message from SAME customer adds email + address (must MERGE, no duplicate!)
        messenger_automation_service.process_messenger_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "verb": "message",
                "psid": "psid_lead_1",
                "meta_message_id": "mid_lead_2",
                "message_type": "text",
                "text": "Email: lead@shop.com, address: Dhanmondi 27",
                "event_timestamp": now,
            },
            enrich_profile=False,
        )

        # Comment from another user shares Bangla phone
        comment_automation_service.process_comment_event(
            db,
            {
                "fb_page_id": page.fb_page_id,
                "fb_comment_id": "c_lead_1",
                "verb": "add",
                "sender_id": "u_cmt_1",
                "sender_name": "Karim",
                "message": "আমার নাম্বার ০১৯১১০০২২৩৩",
            },
            enrich_from_meta=False,
        )

        contacts = db.scalars(select(CustomerContact).where(CustomerContact.workspace_id == ws.id)).all()
        assert len(contacts) == 2

        by_ext = {c.external_user_id: c for c in contacts}
        lead1 = by_ext["psid_lead_1"]
        assert lead1.phone == "01799887766"
        assert lead1.email == "lead@shop.com"
        assert lead1.address == "Dhanmondi 27"
        assert lead1.source_channel == "messenger"

        lead2 = by_ext["u_cmt_1"]
        assert lead2.phone == "01911002233"
        assert lead2.customer_name == "Karim"
        assert lead2.source_channel == "comment"


def test_customers_api_crud_isolation_and_csv_safety(cc_db):
    with cc_db() as db:
        ws_a, user_a, page_a = _seed(db, name="WS A", fb_page_id="pg_a")
        ws_b, user_b, page_b = _seed(db, name="WS B", fb_page_id="pg_b")

        c_a = CustomerContact(
            workspace_id=ws_a.id,
            facebook_page_id=page_a.id,
            customer_name="=CMD() Evil",
            phone="01711112222",
            email="a@example.com",
            source_channel="messenger",
            lead_status="new",
        )
        c_b = CustomerContact(
            workspace_id=ws_b.id,
            facebook_page_id=page_b.id,
            customer_name="User B",
            phone="01811112222",
            source_channel="comment",
            lead_status="new",
        )
        db.add_all([c_a, c_b])
        db.commit()

        fastapi_app.dependency_overrides[get_db] = lambda: db
        fastapi_app.dependency_overrides[get_current_user] = lambda: user_a
        try:
            client = TestClient(fastapi_app)
            r_list = client.get("/api/v1/customers")
            assert r_list.status_code == 200
            assert r_list.json()["total"] == 1
            assert r_list.json()["items"][0]["phone"] == "01711112222"

            # Update own contact
            r_upd = client.patch(f"/api/v1/customers/{c_a.id}", json={"lead_status": "qualified", "notes": "Call tomorrow"})
            assert r_upd.status_code == 200
            assert r_upd.json()["lead_status"] == "qualified"
            assert r_upd.json()["notes"] == "Call tomorrow"

            # Cannot access/delete other workspace contact
            assert client.patch(f"/api/v1/customers/{c_b.id}", json={"notes": "hack"}).status_code == 403
            assert client.delete(f"/api/v1/customers/{c_b.id}").status_code == 403

            # CSV export neutralizes formula injection
            r_csv = client.get("/api/v1/customers/export")
            assert r_csv.status_code == 200
            assert "'=CMD() Evil" in r_csv.text

            # Delete own contact
            assert client.delete(f"/api/v1/customers/{c_a.id}").status_code == 200
            assert client.get("/api/v1/customers").json()["total"] == 0
        finally:
            fastapi_app.dependency_overrides.clear()
