import base64
from io import BytesIO
import uuid

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.knowledge import router as knowledge_router
from app.core.config import get_settings
from app.core.encryption import encrypt_token
from app.core.security import get_current_user
from app.database.base import Base
from app.database.session import get_db
from app.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeItem,
    ReplySetting,
    User,
    Workspace,
    WorkspaceAICredential,
    WorkspaceMembership,
)
from app.services import knowledge_rag_service as rag
from app.services import knowledge_storage
from app.services.embedding_service import EmbeddingProviderError, resolve_workspace_embedding_config


def _make_minimal_pdf(text: str) -> bytes:
    """Create a valid minimal single-page PDF containing extractable ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >> endobj\n",
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]
    buf = BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return buf.getvalue()


@pytest.fixture()
def kb_env(tmp_path, monkeypatch):
    def _block_real_storage_http(*_args, **_kwargs):
        raise AssertionError("Real Supabase Storage HTTP requests are blocked in kb_env tests.")

    monkeypatch.setenv("KNOWLEDGE_STORAGE_BACKEND", "local")
    monkeypatch.setenv("PRIVATE_KNOWLEDGE_STORAGE_DIR", str(tmp_path / "private_pdfs"))
    get_settings.cache_clear()
    monkeypatch.setattr(knowledge_storage.httpx, "Client", _block_real_storage_http)
    assert get_settings().knowledge_storage_backend == "local"
    assert knowledge_storage.resolve_storage_backend() == "local"

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    with SessionLocal() as db:
        ws_a = Workspace(name="Shop A", slug="shop-a", status="active")
        ws_b = Workspace(name="Shop B", slug="shop-b", status="active")
        db.add_all([ws_a, ws_b])
        db.flush()

        owner_a = User(
            workspace_id=ws_a.id,
            supabase_user_id=uuid.uuid4(),
            email="a@test.local",
            full_name="Owner A",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        viewer_a = User(
            workspace_id=ws_a.id,
            supabase_user_id=uuid.uuid4(),
            email="va@test.local",
            full_name="Viewer A",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        owner_b = User(
            workspace_id=ws_b.id,
            supabase_user_id=uuid.uuid4(),
            email="b@test.local",
            full_name="Owner B",
            role="customer_admin",
            status="active",
            is_active=True,
        )
        db.add_all([owner_a, viewer_a, owner_b])
        db.flush()

        db.add_all([
            WorkspaceMembership(workspace_id=ws_a.id, user_id=owner_a.id, role="OWNER", status="active"),
            WorkspaceMembership(workspace_id=ws_a.id, user_id=viewer_a.id, role="VIEWER", status="active"),
            WorkspaceMembership(workspace_id=ws_b.id, user_id=owner_b.id, role="OWNER", status="active"),
            ReplySetting(workspace_id=ws_a.id, active_ai_provider="gemini"),
            ReplySetting(workspace_id=ws_b.id, active_ai_provider="xkiro"),
            WorkspaceAICredential(
                workspace_id=ws_a.id,
                provider="gemini",
                encrypted_api_key=encrypt_token("FAKE_GEMINI_KEY_FOR_TEST"),
                selected_model="gemini-2.5-flash",
            ),
            WorkspaceAICredential(
                workspace_id=ws_b.id,
                provider="xkiro",
                encrypted_api_key=encrypt_token("FAKE_XKIRO_KEY_FOR_TEST"),
                selected_model="qwen/qwen3-max:free",
            ),
        ])
        db.commit()
        ids = {
            "ws_a": ws_a.id,
            "ws_b": ws_b.id,
            "owner_a": owner_a.id,
            "viewer_a": viewer_a.id,
            "owner_b": owner_b.id,
        }

    app = FastAPI()
    app.include_router(knowledge_router, prefix="/api/v1")
    active = {"user_id": ids["owner_a"]}

    def override_get_db():
        with SessionLocal() as db:
            yield db

    def override_user():
        with SessionLocal() as db:
            return db.get(User, active["user_id"])

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = override_user

    try:
        yield {"client": TestClient(app), "active": active, "ids": ids, "SessionLocal": SessionLocal}
    finally:
        engine.dispose()
        get_settings.cache_clear()


def test_kb_env_forces_local_storage_and_blocks_supabase_http(kb_env):
    assert get_settings().knowledge_storage_backend == "local"
    assert knowledge_storage.resolve_storage_backend() == "local"
    with pytest.raises(AssertionError, match="blocked"):
        knowledge_storage.httpx.Client()


def test_chunk_text_overlap_and_pdf_extraction():
    pdf_bytes = _make_minimal_pdf("Inside Dhaka delivery charge is 80 BDT and takes 24 hours.")
    extracted = rag.extract_text_from_pdf(pdf_bytes)
    assert "Dhaka delivery charge is 80 BDT" in extracted

    long_text = " ".join([f"Sentence{i} policy detail." for i in range(80)])
    chunks = rag.chunk_text(long_text, chunk_size=200, chunk_overlap=40)
    assert len(chunks) >= 3
    assert all(len(c) <= 240 for c in chunks)


def test_xkiro_not_supported_for_embeddings_no_fake_fallback(kb_env):
    with kb_env["SessionLocal"]() as db:
        with pytest.raises(EmbeddingProviderError) as exc_info:
            resolve_workspace_embedding_config(db, kb_env["ids"]["ws_b"])
        assert "xkiro" in str(exc_info.value).lower()


def test_manual_crud_pdf_rag_retrieval_isolation_and_delete(kb_env, monkeypatch):
    client = kb_env["client"]
    active = kb_env["active"]
    SessionLocal = kb_env["SessionLocal"]

    def fake_embed(_config, texts):
        vecs = []
        for t in texts:
            low = t.lower()
            if "delivery" in low or "dhaka" in low:
                vecs.append([1.0, 0.0, 0.0])
            elif "refund" in low or "return" in low:
                vecs.append([0.0, 1.0, 0.0])
            else:
                vecs.append([0.0, 0.0, 1.0])
        return vecs

    monkeypatch.setattr(rag, "generate_embeddings", fake_embed)

    # Reject non-PDF and fake PDF bytes
    assert (
        client.post(
            "/api/v1/knowledge/documents/upload",
            json={"filename": "notes.txt", "content_type": "text/plain", "file_base64": base64.b64encode(b"hi").decode()},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/knowledge/documents/upload",
            json={"filename": "fake.pdf", "content_type": "application/pdf", "file_base64": base64.b64encode(b"not a pdf").decode()},
        ).status_code
        == 400
    )

    # Manual item creation & indexing
    r_item = client.post(
        "/api/v1/knowledge/items",
        json={
            "category": "delivery",
            "title": "Dhaka Delivery",
            "content": "Inside Dhaka delivery is 80 BDT.",
            "price_label": "80 BDT",
        },
    )
    assert r_item.status_code == 201
    item_id = r_item.json()["id"]
    assert r_item.json()["chunk_count"] == 1
    assert r_item.json().get("index_warning") is None

    # Upload real minimal PDF
    pdf_b64 = base64.b64encode(_make_minimal_pdf("Return and refund window is 7 days for unused items.")).decode()
    r_doc = client.post(
        "/api/v1/knowledge/documents/upload",
        json={"title": "Policy PDF", "filename": "policy.pdf", "content_type": "application/pdf", "file_base64": pdf_b64},
    )
    assert r_doc.status_code == 201
    doc_body = r_doc.json()
    assert doc_body["status"] == "completed"
    assert doc_body["chunk_count"] == 1
    assert doc_body["embedding_provider"] == "gemini"
    doc_id = doc_body["id"]

    # Retrieve semantic match (delivery query returns manual Dhaka Delivery, not unrelated)
    r_ret = client.post(
        "/api/v1/knowledge/retrieve",
        json={"query": "What is the Dhaka delivery charge?", "top_k": 3, "threshold": 0.5},
    )
    assert r_ret.status_code == 200
    results = r_ret.json()["results"]
    assert len(results) == 1
    assert results[0]["title"] == "Dhaka Delivery"

    # Retrieve PDF chunk
    r_ret_pdf = client.post(
        "/api/v1/knowledge/retrieve",
        json={"query": "What is your refund policy?", "top_k": 3, "threshold": 0.5},
    )
    assert r_ret_pdf.status_code == 200
    assert r_ret_pdf.json()["results"][0]["source_type"] == "pdf"
    assert r_ret_pdf.json()["results"][0]["title"] == "Policy PDF"

    # VIEWER can read/retrieve, cannot mutate (403)
    active["user_id"] = kb_env["ids"]["viewer_a"]
    assert client.get("/api/v1/knowledge/items").status_code == 200
    assert client.post("/api/v1/knowledge/items", json={"title": "No", "content": "No"}).status_code == 403
    assert client.delete(f"/api/v1/knowledge/documents/{doc_id}").status_code == 403

    # Workspace B cannot see WS A's data or delete it; PDF upload without embedding key marks failed honestly
    active["user_id"] = kb_env["ids"]["owner_b"]
    assert client.get("/api/v1/knowledge/items").json()["items"] == []
    assert client.get("/api/v1/knowledge/documents").json()["items"] == []
    assert client.post("/api/v1/knowledge/retrieve", json={"query": "delivery"}).json()["results"] == []
    assert client.delete(f"/api/v1/knowledge/documents/{doc_id}").status_code == 404

    # Workspace B (XKIRO-only, no embedding key) indexes honestly using lexical keyword search (no fake vectors!)
    r_lex_doc = client.post(
        "/api/v1/knowledge/documents/upload",
        json={"title": "XKIRO Keyword PDF", "filename": "x.pdf", "content_type": "application/pdf", "file_base64": pdf_b64},
    )
    assert r_lex_doc.status_code == 201
    lex_body = r_lex_doc.json()
    assert lex_body["status"] == "completed"
    assert lex_body["chunk_count"] == 1
    assert lex_body["embedding_provider"] == "lexical"
    assert lex_body["embedding_model"] == "keyword-v1"
    with SessionLocal() as db:
        ws_b_chunks = db.scalars(
            select(KnowledgeChunk).where(KnowledgeChunk.document_id == uuid.UUID(lex_body["id"]))
        ).all()
        assert len(ws_b_chunks) == 1
        assert ws_b_chunks[0].embedding_json is None

    # Keyword retrieval finds WS B's own PDF and ignores unrelated queries; still isolated from WS A
    r_lex_hit = client.post("/api/v1/knowledge/retrieve", json={"query": "refund policy", "top_k": 3, "threshold": 0.35})
    assert r_lex_hit.status_code == 200
    assert r_lex_hit.json()["retrieval_mode"] == "keyword"
    assert len(r_lex_hit.json()["results"]) == 1
    assert r_lex_hit.json()["results"][0]["title"] == "XKIRO Keyword PDF"
    assert r_lex_hit.json()["results"][0]["match_mode"] == "keyword"
    assert client.post("/api/v1/knowledge/retrieve", json={"query": "winter jackets"}).json()["results"] == []

    # Delete WS A doc removes DB row, chunks, and private file
    active["user_id"] = kb_env["ids"]["owner_a"]
    with SessionLocal() as db:
        storage_key = db.get(KnowledgeDocument, uuid.UUID(doc_id)).storage_key
        pdf_path = rag._resolve_storage_path(storage_key)
        assert pdf_path.is_file()

    assert client.delete(f"/api/v1/knowledge/documents/{doc_id}").status_code == 200
    assert not pdf_path.is_file()
    with SessionLocal() as db:
        assert db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == uuid.UUID(doc_id))).all() == []

    # Delete WS A manual item cascades chunks
    assert client.delete(f"/api/v1/knowledge/items/{item_id}").status_code == 200
    with SessionLocal() as db:
        assert db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.knowledge_item_id == uuid.UUID(item_id))).all() == []


def test_rag_context_injection_fallback_reindex_and_orphan_cleanup(kb_env, monkeypatch):
    from types import SimpleNamespace
    from app.services import ai_reply_service

    client = kb_env["client"]
    SessionLocal = kb_env["SessionLocal"]

    def fake_embed(_config, texts):
        vecs = []
        for t in texts:
            low = t.lower()
            if "warranty" in low:
                vecs.append([1.0, 0.0, 0.0])
            else:
                vecs.append([0.0, 1.0, 0.0])
        return vecs

    monkeypatch.setattr(rag, "generate_embeddings", fake_embed)

    # Upload PDF and re-index it (no duplicate chunks created)
    pdf_b64 = base64.b64encode(_make_minimal_pdf("Standard warranty is 12 months on electronics.")).decode()
    r_doc = client.post(
        "/api/v1/knowledge/documents/upload",
        json={"title": "Warranty PDF", "filename": "warranty.pdf", "content_type": "application/pdf", "file_base64": pdf_b64},
    )
    assert r_doc.status_code == 201
    doc_id = r_doc.json()["id"]
    r_re = client.post(f"/api/v1/knowledge/documents/{doc_id}/reindex")
    assert r_re.status_code == 200
    assert r_re.json()["status"] == "completed"
    assert r_re.json()["chunk_count"] == 1
    with SessionLocal() as db:
        assert len(db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == uuid.UUID(doc_id))).all()) == 1

    # Capture system_instruction injected into AI provider adapter
    captured_prompts = []

    class FakeAdapter:
        async def generate_reply(self, *, system_instruction, **_kw):
            captured_prompts.append(system_instruction or "")
            return SimpleNamespace(text="Warranty is 12 months.", provider="gemini", model="gemini-2.5-flash", usage={})

    monkeypatch.setattr(ai_reply_service, "get_provider_adapter", lambda _prov: FakeAdapter())

    with SessionLocal() as db:
        res_hit = ai_reply_service.generate_ai_reply_for_channel(
            db,
            workspace_id=kb_env["ids"]["ws_a"],
            channel="messenger",
            user_message="What is the warranty period?",
            page_name="Shop A",
        )
        assert res_hit.ok is True
        assert "Warranty PDF" in captured_prompts[-1]
        assert "12 months" in captured_prompts[-1]

        # Missing/unrelated query falls back cleanly with NO fabricated context block
        res_miss = ai_reply_service.generate_ai_reply_for_channel(
            db,
            workspace_id=kb_env["ids"]["ws_a"],
            channel="messenger",
            user_message="Do you sell winter jackets?",
            page_name="Shop A",
        )
        assert res_miss.ok is True
        assert "Verified workspace knowledge" not in captured_prompts[-1]

    # Simulate DB commit failure on upload -> private PDF file is deleted (no orphan!)
    storage_dir = rag.get_private_storage_root()
    before_files = set(storage_dir.rglob("*.pdf"))
    from sqlalchemy.orm import Session
    orig_session_commit = Session.commit
    failed_once = {"done": False}

    def flaky_commit(self):
        if not failed_once["done"] and any(isinstance(o, KnowledgeDocument) for o in self.new):
            failed_once["done"] = True
            raise RuntimeError("simulated db commit failure")
        return orig_session_commit(self)

    monkeypatch.setattr(Session, "commit", flaky_commit)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/v1/knowledge/documents/upload",
            json={"title": "Orphan Test", "filename": "orphan.pdf", "content_type": "application/pdf", "file_base64": pdf_b64},
        )
    monkeypatch.setattr(Session, "commit", orig_session_commit)
    after_files = set(storage_dir.rglob("*.pdf"))
    assert after_files == before_files
