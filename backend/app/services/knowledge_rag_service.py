"""Private PDF storage, extraction, chunking, indexing, and workspace-isolated RAG retrieval."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import logging
import math
import os
from pathlib import Path
import re
from typing import Any, Optional
import uuid

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeItem
from app.models.knowledge_rag import KnowledgeChunk, KnowledgeDocument
from app.services.embedding_service import (
    EmbeddingProviderError,
    WorkspaceEmbeddingConfig,
    generate_embeddings,
    resolve_workspace_embedding_config,
)
from app.services.knowledge_storage import (
    KnowledgeStorageError,
    _resolve_local_path as _resolve_storage_path,
    delete_private_pdf,
    get_private_storage_root,
    read_private_pdf,
    save_private_pdf,
)

logger = logging.getLogger(__name__)

MAX_PDF_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
DEFAULT_CHUNK_SIZE = 800
DEFAULT_CHUNK_OVERLAP = 150
DEFAULT_TOP_K = 4
DEFAULT_SIMILARITY_THRESHOLD = 0.35
EMBED_BATCH_SIZE = 32
LEXICAL_PROVIDER = "lexical"
LEXICAL_MODEL = "keyword-v1"

_MULTI_SPACE_RE = re.compile(r"[ \t]+")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_TOKEN_RE = re.compile(r"[a-z0-9\u0980-\u09ff]+")
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does",
        "for", "from", "give", "have", "how", "i", "in", "is", "it", "me", "my",
        "of", "on", "or", "our", "please", "tell", "that", "the", "this", "to",
        "us", "we", "what", "when", "where", "which", "who", "will", "with",
        "you", "your", "about", "any", "info", "details", "need", "want",
        "ki", "koto", "kobe", "kothay", "er", "ar", "ta", "ti", "amar", "apnar",
        "apnader", "ami", "কি", "কত", "কবে", "কোথায়", "এর", "আর", "এবং", "আমাদের",
    }
)


class KnowledgeProcessingError(RuntimeError):
    """User-safe PDF/knowledge validation or processing error."""


def validate_and_decode_pdf(
    filename: str,
    content_type: str,
    file_base64: str,
) -> tuple[bytes, str, str]:
    """Validate extension, MIME type, size cap, base64 encoding, and %PDF- magic header."""
    safe_name = (filename or "").strip().replace("\\", "/").split("/")[-1][:200]
    if not safe_name.lower().endswith(".pdf"):
        raise KnowledgeProcessingError("Only .pdf files are supported.")

    mime = (content_type or "").split(";", 1)[0].strip().lower()
    if mime not in ("application/pdf", "application/x-pdf", ""):
        raise KnowledgeProcessingError("Uploaded file MIME type must be application/pdf.")

    raw_b64 = (file_base64 or "").strip()
    if "," in raw_b64 and raw_b64.lower().startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1].strip()
    if not raw_b64:
        raise KnowledgeProcessingError("Uploaded PDF file is empty.")
    if len(raw_b64) > ((MAX_PDF_UPLOAD_BYTES * 4) // 3) + 256:
        raise KnowledgeProcessingError("PDF file exceeds the 10 MB limit.")

    try:
        pdf_bytes = base64.b64decode(raw_b64, validate=True)
    except ValueError as exc:
        raise KnowledgeProcessingError("Invalid base64 encoding for PDF file.") from exc

    if not pdf_bytes:
        raise KnowledgeProcessingError("Uploaded PDF file is empty.")
    if len(pdf_bytes) > MAX_PDF_UPLOAD_BYTES:
        raise KnowledgeProcessingError("PDF file exceeds the 10 MB limit.")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise KnowledgeProcessingError("File does not appear to be a valid PDF document.")

    sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
    return pdf_bytes, safe_name, sha256_hash


def clean_extracted_text(raw_text: str) -> str:
    """Clean extracted PDF or manual text into normalized readable paragraphs."""
    if not raw_text:
        return ""
    cleaned = raw_text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    return _MULTI_NEWLINE_RE.sub("\n\n", "\n".join(lines)).strip()


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract and clean text from PDF bytes using pypdf."""
    try:
        reader = PdfReader(BytesIO(pdf_bytes))
    except (PdfReadError, Exception) as exc:
        raise KnowledgeProcessingError("Could not read PDF file. It may be corrupted.") from exc

    if reader.is_encrypted:
        raise KnowledgeProcessingError("Password-protected PDFs are not supported. Upload an unlocked PDF.")

    pages_text: list[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            pages_text.append(text)

    combined = clean_extracted_text("\n\n".join(pages_text))
    if not combined:
        raise KnowledgeProcessingError(
            "No extractable text was found in this PDF (it may be scanned images only)."
        )
    return combined


def chunk_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split cleaned text into overlapping chunks without breaking small texts unnecessarily."""
    cleaned = clean_extracted_text(text)
    if not cleaned:
        return []
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive.")
    overlap = max(0, min(chunk_overlap, chunk_size // 2))
    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    total = len(cleaned)
    while start < total:
        end = min(total, start + chunk_size)
        if end < total:
            # Prefer breaking on paragraph, line, or word boundary near end
            window = cleaned[start:end]
            for sep in ("\n\n", "\n", ". ", " "):
                pos = window.rfind(sep)
                if pos > chunk_size // 2:
                    end = start + pos + len(sep)
                    break
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= total:
            break
        start = max(start + 1, end - overlap)
    return chunks


def _embed_in_batches(config: WorkspaceEmbeddingConfig, chunks: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for i in range(0, len(chunks), EMBED_BATCH_SIZE):
        batch = chunks[i : i + EMBED_BATCH_SIZE]
        vectors.extend(generate_embeddings(config, batch))
    return vectors


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _tokenize_for_search(text: str) -> list[str]:
    """Tokenize English and Bangla text for lexical keyword search."""
    tokens = _TOKEN_RE.findall((text or "").lower())
    filtered = [
        tok
        for tok in tokens
        if tok not in _STOPWORDS and (len(tok) > 1 or tok.isdigit() or ord(tok[0]) >= 0x0980)
    ]
    return filtered or [tok for tok in tokens if len(tok) > 1 or tok.isdigit()]


def _lexical_score(
    query_tokens: list[str],
    query_phrase: str,
    title: str,
    content: str,
    idf_map: dict[str, float],
) -> float:
    """Compute a normalized [0.0, 1.0] IDF-weighted keyword overlap score."""
    if not query_tokens:
        return 0.0
    unique_query = list(dict.fromkeys(query_tokens))
    title_tokens = set(_tokenize_for_search(title))
    content_tokens = set(_tokenize_for_search(content))
    all_tokens = title_tokens | content_tokens

    total_weight = sum(idf_map.get(tok, 1.0) for tok in unique_query) or 1.0
    matched_weight = 0.0
    title_bonus = 0.0
    for tok in unique_query:
        if tok in all_tokens:
            w = idf_map.get(tok, 1.0)
            matched_weight += w
            if tok in title_tokens:
                title_bonus += 0.1 * w

    if matched_weight == 0.0:
        return 0.0

    score = matched_weight / total_weight
    score += min(0.15, title_bonus / total_weight)
    haystack = f"{title} {content}".lower()
    if len(query_phrase) >= 4 and query_phrase in haystack:
        score += 0.15
    return min(1.0, score)


def index_manual_knowledge_item(
    db: Session,
    item: KnowledgeItem,
    *,
    preferred_provider: str | None = None,
) -> tuple[int, str | None]:
    """Chunk and embed a manual KnowledgeItem.

    Always replaces previous chunks for this item so edits cleanly re-index.
    Returns `(chunk_count, error_message_if_embedding_failed)`.
    """
    db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.workspace_id == item.workspace_id,
            KnowledgeChunk.knowledge_item_id == item.id,
        )
    )
    parts = [item.title]
    if item.price_label:
        parts.append(f"Price: {item.price_label}")
    parts.append(item.content)
    chunks = chunk_text("\n".join(parts))
    if not chunks:
        db.commit()
        return 0, None

    try:
        config = resolve_workspace_embedding_config(
            db, item.workspace_id, preferred_provider=preferred_provider
        )
        vectors = _embed_in_batches(config, chunks)
    except EmbeddingProviderError as exc:
        is_no_embed_key = exc.category == "embedding_not_configured"
        for idx, text in enumerate(chunks):
            db.add(
                KnowledgeChunk(
                    workspace_id=item.workspace_id,
                    source_type="manual",
                    knowledge_item_id=item.id,
                    category=item.category,
                    title=item.title,
                    chunk_index=idx,
                    content=text,
                    embedding_provider=LEXICAL_PROVIDER if is_no_embed_key else None,
                    embedding_model=LEXICAL_MODEL if is_no_embed_key else None,
                )
            )
        db.commit()
        return len(chunks), None if is_no_embed_key else str(exc)

    for idx, (text, vec) in enumerate(zip(chunks, vectors)):
        db.add(
            KnowledgeChunk(
                workspace_id=item.workspace_id,
                source_type="manual",
                knowledge_item_id=item.id,
                category=item.category,
                title=item.title,
                chunk_index=idx,
                content=text,
                embedding_provider=config.provider,
                embedding_model=config.model,
                embedding_dim=len(vec),
                embedding_json=vec,
            )
        )
    db.commit()
    return len(chunks), None


def index_pdf_document(
    db: Session,
    doc: KnowledgeDocument,
    *,
    pdf_bytes: bytes | None = None,
    preferred_provider: str | None = None,
) -> KnowledgeDocument:
    """Extract, chunk, embed, and index a private PDF KnowledgeDocument."""
    doc.status = "processing"
    doc.error_message = None
    db.commit()

    try:
        raw_bytes = (
            pdf_bytes
            if pdf_bytes is not None
            else read_private_pdf(doc.storage_key, workspace_id=doc.workspace_id)
        )
        extracted = extract_text_from_pdf(raw_bytes)
        chunks = chunk_text(extracted)
        if not chunks:
            raise KnowledgeProcessingError("PDF produced zero text chunks after cleaning.")

        use_lexical = False
        config: WorkspaceEmbeddingConfig | None = None
        vectors: list[list[float]] = []
        try:
            config = resolve_workspace_embedding_config(
                db, doc.workspace_id, preferred_provider=preferred_provider
            )
            vectors = _embed_in_batches(config, chunks)
        except EmbeddingProviderError as exc:
            if exc.category != "embedding_not_configured":
                raise
            # Honest keyword indexing (embedding_json stays NULL; never substitute fake vectors).
            use_lexical = True

        db.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.workspace_id == doc.workspace_id,
                KnowledgeChunk.document_id == doc.id,
            )
        )
        if use_lexical or config is None:
            for idx, text in enumerate(chunks):
                db.add(
                    KnowledgeChunk(
                        workspace_id=doc.workspace_id,
                        source_type="pdf",
                        document_id=doc.id,
                        category="pdf_document",
                        title=doc.title,
                        chunk_index=idx,
                        content=text,
                        embedding_provider=LEXICAL_PROVIDER,
                        embedding_model=LEXICAL_MODEL,
                    )
                )
            doc.embedding_provider = LEXICAL_PROVIDER
            doc.embedding_model = LEXICAL_MODEL
        else:
            for idx, (text, vec) in enumerate(zip(chunks, vectors)):
                db.add(
                    KnowledgeChunk(
                        workspace_id=doc.workspace_id,
                        source_type="pdf",
                        document_id=doc.id,
                        category="pdf_document",
                        title=doc.title,
                        chunk_index=idx,
                        content=text,
                        embedding_provider=config.provider,
                        embedding_model=config.model,
                        embedding_dim=len(vec),
                        embedding_json=vec,
                    )
                )
            doc.embedding_provider = config.provider
            doc.embedding_model = config.model
        doc.status = "completed"
        doc.chunk_count = len(chunks)
        doc.error_message = None
        doc.indexed_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(doc)
        return doc
    except (KnowledgeProcessingError, KnowledgeStorageError, EmbeddingProviderError) as exc:
        doc.status = "failed"
        doc.chunk_count = 0
        doc.error_message = str(exc)
        db.commit()
        db.refresh(doc)
        return doc
    except Exception:
        logger.exception("pdf_index_unexpected_error doc=%s ws=%s", doc.id, doc.workspace_id)
        doc.status = "failed"
        doc.chunk_count = 0
        doc.error_message = "Unexpected error while indexing PDF document."
        db.commit()
        db.refresh(doc)
        return doc


def _serialize_chunk_hit(chunk: KnowledgeChunk, score: float, match_mode: str) -> dict[str, Any]:
    return {
        "id": str(chunk.id),
        "source_type": chunk.source_type,
        "title": chunk.title,
        "category": chunk.category,
        "chunk_index": chunk.chunk_index,
        "score": round(score, 4),
        "match_mode": match_mode,
        "content": chunk.content,
        "document_id": str(chunk.document_id) if chunk.document_id else None,
        "knowledge_item_id": str(chunk.knowledge_item_id) if chunk.knowledge_item_id else None,
    }


def _retrieve_lexical(
    db: Session,
    workspace_id: uuid.UUID,
    cleaned_query: str,
    *,
    top_k: int,
    threshold: float,
) -> list[dict[str, Any]]:
    chunks = list(
        db.scalars(
            select(KnowledgeChunk).where(KnowledgeChunk.workspace_id == workspace_id)
        ).all()
    )
    if not chunks:
        return []

    query_tokens = _tokenize_for_search(cleaned_query)
    if not query_tokens:
        return []
    unique_query = set(query_tokens)
    doc_freq: dict[str, int] = {tok: 0 for tok in unique_query}
    for ch in chunks:
        toks = set(_tokenize_for_search(f"{ch.title} {ch.content}"))
        for tok in unique_query:
            if tok in toks:
                doc_freq[tok] += 1
    n_docs = len(chunks)
    idf_map = {
        tok: math.log((n_docs + 1) / (df + 1)) + 1.0
        for tok, df in doc_freq.items()
    }

    scored: list[tuple[float, KnowledgeChunk]] = []
    query_phrase = cleaned_query.lower()
    for ch in chunks:
        score = _lexical_score(query_tokens, query_phrase, ch.title, ch.content, idf_map)
        if score >= threshold:
            scored.append((score, ch))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    limit = max(1, min(12, top_k))
    return [_serialize_chunk_hit(ch, score, "keyword") for score, ch in scored[:limit]]


def retrieve_relevant_knowledge(
    db: Session,
    workspace_id: uuid.UUID,
    query: str,
    *,
    top_k: int = DEFAULT_TOP_K,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    preferred_provider: str | None = None,
) -> list[dict[str, Any]]:
    """Workspace-isolated knowledge retrieval (semantic vectors when available, else lexical keyword search).

    Only compares vectors generated by the SAME (provider, model, dim) space.
    Never substitutes fake embeddings. Falls back to real lexical keyword scoring
    when no embedding-capable API key is configured (e.g. XKIRO-only workspaces).
    Returns [] cleanly when no relevant context meets threshold.
    """
    cleaned_query = (query or "").strip()
    if not cleaned_query:
        return []

    has_any = db.scalar(
        select(KnowledgeChunk.id)
        .where(KnowledgeChunk.workspace_id == workspace_id)
        .limit(1)
    )
    if has_any is None:
        return []

    has_embedded = db.scalar(
        select(KnowledgeChunk.id)
        .where(
            KnowledgeChunk.workspace_id == workspace_id,
            KnowledgeChunk.embedding_json.is_not(None),
        )
        .limit(1)
    )
    if has_embedded is None:
        return _retrieve_lexical(
            db, workspace_id, cleaned_query, top_k=top_k, threshold=threshold
        )

    try:
        config = resolve_workspace_embedding_config(
            db, workspace_id, preferred_provider=preferred_provider
        )
        query_vec = generate_embeddings(config, [cleaned_query])[0]
    except EmbeddingProviderError:
        return _retrieve_lexical(
            db, workspace_id, cleaned_query, top_k=top_k, threshold=threshold
        )

    candidates = list(
        db.scalars(
            select(KnowledgeChunk).where(
                KnowledgeChunk.workspace_id == workspace_id,
                KnowledgeChunk.embedding_provider == config.provider,
                KnowledgeChunk.embedding_model == config.model,
                KnowledgeChunk.embedding_dim == len(query_vec),
                KnowledgeChunk.embedding_json.is_not(None),
            )
        ).all()
    )

    scored: list[tuple[float, KnowledgeChunk]] = []
    for chunk in candidates:
        vec = chunk.embedding_json
        if not isinstance(vec, list):
            continue
        score = cosine_similarity(query_vec, vec)
        if score >= threshold:
            scored.append((score, chunk))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    limit = max(1, min(12, top_k))
    return [_serialize_chunk_hit(ch, score, "semantic") for score, ch in scored[:limit]]


def format_rag_context_block(chunks: list[dict[str, Any]], *, max_chars: int = 2400) -> str:
    """Format retrieved chunks into a grounded, source-aware system context block."""
    if not chunks:
        return ""
    lines = [
        "Verified workspace knowledge (answer ONLY from these facts when relevant; if unsure or missing, say you will check with the team and never invent prices/policies):"
    ]
    used = len(lines[0])
    for idx, ch in enumerate(chunks, start=1):
        source = "PDF" if ch.get("source_type") == "pdf" else "Manual"
        snippet = f"[{idx} | {source}: {ch.get('title', 'Knowledge')}]\n{ch.get('content', '')}"
        if used + len(snippet) + 2 > max_chars:
            break
        lines.append(snippet)
        used += len(snippet) + 2
    return "\n\n".join(lines) if len(lines) > 1 else ""
