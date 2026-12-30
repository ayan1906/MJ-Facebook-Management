import logging
import uuid

import httpx
import pytest

from app.core.config import get_settings
from app.services import knowledge_storage as storage

SERVICE_SECRET = "sb_secret_TEST_ONLY_9988776655443322"
SUPABASE_URL = "https://proj-test.supabase.co"
BUCKET = "mj-private-knowledge"


class _FakeResp:
    def __init__(self, status_code: int, content: bytes = b""):
        self.status_code = status_code
        self.content = content


@pytest.fixture()
def supa_env(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "knowledge_storage_backend", "supabase")
    monkeypatch.setattr(settings, "supabase_url", SUPABASE_URL)
    monkeypatch.setattr(settings, "supabase_service_role_key", SERVICE_SECRET)
    monkeypatch.setattr(settings, "supabase_knowledge_bucket", BUCKET)
    return settings


def test_supabase_upload_download_delete_and_404_idempotency(supa_env, monkeypatch):
    ws_id = uuid.uuid4()
    pdf_bytes = b"%PDF-1.4 sample content"
    calls = []

    class FakeClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, url, *, headers, content):
            calls.append(("POST", url, headers, content))
            return _FakeResp(200)

        def get(self, url, *, headers):
            calls.append(("GET", url, headers))
            return _FakeResp(200, pdf_bytes)

        def delete(self, url, *, headers):
            calls.append(("DELETE", url, headers))
            return _FakeResp(404 if len(calls) >= 4 else 200)

    monkeypatch.setattr(storage.httpx, "Client", FakeClient)

    key = storage.save_private_pdf(ws_id, pdf_bytes)
    assert key.startswith(f"ws_{ws_id.hex}/") and key.endswith(".pdf")
    assert calls[0][0] == "POST"
    assert calls[0][1] == f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{key}"
    assert calls[0][2]["Authorization"] == f"Bearer {SERVICE_SECRET}"
    assert calls[0][2]["apikey"] == SERVICE_SECRET
    assert calls[0][2]["x-upsert"] == "false"

    downloaded = storage.read_private_pdf(key, workspace_id=ws_id)
    assert downloaded == pdf_bytes
    assert calls[1][0] == "GET"
    assert calls[1][1] == f"{SUPABASE_URL}/storage/v1/object/authenticated/{BUCKET}/{key}"

    # Delete 200 and Delete 404 both succeed idempotently
    storage.delete_private_pdf(key, workspace_id=ws_id)
    storage.delete_private_pdf(key, workspace_id=ws_id)
    assert calls[2][0] == "DELETE"
    assert calls[3][0] == "DELETE"


def test_invalid_object_key_and_cross_workspace_rejected(supa_env, monkeypatch):
    ws_a = uuid.uuid4()
    ws_b = uuid.uuid4()
    called = False

    class ShouldNotCallClient:
        def __init__(self, **_kw):
            nonlocal called
            called = True

    monkeypatch.setattr(storage.httpx, "Client", ShouldNotCallClient)

    for bad_key in ("../etc/passwd", "ws_notuuid/file.pdf", f"ws_{ws_a.hex}/bad.txt", f"ws_{ws_a.hex}/../x.pdf"):
        with pytest.raises(storage.KnowledgeStorageError):
            storage.read_private_pdf(bad_key, workspace_id=ws_a)
        with pytest.raises(storage.KnowledgeStorageError):
            storage.delete_private_pdf(bad_key, workspace_id=ws_a)

    key_a = storage.generate_object_key(ws_a)
    with pytest.raises(storage.KnowledgeStorageError) as read_exc:
        storage.read_private_pdf(key_a, workspace_id=ws_b)
    assert read_exc.value.category == "workspace_mismatch"

    with pytest.raises(storage.KnowledgeStorageError) as del_exc:
        storage.delete_private_pdf(key_a, workspace_id=ws_b)
    assert del_exc.value.category == "workspace_mismatch"
    assert called is False


def test_missing_credentials_in_explicit_supabase_mode_fails_clearly(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "knowledge_storage_backend", "supabase")
    monkeypatch.setattr(settings, "supabase_url", "")
    monkeypatch.setattr(settings, "supabase_service_role_key", "")

    def _block_http(*_a, **_kw):
        raise AssertionError("Real Supabase HTTP requests are blocked in this test.")

    monkeypatch.setattr(storage.httpx, "Client", _block_http)

    with pytest.raises(storage.KnowledgeStorageError) as exc_info:
        storage.save_private_pdf(uuid.uuid4(), b"%PDF-1.4 hi")
    assert exc_info.value.category == "missing_credentials"


@pytest.mark.parametrize("status_code", [401, 403, 500])
def test_http_errors_sanitized_and_secret_never_logged(supa_env, monkeypatch, caplog, status_code):
    ws_id = uuid.uuid4()

    class ErrClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, *_a, **_kw):
            return _FakeResp(status_code)

        def get(self, *_a, **_kw):
            return _FakeResp(status_code)

    monkeypatch.setattr(storage.httpx, "Client", ErrClient)

    with caplog.at_level(logging.WARNING, logger="app.services.knowledge_storage"):
        with pytest.raises(storage.KnowledgeStorageError) as up_exc:
            storage.save_private_pdf(ws_id, b"%PDF-1.4 x")
        assert SERVICE_SECRET not in str(up_exc.value)

        with pytest.raises(storage.KnowledgeStorageError) as dl_exc:
            storage.read_private_pdf(storage.generate_object_key(ws_id), workspace_id=ws_id)
        assert SERVICE_SECRET not in str(dl_exc.value)

    for rec in caplog.records:
        assert SERVICE_SECRET not in rec.getMessage()


def test_upload_timeout_attempts_cleanup_and_sanitizes_error(supa_env, monkeypatch):
    ws_id = uuid.uuid4()
    deleted_urls = []

    class TimeoutClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, *_a, **_kw):
            raise httpx.ReadTimeout(f"timeout leaking {SERVICE_SECRET}")

        def delete(self, url, *, headers):
            assert headers["Authorization"] == f"Bearer {SERVICE_SECRET}"
            deleted_urls.append(url)
            return _FakeResp(204)

    monkeypatch.setattr(storage.httpx, "Client", TimeoutClient)

    with pytest.raises(storage.KnowledgeStorageError) as exc_info:
        storage.save_private_pdf(ws_id, b"%PDF-1.4 timeout")

    assert exc_info.value.category == "storage_timeout"
    assert SERVICE_SECRET not in str(exc_info.value)
    assert len(deleted_urls) == 1
    assert f"/storage/v1/object/{BUCKET}/ws_{ws_id.hex}/" in deleted_urls[0]


def test_local_backend_regression(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "knowledge_storage_backend", "local")
    monkeypatch.setenv("PRIVATE_KNOWLEDGE_STORAGE_DIR", str(tmp_path / "local_pdfs"))

    def _block_http(*_a, **_kw):
        raise AssertionError("Real Supabase HTTP requests are blocked in local backend test.")

    monkeypatch.setattr(storage.httpx, "Client", _block_http)
    assert storage.resolve_storage_backend() == "local"

    ws_id = uuid.uuid4()
    payload = b"%PDF-1.4 local test"
    key = storage.save_private_pdf(ws_id, payload)
    assert storage.read_private_pdf(key, workspace_id=ws_id) == payload
    storage.delete_private_pdf(key, workspace_id=ws_id)
    with pytest.raises(storage.KnowledgeStorageError) as exc_info:
        storage.read_private_pdf(key, workspace_id=ws_id)
    assert exc_info.value.category == "not_found"


def test_failed_db_commit_cleans_up_supabase_object(supa_env, monkeypatch):
    import base64
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.api.v1.knowledge import router as kb_router
    from app.core.security import get_current_user
    from app.database.base import Base
    from app.database.session import get_db
    from app.models import KnowledgeDocument, User, Workspace, WorkspaceMembership

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with SessionLocal() as db:
        ws = Workspace(name="Supa WS", slug="supa-ws", status="active")
        db.add(ws)
        db.flush()
        u = User(
            workspace_id=ws.id,
            supabase_user_id=uuid.uuid4(),
            email="u@supa.test",
            full_name="Supa Owner",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        db.add(u)
        db.flush()
        db.add(WorkspaceMembership(workspace_id=ws.id, user_id=u.id, role="OWNER", status="active"))
        db.commit()
        user_id = u.id

    uploaded_urls = []
    deleted_urls = []

    class FakeClient:
        def __init__(self, **_kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def post(self, url, **_kw):
            uploaded_urls.append(url)
            return _FakeResp(201)

        def delete(self, url, **_kw):
            deleted_urls.append(url)
            return _FakeResp(200)

    monkeypatch.setattr(storage.httpx, "Client", FakeClient)
    orig_commit = Session.commit
    failed_once = {"done": False}

    def flaky_commit(self):
        if not failed_once["done"] and any(isinstance(o, KnowledgeDocument) for o in self.new):
            failed_once["done"] = True
            raise RuntimeError("simulated db error")
        return orig_commit(self)

    monkeypatch.setattr(Session, "commit", flaky_commit)

    app = FastAPI()
    app.include_router(kb_router, prefix="/api/v1")
    app.dependency_overrides[get_db] = lambda: (yield from _yield_db(SessionLocal))
    app.dependency_overrides[get_current_user] = lambda: _get_user(SessionLocal, User, user_id)

    client = TestClient(app)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/v1/knowledge/documents/upload",
            json={
                "filename": "test.pdf",
                "content_type": "application/pdf",
                "file_base64": base64.b64encode(b"%PDF-1.4 content").decode(),
            },
        )
    monkeypatch.setattr(Session, "commit", orig_commit)
    engine.dispose()

    assert len(uploaded_urls) == 1
    assert deleted_urls == uploaded_urls


def _yield_db(SessionLocal):
    with SessionLocal() as db:
        yield db


def _get_user(SessionLocal, user_cls, user_id):
    with SessionLocal() as db:
        return db.get(user_cls, user_id)
