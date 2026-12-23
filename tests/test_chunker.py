"""Unit tests for type-aware document chunker and product KB rendering."""

from decimal import Decimal

from app.services.kb.chunker import (
    MAX_MILVUS_CONTENT_BYTES,
    chunk_document,
    compute_content_hash,
    render_product_kb_content,
    truncate_utf8_bytes,
)


def test_content_hash_normalizes_line_endings() -> None:
    h1 = compute_content_hash("第一行\r\n第二行\r\n")
    h2 = compute_content_hash("第一行\n第二行")
    assert h1 == h2
    assert len(h1) == 64


def test_product_chunker_keeps_size_chart_intact() -> None:
    product = {
        "title": "重磅380g纯棉连帽卫衣",
        "sku_code": "XCM-HD-380",
        "category": "卫衣",
        "price": Decimal("129.00"),
        "selling_points": "380g精梳纯棉，不起球不变形",
        "specs_json": {
            "fabric": "100%纯棉",
            "colors": ["炭黑色", "燕麦灰"],
            "size_chart": [
                {"尺码": "M", "建议身高": "165-172cm", "建议体重": "100-125斤"},
                {"尺码": "L", "建议身高": "170-178cm", "建议体重": "125-145斤"},
                {"尺码": "XL", "建议身高": "175-183cm", "建议体重": "145-165斤"},
                {"尺码": "2XL", "建议身高": "180-188cm", "建议体重": "165-190斤"},
            ],
            "size_tip": "微宽松，按正常体重选即可",
            "care": "冷水轻柔机洗",
        },
    }
    rendered = render_product_kb_content(product)
    chunks = chunk_document("product", product["title"], rendered)

    assert len(chunks) == 3
    size_chunk = next(c for c in chunks if "尺码" in c.section)
    for size in ("M", "L", "XL", "2XL"):
        assert f"尺码:{size}" in size_chunk.content
    assert "选码建议" in size_chunk.content


def test_faq_chunker_splits_per_qa_pair() -> None:
    faq_text = (
        "Q: 支持7天无理由退货吗？\n"
        "A: 支持，吊牌完整即可。\n\n"
        "Q: 什么时候发货？\n"
        "A: 现货48小时内发货。\n\n"
        "问：可以开发票吗？\n"
        "答：确认收货后在订单页申请电子发票。"
    )
    chunks = chunk_document("faq", "全店FAQ", faq_text)
    assert len(chunks) == 3
    assert "7天无理由" in chunks[0].content
    assert "什么时候发货" in chunks[1].content
    assert "开发票" in chunks[2].content


def test_policy_chunker_respects_max_chars_and_overlap() -> None:
    long_para = "退换货规则说明：" + ("请保留完整吊牌与原包装，" * 45)
    chunks = chunk_document("policy", "售后规则", long_para)
    assert len(chunks) >= 2
    # Each chunk body (excluding title prefix) respects sliding window sizing
    for chunk in chunks:
        assert len(chunk.content) <= 500


def test_truncate_utf8_bytes_respects_multibyte_chinese_limit() -> None:
    # 800 Chinese chars = 2400 UTF-8 bytes (> Milvus VARCHAR 2048 bytes)
    long_chinese = "尺码推荐表详情" * 120
    truncated = truncate_utf8_bytes(long_chinese, max_bytes=200, suffix="...")
    assert len(truncated.encode("utf-8")) <= 200
    assert truncated.endswith("...")

    # Oversized single product block must also stay under MAX_MILVUS_CONTENT_BYTES
    chunks = chunk_document("product", "超长尺码商品", f"## 完整尺码推荐表\n{long_chinese}")
    assert len(chunks) == 1
    assert len(chunks[0].content.encode("utf-8")) <= MAX_MILVUS_CONTENT_BYTES
