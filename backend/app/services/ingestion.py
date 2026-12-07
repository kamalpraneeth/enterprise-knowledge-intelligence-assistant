"""
Document ingestion pipeline.
Handles PDF, DOCX, TXT, Markdown, and CSV text extraction with magic-byte validation,
page & section preservation, structure-aware chunking, SHA-256 deduplication,
PostgreSQL raw_text persistence (surviving ephemeral Render restarts),
and versioned pgvector embedding storage.
"""
import asyncio
import csv
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path
import re
import time
from typing import List, Optional, Tuple
import uuid
import zipfile

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.document import Document, DocumentChunk, DocumentStatus
from app.services.embedding import embedding_service

logger = structlog.get_logger(__name__)

UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

_MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MB zip-bomb guard


# ── Upload Validation (Extension + Size + Magic Bytes) ────────────────────────

async def validate_upload(
    filename: str,
    content_type: str,
    size: int,
    file_bytes: Optional[bytes] = None,
) -> None:
    """Validate uploaded file extension, size bounds, and optional content magic bytes."""
    ext = Path(filename).suffix.lstrip(".").lower()
    if ext not in settings.allowed_extensions_list:
        raise ValueError(
            f"File type '{ext}' not supported. Allowed: {settings.allowed_extensions_list}"
        )
    if size <= 0:
        raise ValueError("Uploaded file is empty.")
    if size > settings.max_file_size_bytes:
        raise ValueError(
            f"File size {size / 1024 / 1024:.1f} MB exceeds limit of {settings.MAX_FILE_SIZE_MB} MB"
        )

    if file_bytes is not None:
        if ext == "pdf":
            if not file_bytes[:5] == b"%PDF-":
                raise ValueError("Invalid PDF file signature (magic bytes mismatch).")
        elif ext == "docx":
            if not file_bytes[:4] == b"PK\x03\x04":
                raise ValueError("Invalid DOCX file signature (expected OOXML ZIP archive).")
            try:
                with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
                    names = zf.namelist()
                    if "word/document.xml" not in names:
                        raise ValueError("Invalid DOCX archive: missing word/document.xml.")
                    total_uncompressed = sum(info.file_size for info in zf.infolist())
                    if total_uncompressed > _MAX_DOCX_UNCOMPRESSED_BYTES:
                        raise ValueError("DOCX archive exceeds safe uncompressed size limit.")
            except zipfile.BadZipFile as e:
                raise ValueError("Corrupted DOCX archive.") from e
        elif ext in ("txt", "md", "csv"):
            if b"\x00" in file_bytes[:4096]:
                raise ValueError(f"Binary content detected in .{ext} text upload.")


# ── Text & Page Extraction ────────────────────────────────────────────────────

def normalize_text(text: str) -> str:
    """Normalize whitespace and strip non-printable control characters."""
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_pages_pdf(file_bytes: bytes) -> List[Tuple[int, str]]:
    """Extract per-page text from PDF bytes preserving real 1-indexed page numbers."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(file_bytes))
    pages: List[Tuple[int, str]] = []
    for idx, page in enumerate(reader.pages, start=1):
        txt = normalize_text(page.extract_text() or "")
        if txt:
            pages.append((idx, txt))
    return pages or [(1, "")]


def extract_text_pdf(file_bytes: bytes) -> Tuple[str, int]:
    """Extract combined text and page count from PDF bytes."""
    pages = extract_pages_pdf(file_bytes)
    full_text = "\n\n".join(txt for _, txt in pages if txt)
    return full_text, max(len(pages), 1)


def extract_text_docx(file_bytes: bytes) -> Tuple[str, int]:
    """Extract paragraphs, headings, and tables from DOCX bytes."""
    from docx import Document as DocxDocument

    doc = DocxDocument(io.BytesIO(file_bytes))
    blocks: List[str] = []

    for p in doc.paragraphs:
        txt = p.text.strip()
        if not txt:
            continue
        style_name = (p.style.name or "").lower() if p.style else ""
        if "heading" in style_name:
            blocks.append(f"## {txt}")
        else:
            blocks.append(txt)

    for table in doc.tables:
        rows_txt = []
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                rows_txt.append(" | ".join(cells))
        if rows_txt:
            blocks.append("\n".join(rows_txt))

    return normalize_text("\n\n".join(blocks)), 1


def extract_text_txt(file_bytes: bytes) -> Tuple[str, int]:
    """Decode TXT or Markdown bytes."""
    try:
        text = file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = file_bytes.decode("latin-1", errors="replace")
    return normalize_text(text), 1


def extract_text_csv(file_bytes: bytes) -> Tuple[str, int]:
    """Convert CSV rows with column headers into readable text records."""
    raw, _ = extract_text_txt(file_bytes)
    reader = csv.reader(io.StringIO(raw))
    rows = list(reader)
    if not rows:
        return "", 1
    headers = [h.strip() for h in rows[0]]
    records = ["# CSV Data Table"]
    for i, row in enumerate(rows[1:], start=1):
        if not any(cell.strip() for cell in row):
            continue
        pairs = [
            f"{headers[j] if j < len(headers) else f'col_{j+1}'}: {cell.strip()}"
            for j, cell in enumerate(row)
            if cell.strip()
        ]
        records.append(f"Record {i}: " + "; ".join(pairs))
    return normalize_text("\n".join(records)), 1


def extract_text(file_bytes: bytes, file_type: str) -> Tuple[str, int]:
    """Dispatch text extraction by file type."""
    extractors = {
        "pdf": extract_text_pdf,
        "docx": extract_text_docx,
        "txt": extract_text_txt,
        "md": extract_text_txt,
        "csv": extract_text_csv,
    }
    extractor = extractors.get(file_type.lower())
    if not extractor:
        raise ValueError(f"Unsupported file type: {file_type}")
    text, pages = extractor(file_bytes)
    return normalize_text(text), pages


# ── Structure-Aware Chunking ──────────────────────────────────────────────────

_HEADING_RE = re.compile(
    r"^(#{1,4}\s+.+|SECTION\s+\d+[:.\-\s].+|\d+\.\d+\s+[A-Z][^\n]{2,80})$",
    re.IGNORECASE,
)


def _split_into_sections(text: str) -> List[Tuple[Optional[str], str]]:
    """Split text along markdown/policy section headers while preserving section titles."""
    lines = text.splitlines()
    sections: List[Tuple[Optional[str], List[str]]] = []
    current_title: Optional[str] = None
    current_lines: List[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or set(stripped) <= {"=", "-", "_"}:
            if current_lines and current_lines[-1] != "":
                current_lines.append("")
            continue
        if _HEADING_RE.match(stripped) and len(stripped) <= 120:
            if current_lines:
                body = "\n".join(current_lines).strip()
                if body:
                    sections.append((current_title, body))
            current_title = stripped.lstrip("#").strip()
            current_lines = [stripped]
        else:
            current_lines.append(stripped)

    if current_lines:
        body = "\n".join(current_lines).strip()
        if body:
            sections.append((current_title, body))

    return sections or [(None, text)]


def chunk_pages(
    pages: List[Tuple[int, str]],
    chunk_size: Optional[int] = None,
    overlap: Optional[int] = None,
) -> List[dict]:
    """
    Structure-aware chunking preserving real page numbers and section headings.
    Respects section/paragraph boundaries before applying sliding word windows.
    """
    chunk_size = chunk_size or settings.CHUNK_SIZE
    overlap = overlap if overlap is not None else settings.CHUNK_OVERLAP
    if overlap >= chunk_size:
        overlap = max(0, chunk_size // 5)

    chunks: List[dict] = []
    idx = 0

    for page_num, page_text in pages:
        if not page_text or not page_text.strip():
            continue
        sections = _split_into_sections(page_text)
        for sec_title, sec_body in sections:
            words = sec_body.split()
            if not words:
                continue
            start = 0
            while start < len(words):
                end = min(start + chunk_size, len(words))
                chunk_words = words[start:end]
                chunk_content = " ".join(chunk_words).strip()
                if chunk_content:
                    chunks.append({
                        "content": chunk_content,
                        "chunk_index": idx,
                        "page_number": page_num,
                        "section_title": sec_title,
                        "token_count": max(1, int(len(chunk_words) * 1.3)),
                    })
                    idx += 1
                if end >= len(words):
                    break
                start += chunk_size - overlap

    return chunks


def chunk_text(
    text: str,
    chunk_size: Optional[int] = None,
    overlap: Optional[int] = None,
) -> List[dict]:
    """Structure-aware chunking of a plain text string."""
    if not text or not text.strip():
        return []
    return chunk_pages([(1, text)], chunk_size=chunk_size, overlap=overlap)


# ── Ingestion Pipeline ────────────────────────────────────────────────────────

def _validate_document_quality(text: str, filename: str, byte_size: int) -> None:
    """Validate content quality using scripts/validate_kb.py with built-in fallback."""
    try:
        import sys
        repo_root = Path(__file__).resolve().parent.parent.parent.parent
        if str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        from scripts.validate_kb import validate_single_document
        is_valid_doc, val_errs = validate_single_document(text, filename, byte_size)
        if not is_valid_doc:
            raise ValueError(f"Knowledge validation rejected document: {'; '.join(val_errs)}")
    except ImportError:
        if byte_size < 50 or len(text.split()) < 10:
            raise ValueError(
                "Knowledge validation rejected document: File too small or insufficient readable content."
            )


async def ingest_document(document_id: str, db: AsyncSession) -> bool:
    """
    Full idempotent ingestion pipeline:
    1. Load document record (reads from DB raw_text or local file on disk).
    2. Extract & normalize text preserving real PDF pages and section titles.
    3. Persist raw_text & SHA-256 content_hash in PostgreSQL (ephemeral-disk safe).
    4. Validate document quality.
    5. Structure-aware chunking & batch embedding generation with version tracking.
    6. Persist chunks + embeddings and mark DocumentStatus.INDEXED.
    """
    start_time = time.time()
    log = logger.bind(document_id=document_id)

    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc:
        log.error("Document not found for ingestion")
        return False

    doc.status = DocumentStatus.PROCESSING
    doc.error_message = None
    await db.commit()
    log.info("Starting document ingestion", filename=doc.filename)

    try:
        pages: List[Tuple[int, str]]
        file_path = UPLOAD_DIR / doc.filename

        if file_path.exists():
            file_bytes = await asyncio.to_thread(file_path.read_bytes)
            byte_size = len(file_bytes)
            if doc.file_type.lower() == "pdf":
                pages = await asyncio.to_thread(extract_pages_pdf, file_bytes)
                full_text = "\n\n".join(txt for _, txt in pages if txt)
                page_count = max(len(pages), 1)
            else:
                full_text, page_count = await asyncio.to_thread(extract_text, file_bytes, doc.file_type)
                pages = [(1, full_text)]
        elif doc.raw_text and doc.raw_text.strip():
            # Persistent DB fallback (critical on Render Free Tier after ephemeral disk reset!)
            full_text = normalize_text(doc.raw_text)
            byte_size = len(full_text.encode("utf-8"))
            page_count = doc.page_count or 1
            pages = [(1, full_text)]
        else:
            raise FileNotFoundError(
                f"Document source unavailable: neither local file '{file_path}' nor DB raw_text exists."
            )

        if not full_text.strip():
            raise ValueError("Document contains no extractable text")

        _validate_document_quality(full_text, doc.filename, byte_size)

        # Persist extracted text & SHA-256 hash in PostgreSQL for restart resilience
        doc.raw_text = full_text
        doc.content_hash = hashlib.sha256(full_text.encode("utf-8")).hexdigest()
        doc.page_count = page_count

        # Delete existing chunks (safe re-indexing)
        await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))

        chunks_data = chunk_pages(pages)
        log.info("Chunking complete", chunk_count=len(chunks_data))
        if not chunks_data:
            raise ValueError("No chunks generated from document")

        embedder = embedding_service()
        texts_to_embed = [c["content"] for c in chunks_data]
        embeddings = await embedder.embed_batch(texts_to_embed)
        log.info("Embeddings generated", count=len(embeddings), model=embedder.model_name)

        chunk_objects = [
            DocumentChunk(
                id=str(uuid.uuid4()),
                document_id=document_id,
                chunk_index=c["chunk_index"],
                content=c["content"],
                page_number=c.get("page_number"),
                section_title=c.get("section_title"),
                token_count=c.get("token_count"),
                embedding_model=embedder.model_name,
                embedding=emb,
            )
            for c, emb in zip(chunks_data, embeddings)
        ]

        db.add_all(chunk_objects)

        doc.status = DocumentStatus.INDEXED
        doc.chunk_count = len(chunk_objects)
        doc.embedding_model = embedder.model_name
        doc.indexed_at = datetime.now(timezone.utc)
        doc.error_message = None
        await db.commit()

        elapsed_ms = (time.time() - start_time) * 1000
        log.info(
            "Document indexed successfully",
            chunk_count=len(chunk_objects),
            page_count=page_count,
            elapsed_ms=round(elapsed_ms),
        )
        return True

    except Exception as e:
        await db.rollback()
        log.error("Document ingestion failed", error=str(e))
        result = await db.execute(select(Document).where(Document.id == document_id))
        doc = result.scalar_one_or_none()
        if doc:
            doc.status = DocumentStatus.FAILED
            doc.error_message = str(e)[:500]
            await db.commit()
        return False


async def save_upload(filename: str, content: bytes) -> str:
    """Save uploaded file to local scratch dir with UUID-prefixed name."""
    ext = Path(filename).suffix.lower()
    safe_name = f"{uuid.uuid4()}{ext}"
    dest = UPLOAD_DIR / safe_name
    await asyncio.to_thread(dest.write_bytes, content)
    return safe_name


def delete_upload_file(stored_filename: str) -> None:
    """Safely remove stored local file if present (prevents path traversal)."""
    try:
        safe_base = Path(stored_filename).name
        target = UPLOAD_DIR / safe_base
        if target.exists() and target.is_file():
            target.unlink(missing_ok=True)
    except Exception as e:
        logger.warning("Failed to delete local upload file", filename=stored_filename, error=str(e))
