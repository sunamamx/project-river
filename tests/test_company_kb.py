"""Unit tests for enterprise RAG knowledge base (INTERNAL isolation & Ops Agent tool)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services.agent.tools import OPENAI_TOOL_DEFINITIONS, OpsAgentToolkit
from app.services.ingest import KBDocumentIngestItem
from scripts.seed_company_kb import COMPANY_KB_DOCS_SEED
from tests.conftest import make_mock_container


def test_company_kb_seed_schema_and_isolation() -> None:
    """Verify all company KB seed docs pass schema validation and follow layered isolation."""
    items = [KBDocumentIngestItem(**d) for d in COMPANY_KB_DOCS_SEED]
    assert len(items) == 8

    public_docs = [d for d in items if d.shop_id == "GLOBAL"]
    internal_docs = [d for d in items if d.shop_id == "INTERNAL"]

    assert len(public_docs) == 1
    assert public_docs[0].doc_type == "company_profile"
    assert "东阳渠锦贸易有限公司" in public_docs[0].title

    internal_types = {d.doc_type for d in internal_docs}
    assert internal_types == {"company_policy", "campaign_plan", "staff_directory"}


@pytest.mark.asyncio
async def test_ops_agent_search_company_knowledge_tool() -> None:
    """Verify Ops Agent exposes search_company_knowledge and queries INTERNAL + GLOBAL."""
    tool_names = {t["function"]["name"] for t in OPENAI_TOOL_DEFINITIONS}
    assert "search_company_knowledge" in tool_names

    container = make_mock_container()
    kb_sync = SimpleNamespace(
        search=AsyncMock(
            return_value={
                "kb_top_score": 0.8123,
                "kb_hits": [
                    {
                        "doc_id": "internal_policy_finance_reimbursement",
                        "doc_type": "company_policy",
                        "shop_id": "INTERNAL",
                        "title": "东阳渠锦贸易有限公司财务报销、采购审批与绩效薪酬制度",
                        "score": 0.8123,
                        "content": "每月15日统一打款至工资卡",
                    }
                ],
            }
        )
    )
    toolkit = OpsAgentToolkit(container=container, kb_sync=kb_sync)  # type: ignore[arg-type]
    res = await toolkit.execute(
        "search_company_knowledge",
        {"query": "报销什么时候打款", "doc_types": ["company_policy"], "top_k": 3},
    )

    assert res["count"] == 1
    assert res["top_score"] == 0.8123
    assert res["items"][0]["shop_id"] == "INTERNAL"

    kb_sync.search.assert_awaited_once()
    call_kwargs = kb_sync.search.await_args.kwargs
    assert call_kwargs["shop_id"] == "INTERNAL"
    assert call_kwargs["include_global"] is True
    assert call_kwargs["include_qa_memory"] is False
    assert call_kwargs["doc_types"] == ["company_policy"]
