"""Type-aware document chunker for product, FAQ, policy, and logistics documents."""

import hashlib
import re
from dataclasses import dataclass
from typing import Any

MAX_MILVUS_CONTENT_BYTES = 1950  # Leave safety margin under Milvus VARCHAR(2048) UTF-8 bytes
DEFAULT_POLICY_MAX_CHARS = 400
DEFAULT_POLICY_OVERLAP = 60


def truncate_utf8_bytes(text: str, max_bytes: int, suffix: str = "") -> str:
    """Truncate text so its UTF-8 byte length never exceeds max_bytes."""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix_bytes = suffix.encode("utf-8")
    if max_bytes <= len(suffix_bytes):
        return suffix_bytes[:max_bytes].decode("utf-8", errors="ignore")
    budget = max_bytes - len(suffix_bytes)
    cut = encoded[:budget].decode("utf-8", errors="ignore").rstrip()
    return f"{cut}{suffix}"


@dataclass(frozen=True)
class TextChunk:
    """A single chunk ready to be embedded and written to Milvus."""

    index: int
    section: str
    content: str
    page_no: int | None = None


def compute_content_hash(content: str) -> str:
    """Compute stable SHA-256 hash over normalized UTF-8 text."""
    normalized = content.replace("\r\n", "\n").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def render_product_kb_content(product: dict[str, Any]) -> str:
    """Render structured product fields into a multi-section KB document.

    Sections use '## ' headings so the product chunker preserves the complete
    size chart as an indivisible block.
    """
    title = str(product.get("title", "")).strip()
    sku_code = str(product.get("sku_code", "")).strip()
    category = str(product.get("category", "")).strip()
    price = product.get("price", "")
    selling_points = str(product.get("selling_points", "")).strip()
    specs: dict[str, Any] = product.get("specs_json") or {}

    sections: list[str] = []

    # Block 1: Core selling points & fabric/material
    overview_lines = [
        f"商品名称：{title}",
        f"SKU编码：{sku_code} | 类目：{category} | 参考售价：¥{price}",
    ]
    if specs.get("fabric"):
        overview_lines.append(f"面料/材质：{specs['fabric']}")
    if specs.get("fit"):
        overview_lines.append(f"版型特点：{specs['fit']}")
    if specs.get("dimensions"):
        overview_lines.append(f"尺寸规格：{specs['dimensions']}")
    if selling_points:
        overview_lines.append(f"核心卖点：{selling_points}")
    sections.append("## 核心卖点与材质\n" + "\n".join(overview_lines))

    # Block 2: Complete size chart (never split mid-table)
    size_chart = specs.get("size_chart")
    if size_chart:
        size_lines = [f"商品名称：{title}（尺码推荐表）"]
        if isinstance(size_chart, list):
            for row in size_chart:
                if isinstance(row, dict):
                    parts = [f"{k}:{v}" for k, v in row.items()]
                    size_lines.append(" | ".join(parts))
                else:
                    size_lines.append(str(row))
        elif isinstance(size_chart, dict):
            for size_key, desc in size_chart.items():
                size_lines.append(f"{size_key}码：{desc}")
        else:
            size_lines.append(str(size_chart))
        if specs.get("size_tip"):
            size_lines.append(f"选码建议：{specs['size_tip']}")
        sections.append("## 完整尺码推荐表\n" + "\n".join(size_lines))

    # Block 3: Colors, variants & care instructions
    detail_lines = [f"商品名称：{title}（规格与洗护）"]
    colors = specs.get("colors")
    if colors:
        color_text = "、".join(str(c) for c in colors) if isinstance(colors, list) else str(colors)
        detail_lines.append(f"可选颜色/规格：{color_text}")
    if specs.get("care"):
        detail_lines.append(f"洗护与使用说明：{specs['care']}")
    if specs.get("package_contents"):
        detail_lines.append(f"包装清单：{specs['package_contents']}")
    if len(detail_lines) > 1:
        sections.append("## 颜色规格与洗护说明\n" + "\n".join(detail_lines))

    return "\n\n".join(sections)


def _truncate_safe(text: str, max_bytes: int = MAX_MILVUS_CONTENT_BYTES) -> str:
    return truncate_utf8_bytes(text.strip(), max_bytes=max_bytes, suffix="...")


def _split_sliding_window(
    text: str,
    max_chars: int = DEFAULT_POLICY_MAX_CHARS,
    overlap: int = DEFAULT_POLICY_OVERLAP,
) -> list[str]:
    """Split long text by paragraph boundaries, falling back to sliding window."""
    text = text.replace("\r\n", "\n").strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            # Sliding window over oversized paragraph
            step = max(1, max_chars - overlap)
            start = 0
            while start < len(para):
                piece = para[start : start + max_chars].strip()
                if piece:
                    chunks.append(piece)
                if start + max_chars >= len(para):
                    break
                start += step
            continue

        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current)
                tail = current[-overlap:].strip() if overlap > 0 else ""
                if tail and len(tail) + len(para) + 1 <= max_chars:
                    current = f"{tail}\n{para}".strip()
                else:
                    current = para
            else:
                current = para

    if current:
        chunks.append(current)
    return chunks


def _chunk_product(title: str, content: str) -> list[TextChunk]:
    """Split product document by '## ' structured blocks, keeping size charts intact."""
    normalized = content.replace("\r\n", "\n").strip()
    if not normalized:
        return []

    parts = re.split(r"(?m)^##\s+", normalized)
    chunks: list[TextChunk] = []

    if len(parts) > 1:
        for raw_part in parts:
            part = raw_part.strip()
            if not part:
                continue
            lines = part.splitlines()
            section = lines[0].strip()
            body = "\n".join(lines[1:]).strip() or section
            # Keep size chart intact even if longer than 400 chars
            chunk_text = _truncate_safe(f"【{title} - {section}】\n{body}")
            chunks.append(TextChunk(index=len(chunks), section=section, content=chunk_text))
        if chunks:
            return chunks

    # Fallback if product content has no '## ' markers
    for idx, piece in enumerate(_split_sliding_window(normalized, max_chars=600, overlap=60)):
        chunks.append(
            TextChunk(index=idx, section="product", content=_truncate_safe(f"【{title}】\n{piece}"))
        )
    return chunks


def _chunk_faq(title: str, content: str) -> list[TextChunk]:
    """Split FAQ document so each Q+A pair becomes an independent chunk."""
    normalized = content.replace("\r\n", "\n").strip()
    if not normalized:
        return []

    # Match blocks starting with Q: / Q： / 问: / 问：
    pattern = re.compile(r"(?m)^(?=(?:Q|问)\s*[:：])")
    raw_items = [item.strip() for item in pattern.split(normalized) if item.strip()]

    if len(raw_items) == 1 and not re.match(r"^(?:Q|问)\s*[:：]", raw_items[0]):
        # Fallback: split by double newlines
        raw_items = [item.strip() for item in re.split(r"\n{2,}", normalized) if item.strip()]

    chunks: list[TextChunk] = []
    for idx, item in enumerate(raw_items):
        first_line = item.splitlines()[0][:60]
        chunk_text = _truncate_safe(f"【{title}】\n{item}")
        chunks.append(TextChunk(index=idx, section=first_line, content=chunk_text))
    return chunks


def _chunk_policy_or_logistics(
    title: str,
    content: str,
    max_chars: int = DEFAULT_POLICY_MAX_CHARS,
    overlap: int = DEFAULT_POLICY_OVERLAP,
) -> list[TextChunk]:
    """Split policy/logistics docs by headings then 400-char windows with 60-char overlap."""
    normalized = content.replace("\r\n", "\n").strip()
    if not normalized:
        return []

    sections = re.split(r"(?m)^##\s+", normalized)
    chunks: list[TextChunk] = []

    if len(sections) > 1:
        for raw_sec in sections:
            sec = raw_sec.strip()
            if not sec:
                continue
            lines = sec.splitlines()
            heading = lines[0].strip()
            body = "\n".join(lines[1:]).strip() or heading
            for piece in _split_sliding_window(body, max_chars=max_chars, overlap=overlap):
                chunk_text = _truncate_safe(f"【{title} - {heading}】\n{piece}")
                chunks.append(TextChunk(index=len(chunks), section=heading, content=chunk_text))
        if chunks:
            return chunks

    pieces = _split_sliding_window(normalized, max_chars=max_chars, overlap=overlap)
    for idx, piece in enumerate(pieces):
        chunks.append(
            TextChunk(index=idx, section="body", content=_truncate_safe(f"【{title}】\n{piece}"))
        )
    return chunks


def chunk_document(doc_type: str, title: str, content: str) -> list[TextChunk]:
    """Dispatch chunking strategy based on document type."""
    dtype = (doc_type or "policy").strip().lower()
    if dtype == "product":
        return _chunk_product(title=title, content=content)
    if dtype == "faq":
        return _chunk_faq(title=title, content=content)
    return _chunk_policy_or_logistics(title=title, content=content)
