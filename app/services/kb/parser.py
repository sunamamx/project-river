"""Document parser for PDF, Word (.docx), Markdown (.md), and plain text (.txt) files."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.services.kb.chunker import (
    DEFAULT_POLICY_MAX_CHARS,
    DEFAULT_POLICY_OVERLAP,
    TextChunk,
    _split_sliding_window,
    _truncate_safe,
    chunk_document,
)

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


@dataclass(frozen=True)
class ParsedPage:
    """Single logical page extracted from a page-based document (e.g. PDF)."""

    page_no: int
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    """Structured result of parsing an uploaded or local document file."""

    file_name: str
    file_ext: str
    title: str
    full_text: str
    page_count: int | None = None
    pages: list[ParsedPage] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


def build_file_doc_id(file_name: str, shop_id: str) -> str:
    """Generate a deterministic, Milvus-safe doc_id (<=64 chars) from file_name and shop_id."""
    stem = Path(file_name).stem.strip()
    ascii_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", stem).strip("_").lower()[:24]
    digest = hashlib.sha256(f"{shop_id}:{file_name}".encode()).hexdigest()[:10]
    if ascii_slug:
        return f"file_{ascii_slug}_{digest}"[:64]
    return f"file_{digest}"


def _decode_text_bytes(raw: bytes) -> str:
    """Decode UTF-8 (with optional BOM) or GB18030 text bytes cleanly."""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_markdown_title(text: str, fallback: str) -> str:
    """Use the first H1 heading if present, otherwise fallback to file stem."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# ") and len(stripped) > 2:
            return stripped[2:].strip()[:200]
        if stripped:
            break
    return fallback[:200]


def _parse_pdf(raw: bytes, file_name: str) -> ParsedDocument:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    pages: list[ParsedPage] = []
    full_parts: list[str] = []

    for idx, page in enumerate(reader.pages, start=1):
        extracted = (page.extract_text() or "").replace("\r\n", "\n").strip()
        if not extracted:
            continue
        pages.append(ParsedPage(page_no=idx, text=extracted))
        full_parts.append(f"## 第{idx}页\n{extracted}")

    full_text = "\n\n".join(full_parts).strip()
    if not full_text:
        raise ValueError(f"PDF 文件未提取到可检索文本（可能是纯扫描件）: {file_name}")

    meta_title = ""
    if reader.metadata and getattr(reader.metadata, "title", None):
        meta_title = str(reader.metadata.title).strip()
    title = (meta_title or Path(file_name).stem).strip()[:200]

    return ParsedDocument(
        file_name=file_name,
        file_ext=".pdf",
        title=title,
        full_text=full_text,
        page_count=len(reader.pages),
        pages=pages,
        metadata={
            "file_name": file_name,
            "file_ext": ".pdf",
            "page_count": len(reader.pages),
        },
    )


def _parse_docx(raw: bytes, file_name: str) -> ParsedDocument:
    from docx import Document

    doc = Document(io.BytesIO(raw))
    lines: list[str] = []
    first_heading: str | None = None

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style_name = (para.style.name if para.style else "") or ""
        style_lower = style_name.lower()
        if style_lower.startswith("heading 1") or style_lower == "title":
            if first_heading is None:
                first_heading = text
            lines.append(f"# {text}")
        elif style_lower.startswith("heading "):
            lines.append(f"## {text}")
        else:
            lines.append(text)

    # Also extract tables so structured schedules/policies in Word aren't lost
    for t_idx, table in enumerate(doc.tables, start=1):
        table_rows: list[str] = []
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells]
            if any(cells):
                table_rows.append(" | ".join(cells))
        if table_rows:
            lines.append(f"## 附表{t_idx}\n" + "\n".join(table_rows))

    full_text = "\n\n".join(lines).strip()
    if not full_text:
        raise ValueError(f"Word 文件内容为空: {file_name}")

    title = (first_heading or Path(file_name).stem).strip()[:200]
    return ParsedDocument(
        file_name=file_name,
        file_ext=".docx",
        title=title,
        full_text=full_text,
        page_count=None,
        pages=[],
        metadata={
            "file_name": file_name,
            "file_ext": ".docx",
        },
    )


def _parse_text_or_markdown(raw: bytes, file_name: str, file_ext: str) -> ParsedDocument:
    full_text = _decode_text_bytes(raw).replace("\r\n", "\n").strip()
    if not full_text:
        raise ValueError(f"文本文件内容为空: {file_name}")

    title = _extract_markdown_title(full_text, fallback=Path(file_name).stem)
    return ParsedDocument(
        file_name=file_name,
        file_ext=file_ext,
        title=title,
        full_text=full_text,
        page_count=None,
        pages=[],
        metadata={
            "file_name": file_name,
            "file_ext": file_ext,
        },
    )


def parse_file_bytes(file_name: str, raw: bytes) -> ParsedDocument:
    """Parse raw bytes of a PDF, DOCX, Markdown, or TXT file into a ParsedDocument."""
    clean_name = Path(file_name).name.strip()
    if not clean_name:
        raise ValueError("文件名不能为空")
    if not raw:
        raise ValueError(f"上传文件为空: {clean_name}")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ValueError(f"文件大小超过限制（最大 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB）")

    ext = Path(clean_name).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValueError(f"不支持的文件类型 '{ext}'，仅支持: {supported}")

    if ext == ".pdf":
        return _parse_pdf(raw, clean_name)
    if ext == ".docx":
        return _parse_docx(raw, clean_name)
    return _parse_text_or_markdown(raw, clean_name, ext)


def chunk_parsed_document(
    parsed: ParsedDocument,
    *,
    doc_type: str,
    title: str | None = None,
    max_chars: int = DEFAULT_POLICY_MAX_CHARS,
    overlap: int = DEFAULT_POLICY_OVERLAP,
) -> list[TextChunk]:
    """Chunk a parsed document while preserving page_no for PDFs and headings for DOCX/MD."""
    final_title = (title or parsed.title).strip() or parsed.file_name
    if parsed.pages:
        chunks: list[TextChunk] = []
        for page in parsed.pages:
            section = f"第{page.page_no}页"
            pieces = _split_sliding_window(page.text, max_chars=max_chars, overlap=overlap)
            for piece in pieces:
                chunk_text = _truncate_safe(f"【{final_title} - {section}】\n{piece}")
                chunks.append(
                    TextChunk(
                        index=len(chunks),
                        section=section,
                        content=chunk_text,
                        page_no=page.page_no,
                    )
                )
        return chunks

    return chunk_document(doc_type=doc_type, title=final_title, content=parsed.full_text)
