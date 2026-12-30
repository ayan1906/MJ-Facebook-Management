"""Workspace-scoped AI Knowledge API (Manual entries, private PDF RAG, retrieval)."""

from __future__ import annotations

from typing import Any, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import (
    ROLE_ADMIN,
    ROLE_MODERATOR,
    ROLE_OWNER,
    WorkspaceRoleContext,
    require_workspace_role,
)
from app.core.security import get_current_user
from app.database.session import get_db
from app.models.knowledge import KnowledgeItem
from app.models.knowledge_rag import KNOWLEDGE_CATEGORIES, KnowledgeChunk, KnowledgeDocument
from app.models.user import User
from app.services.embedding_service import get_embedding_readiness
from app.services.knowledge_rag_service import (
    KnowledgeProcessingError,
    KnowledgeStorageError,
    delete_private_pdf,
    index_manual_knowledge_item,
    index_pdf_document,
    retrieve_relevant_knowledge,
    save_private_pdf,
    validate_and_decode_pdf,
)
from app.services.subscription_service import ensure_utc

router = APIRouter(
    prefix="/knowledge",
    tags=["knowledge"],
    dependencies=[Depends(get_current_user)],
)
require_knowledge_editor = require_workspace_role(ROLE_OWNER, ROLE_ADMIN, ROLE_MODERATOR)


class KnowledgeItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str = Field(default="custom", max_length=32)
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=12000)
    price_label: Optional[str] = Field(default=None, max_length=64)


class KnowledgeItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Optional[str] = Field(default=None, max_length=32)
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    content: Optional[str] = Field(default=None, min_length=1, max_length=12000)
    price_label: Optional[str] = Field(default=None, max_length=64)


class PdfUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=200)
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(default="application/pdf", max_length=80)
    file_base64: str = Field(min_length=1)


class RetrieveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=12)
    threshold: float = Field(default=0.35, ge=0.0, le=1.0)


def _serialize_item(item: KnowledgeItem, *, index_warning: str | None = None, chunk_count: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(item.id),
        "workspace_id": str(item.workspace_id),
        "category": item.category,
        "title": item.title,
        "content": item.content,
        "price_label": item.price_label,
        "created_at": ensure_utc(item.created_at).isoformat() if item.created_at else None,
        "updated_at": ensure_utc(item.updated_at).isoformat() if item.updated_at else None,
    }
    if chunk_count is not None:
        out["chunk_count"] = chunk_count
    if index_warning is not None:
        out["index_warning"] = index_warning
    return out


def _serialize_document(doc: KnowledgeDocument) -> dict[str, Any]:
    return {
        "id": str(doc.id),
        "workspace_id": str(doc.workspace_id),
        "title": doc.title,
        "filename": doc.filename,
        "content_type": doc.content_type,
        "file_size_bytes": doc.file_size_bytes,
        "sha256_hash": doc.sha256_hash,
        "status": doc.status,
        "error_message": doc.error_message,
        "chunk_count": doc.chunk_count,
        "embedding_provider": doc.embedding_provider,
        "embedding_model": doc.embedding_model,
        "indexed_at": ensure_utc(doc.indexed_at).isoformat() if doc.indexed_at else None,
        "created_at": ensure_utc(doc.created_at).isoformat() if doc.created_at else None,
        "updated_at": ensure_utc(doc.updated_at).isoformat() if doc.updated_at else None,
    }


@router.get("/overview")
def knowledge_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ws_id = current_user.workspace_id
    manual_count = int(
        db.scalar(
            select(func.count(KnowledgeItem.id)).where(
                KnowledgeItem.workspace_id == ws_id,
                KnowledgeItem.category != "ai_profile",
            )
        )
        or 0
    )
    doc_total = int(
        db.scalar(select(func.count(KnowledgeDocument.id)).where(KnowledgeDocument.workspace_id == ws_id)) or 0
    )
    doc_completed = int(
        db.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.workspace_id == ws_id,
                KnowledgeDocument.status == "completed",
            )
        )
        or 0
    )
    doc_failed = int(
        db.scalar(
            select(func.count(KnowledgeDocument.id)).where(
                KnowledgeDocument.workspace_id == ws_id,
                KnowledgeDocument.status == "failed",
            )
        )
        or 0
    )
    embedded_chunks = int(
        db.scalar(
            select(func.count(KnowledgeChunk.id)).where(
                KnowledgeChunk.workspace_id == ws_id,
                KnowledgeChunk.embedding_json.is_not(None),
            )
        )
        or 0
    )
    total_chunks = int(
        db.scalar(
            select(func.count(KnowledgeChunk.id)).where(KnowledgeChunk.workspace_id == ws_id)
        )
        or 0
    )
    keyword_chunks = max(0, total_chunks - embedded_chunks)
    embedding_info = get_embedding_readiness(db, ws_id)
    return {
        "manual_count": manual_count,
        "document_count": doc_total,
        "document_completed_count": doc_completed,
        "document_failed_count": doc_failed,
        "embedded_chunk_count": embedded_chunks,
        "keyword_chunk_count": keyword_chunks,
        "total_chunk_count": total_chunks,
        "retrieval_mode": "semantic" if embedding_info["ready"] else "keyword",
        "categories": list(KNOWLEDGE_CATEGORIES),
        "embedding": embedding_info,
    }


@router.get("/items")
def list_knowledge_items(
    category: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=120),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(KnowledgeItem).where(
        KnowledgeItem.workspace_id == current_user.workspace_id,
        KnowledgeItem.category != "ai_profile",
    )
    if category and category.strip().lower() != "all":
        cat = category.strip().lower()
        if cat not in KNOWLEDGE_CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid category. Use one of: {', '.join(KNOWLEDGE_CATEGORIES)}.",
            )
        stmt = stmt.where(KnowledgeItem.category == cat)
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                KnowledgeItem.title.ilike(term),
                KnowledgeItem.content.ilike(term),
                KnowledgeItem.price_label.ilike(term),
            )
        )
    rows = list(db.scalars(stmt.order_by(KnowledgeItem.updated_at.desc())).all())
    return {"items": [_serialize_item(r) for r in rows], "total": len(rows)}


@router.post("/items", status_code=status.HTTP_201_CREATED)
def create_knowledge_item(
    payload: KnowledgeItemCreate,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cat = (payload.category or "custom").strip().lower()
    if cat not in KNOWLEDGE_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid category. Use one of: {', '.join(KNOWLEDGE_CATEGORIES)}.",
        )
    title = payload.title.strip()
    content = payload.content.strip()
    if not title or not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title and content are required.")

    item = KnowledgeItem(
        workspace_id=ctx.workspace_id,
        category=cat,
        title=title,
        content=content,
        price_label=(payload.price_label or "").strip() or None,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    chunk_count, index_warning = index_manual_knowledge_item(db, item)
    return _serialize_item(item, chunk_count=chunk_count, index_warning=index_warning)


@router.patch("/items/{item_id}")
def update_knowledge_item(
    item_id: uuid.UUID,
    payload: KnowledgeItemUpdate,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.workspace_id == ctx.workspace_id,
            KnowledgeItem.category != "ai_profile",
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")

    fields = payload.model_fields_set
    if "category" in fields and payload.category is not None:
        cat = payload.category.strip().lower()
        if cat not in KNOWLEDGE_CATEGORIES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid category. Use one of: {', '.join(KNOWLEDGE_CATEGORIES)}.",
            )
        item.category = cat
    if "title" in fields and payload.title is not None:
        cleaned = payload.title.strip()
        if not cleaned:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Title cannot be empty.")
        item.title = cleaned
    if "content" in fields and payload.content is not None:
        cleaned = payload.content.strip()
        if not cleaned:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Content cannot be empty.")
        item.content = cleaned
    if "price_label" in fields:
        item.price_label = (payload.price_label or "").strip() or None

    db.commit()
    db.refresh(item)
    chunk_count, index_warning = index_manual_knowledge_item(db, item)
    return _serialize_item(item, chunk_count=chunk_count, index_warning=index_warning)


@router.delete("/items/{item_id}")
def delete_knowledge_item(
    item_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    item = db.scalar(
        select(KnowledgeItem).where(
            KnowledgeItem.id == item_id,
            KnowledgeItem.workspace_id == ctx.workspace_id,
            KnowledgeItem.category != "ai_profile",
        )
    )
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Knowledge item not found.")
    db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.workspace_id == ctx.workspace_id,
            KnowledgeChunk.knowledge_item_id == item.id,
        )
    )
    db.delete(item)
    db.commit()
    return {"deleted": True, "id": str(item_id)}


@router.get("/documents")
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None, max_length=120),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.workspace_id == current_user.workspace_id)
    if status_filter and status_filter.strip().lower() != "all":
        stmt = stmt.where(KnowledgeDocument.status == status_filter.strip().lower())
    if search and search.strip():
        term = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                KnowledgeDocument.title.ilike(term),
                KnowledgeDocument.filename.ilike(term),
            )
        )
    rows = list(db.scalars(stmt.order_by(KnowledgeDocument.created_at.desc())).all())
    return {"items": [_serialize_document(r) for r in rows], "total": len(rows)}


@router.post("/documents/upload", status_code=status.HTTP_201_CREATED)
def upload_pdf_document(
    payload: PdfUploadRequest,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        pdf_bytes, safe_name, sha256_hash = validate_and_decode_pdf(
            payload.filename,
            payload.content_type,
            payload.file_base64,
        )
    except KnowledgeProcessingError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        storage_key = save_private_pdf(ctx.workspace_id, pdf_bytes)
    except KnowledgeStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    doc = KnowledgeDocument(
        workspace_id=ctx.workspace_id,
        created_by_user_id=ctx.user_id,
        title=(payload.title or "").strip() or safe_name,
        filename=safe_name,
        content_type="application/pdf",
        file_size_bytes=len(pdf_bytes),
        sha256_hash=sha256_hash,
        storage_key=storage_key,
        status="pending",
    )
    db.add(doc)
    try:
        db.commit()
    except Exception:
        db.rollback()
        delete_private_pdf(storage_key, workspace_id=ctx.workspace_id)
        raise
    db.refresh(doc)

    doc = index_pdf_document(db, doc, pdf_bytes=pdf_bytes)
    return _serialize_document(doc)


@router.post("/documents/{document_id}/reindex")
def reindex_pdf_document(
    document_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.workspace_id == ctx.workspace_id,
        )
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    doc = index_pdf_document(db, doc)
    return _serialize_document(doc)


@router.delete("/documents/{document_id}")
def delete_pdf_document(
    document_id: uuid.UUID,
    ctx: WorkspaceRoleContext = Depends(require_knowledge_editor),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    doc = db.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.workspace_id == ctx.workspace_id,
        )
    )
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    storage_key = doc.storage_key
    db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.workspace_id == ctx.workspace_id,
            KnowledgeChunk.document_id == doc.id,
        )
    )
    db.delete(doc)
    db.commit()
    delete_private_pdf(storage_key, workspace_id=ctx.workspace_id)
    return {"deleted": True, "id": str(document_id)}


@router.post("/retrieve")
def retrieve_knowledge_endpoint(
    payload: RetrieveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    readiness = get_embedding_readiness(db, current_user.workspace_id)
    results = retrieve_relevant_knowledge(
        db,
        current_user.workspace_id,
        payload.query,
        top_k=payload.top_k,
        threshold=payload.threshold,
    )
    return {
        "query": payload.query,
        "embedding_ready": readiness["ready"],
        "embedding_message": readiness["message"],
        "retrieval_mode": results[0]["match_mode"] if results else ("semantic" if readiness["ready"] else "keyword"),
        "results": results,
    }
