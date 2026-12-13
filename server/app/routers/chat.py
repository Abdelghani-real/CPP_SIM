"""Local AI chatbot router."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.models.domain import ChatRequest, ChatResponse

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def chat_with_tutor(body: ChatRequest, request: Request) -> ChatResponse:
    """Query local Ollama Qwen 2.5 with live simulation context and tool execution."""
    return await request.app.state.ollama_agent.handle_chat(
        session_id=body.session_id,
        user_message=body.message,
        engine=request.app.state.engine,
        engine_lock=request.app.state.engine_lock,
        ws_manager=request.app.state.ws_manager,
        persistence=request.app.state.persistence,
    )
