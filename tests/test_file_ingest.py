"""Unit tests for PDF/DOCX/MD/TXT document parsing and file upload ingestion."""

from __future__ import annotations

import io
import json
from typing import Any

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.api.ingest import router as ingest_router
from app.services.kb.parser import (
    build_file_doc_id,
    chunk_parsed_document,
    parse_file_bytes,
)


def _make_sample_docx() -> bytes:
    doc = Document()
    doc.add_heading("东阳渠锦仓储质检规范", level=1)
    doc.add_heading("入库验收流程", level=2)
    doc.add_paragraph("所有大货入库需核对装箱单与抽检尺码标，抽检比例不低于10%。")
    doc.add_heading("退货质检标准", level=2)
    doc.add_paragraph("退回服饰需检查吊牌完整性、有无洗涤痕迹与明显污渍。")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "质检等级"
    table.cell(0, 1).text = "处理方式"
    table.cell(1, 0).text = "A级完好"
    table.cell(1, 1).text = "整烫后重新上架"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_pdf(page_texts: list[str]) -> bytes:
    """Create a valid multi-page PDF with ASCII text using pypdf built-in Helvetica font."""
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=595, height=842)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_ref = writer._add_object(font)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_parse_markdown_and_build_doc_id() -> None:
    raw = "# 报销管理规定\n\n## 差旅标准\n高铁二等座实报实销。\n".encode()
    parsed = parse_file_bytes("财务报销规范.md", raw)
    assert parsed.file_name == "财务报销规范.md"
    assert parsed.file_ext == ".md"
    assert parsed.title == "报销管理规定"
    assert parsed.page_count is None
    assert parsed.metadata["file_name"] == "财务报销规范.md"

    chunks = chunk_parsed_document(parsed, doc_type="company_policy")
    assert len(chunks) >= 1
    assert any(c.section == "差旅标准" for c in chunks)
    assert all(c.page_no is None for c in chunks)

    doc_id = build_file_doc_id("财务报销规范.md", "INTERNAL")
    assert doc_id.startswith("file_")
    assert len(doc_id) <= 64
    assert doc_id == build_file_doc_id("财务报销规范.md", "INTERNAL")


def test_parse_docx_with_headings_and_table() -> None:
    raw = _make_sample_docx()
    parsed = parse_file_bytes("warehouse_sop.docx", raw)
    assert parsed.file_ext == ".docx"
    assert parsed.title == "东阳渠锦仓储质检规范"
    assert "入库验收流程" in parsed.full_text
    assert "A级完好 | 整烫后重新上架" in parsed.full_text

    chunks = chunk_parsed_document(parsed, doc_type="company_policy")
    sections = [c.section for c in chunks]
    assert "入库验收流程" in sections
    assert "退货质检标准" in sections
    assert "附表1" in sections


def test_parse_multipage_pdf_preserves_page_numbers() -> None:
    raw = _make_sample_pdf(["Page one HR policy overview.", "Page two finance approval rules."])
    parsed = parse_file_bytes("company_handbook.pdf", raw)
    assert parsed.file_ext == ".pdf"
    assert parsed.page_count == 2
    assert len(parsed.pages) == 2
    assert parsed.pages[0].page_no == 1
    assert parsed.pages[1].page_no == 2

    chunks = chunk_parsed_document(parsed, doc_type="company_policy")
    assert len(chunks) == 2
    assert chunks[0].page_no == 1
    assert chunks[0].section == "第1页"
    assert chunks[1].page_no == 2
    assert chunks[1].section == "第2页"


def test_parse_file_rejects_unsupported_and_empty() -> None:
    with pytest.raises(ValueError, match="不支持的文件类型"):
        parse_file_bytes("archive.zip", b"PK\x03\x04")
    with pytest.raises(ValueError, match="上传文件为空"):
        parse_file_bytes("empty.md", b"")


def test_upload_kb_file_endpoint_passes_metadata_and_page_no(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_sync_document(self: Any, **kwargs: Any) -> Any:
        captured.update(kwargs)

        class _Res:
            doc_id = kwargs["doc_id"]
            status = "synced"
            chunk_count = len(kwargs["pre_chunks"])
            version = 123456
            error = None

        return _Res()

    from app.services.kb.sync import KBSyncService

    monkeypatch.setattr(KBSyncService, "sync_document", fake_sync_document)

    app = FastAPI()
    app.state.container = object()
    app.include_router(ingest_router)
    client = TestClient(app)

    pdf_bytes = _make_sample_pdf(["Campaign 2024 summary page 1.", "Campaign 2024 ROI page 2."])
    resp = client.post(
        "/api/v1/ingest/kb/file",
        files={"file": ("2024_campaign.pdf", pdf_bytes, "application/pdf")},
        data={"shop_id": "INTERNAL", "doc_type": "campaign_plan"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "synced"
    assert body["file_name"] == "2024_campaign.pdf"
    assert body["page_count"] == 2
    assert body["chunk_count"] == 2
    assert captured["source_ref"] == "2024_campaign.pdf"
    assert captured["metadata"]["file_name"] == "2024_campaign.pdf"
    assert captured["metadata"]["page_count"] == 2
    assert [c.page_no for c in captured["pre_chunks"]] == [1, 2]
    assert json.dumps(captured["metadata"], ensure_ascii=False)
