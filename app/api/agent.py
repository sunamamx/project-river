"""Ops Agent Hub chat endpoint."""

from fastapi import APIRouter, Request

from app.core.container import AppContainer
from app.services.agent import AgentChatRequest, AgentChatResponse, OpsAgentOrchestrator

router = APIRouter(prefix="/api/v1/agent", tags=["agent"])


@router.post("/chat", response_model=AgentChatResponse)
async def agent_chat(body: AgentChatRequest, request: Request) -> AgentChatResponse:
    """Run read-only operational analysis & simulation via bounded Tool Calling."""
    container: AppContainer = request.app.state.container
    orchestrator = OpsAgentOrchestrator(container)
    return await orchestrator.chat(body)
