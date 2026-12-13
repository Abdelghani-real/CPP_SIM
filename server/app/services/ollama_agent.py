"""Local Ollama Qwen 2.5 async client with live RAM context and tool calling."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import settings
from app.engine.simulator import EngineError, SimulationEngine
from app.models.domain import (
    ChatResponse,
    ConfigPatchRequest,
    ProcessRole,
    ToolExecutionRecord,
)
from app.services.persistence import PersistenceService
from app.services.ws_manager import ConnectionManager

OLLAMA_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_simulation_state",
            "description": "Read the exact current simulation state, buffer occupancy, semaphores, and actor states.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_simulation",
            "description": "Control simulation playback: play, pause, step forward 1 tick, or reset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play", "pause", "step", "reset"],
                    }
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_actors",
            "description": "Add or remove producers/consumers. Pass ONLY the field(s) to change (e.g. consumers_delta: 1 to add 1 consumer).",
            "parameters": {
                "type": "object",
                "properties": {
                    "producers_delta": {"type": "integer"},
                    "consumers_delta": {"type": "integer"},
                    "producer_count": {"type": "integer", "minimum": 1, "maximum": 12},
                    "consumer_count": {"type": "integer", "minimum": 1, "maximum": 12},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_speeds",
            "description": "Update speed multipliers (0.25..4.0). Pass ONLY the specific speed fields to change.",
            "parameters": {
                "type": "object",
                "properties": {
                    "global_speed": {"type": "number", "minimum": 0.25, "maximum": 4.0},
                    "producer_speed": {"type": "number", "minimum": 0.25, "maximum": 4.0},
                    "consumer_speed": {"type": "number", "minimum": 0.25, "maximum": 4.0},
                    "actor_id": {"type": "string"},
                    "actor_speed": {"type": "number", "minimum": 0.25, "maximum": 4.0},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_buffer_capacity",
            "description": "Resize the shared bounded buffer capacity (1..20).",
            "parameters": {
                "type": "object",
                "properties": {
                    "capacity": {"type": "integer", "minimum": 1, "maximum": 20}
                },
                "required": ["capacity"],
            },
        },
    },
]


class _ControlArgs(BaseModel):
    action: str = Field(pattern="^(play|pause|step|reset)$")


class _UpdateActorsArgs(BaseModel):
    producers_delta: int | None = None
    consumers_delta: int | None = None
    producer_count: int | None = Field(default=None, ge=1, le=12)
    consumer_count: int | None = Field(default=None, ge=1, le=12)


class _SetSpeedsArgs(BaseModel):
    global_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    producer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    consumer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    actor_id: str | None = None
    actor_speed: float | None = Field(default=None, ge=0.25, le=4.0)


class _BufferCapArgs(BaseModel):
    capacity: int = Field(ge=1, le=20)


class OllamaAgentService:
    """Handles live RAM context injection, Ollama HTTP chat, and tool dispatch."""

    def __init__(self, http_client: httpx.AsyncClient | None = None) -> None:
        self._external_client = http_client

    async def _resolve_model(self, client: httpx.AsyncClient) -> str:
        """Pick configured Qwen model if installed, otherwise fall back to local qwen2.5:3b."""
        try:
            resp = await client.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
            if resp.status_code == 200:
                models = [m.get("name", "") for m in resp.json().get("models", [])]
                if settings.ollama_model in models:
                    return settings.ollama_model
                if settings.ollama_fallback_model in models:
                    return settings.ollama_fallback_model
                for name in models:
                    if "qwen" in name.lower():
                        return name
        except httpx.HTTPError:
            pass
        return settings.ollama_model

    def _build_system_prompt(self, summary: dict[str, Any]) -> str:
        return (
            "You are the OS Tutor inside Producer-Consumer Lab (Operating Systems II). "
            "Keep replies concise (1-3 sentences) and grounded in the live simulation state below. "
            "Whenever the user asks to change playback, speeds, actors, or buffer size, "
            "call the appropriate tool with only the changed fields.\n\n"
            f"LIVE STATE: {json.dumps(summary, separators=(',', ':'))}"
        )

    async def handle_chat(
        self,
        session_id: str,
        user_message: str,
        engine: SimulationEngine,
        engine_lock: asyncio.Lock,
        ws_manager: ConnectionManager,
        persistence: PersistenceService,
    ) -> ChatResponse:
        """Execute 1-or-2 pass Ollama chat with native tool calling and WebSocket broadcast."""
        started = time.perf_counter()

        async with engine_lock:
            initial_summary = engine.live_summary()
            initial_step = engine.step_index

        recent_turns = persistence.get_recent_chat_turns(session_id, limit=6)
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._build_system_prompt(initial_summary)},
            *recent_turns,
            {"role": "user", "content": user_message},
        ]

        close_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=settings.ollama_timeout_seconds)

        try:
            model_name = await self._resolve_model(client)
            first_data = await self._post_chat(client, model_name, messages, tools=OLLAMA_TOOLS)
            assistant_msg = first_data.get("message", {})
            raw_tool_calls = assistant_msg.get("tool_calls") or []

            executed_records: list[ToolExecutionRecord] = []
            if raw_tool_calls:
                messages.append(assistant_msg)
                frame_to_broadcast: dict[str, Any] | None = None

                for call in raw_tool_calls:
                    fn = call.get("function", {})
                    tool_name = fn.get("name", "")
                    raw_args = fn.get("arguments") or {}
                    if isinstance(raw_args, str):
                        raw_args = json.loads(raw_args)

                    result_payload, mutated, record = await self._execute_tool(
                        tool_name, raw_args, engine, engine_lock
                    )
                    executed_records.append(record)
                    if mutated:
                        async with engine_lock:
                            frame_to_broadcast = engine.to_ws_frame().model_dump(mode="json")

                    messages.append(
                        {
                            "role": "tool",
                            "content": json.dumps(result_payload),
                        }
                    )

                if frame_to_broadcast is not None:
                    await ws_manager.broadcast(frame_to_broadcast)

                second_data = await self._post_chat(client, model_name, messages, tools=None)
                reply_text = (second_data.get("message", {}).get("content") or "").strip()
            else:
                reply_text = (assistant_msg.get("content") or "").strip()

            if not reply_text:
                reply_text = "Completed your request against the live simulation state."

            async with engine_lock:
                final_summary = engine.live_summary()
                final_step = engine.step_index

            persistence.record_chat_turn(
                session_id=session_id,
                role="user",
                content=user_message,
                model_name=model_name,
                sim_step_index=initial_step,
            )
            persistence.record_chat_turn(
                session_id=session_id,
                role="assistant",
                content=reply_text,
                model_name=model_name,
                sim_step_index=final_step,
                tool_calls_json=json.dumps([r.model_dump() for r in executed_records])
                if executed_records
                else None,
            )

            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ChatResponse(
                session_id=session_id,
                reply=reply_text,
                tool_calls_executed=executed_records,
                simulation_snapshot_summary={
                    "step_index": final_summary["step_index"],
                    "status": final_summary["status"],
                    "buffer_occupancy": final_summary["buffer_occupancy"],
                    "semaphores": {
                        "mutex": final_summary["semaphores"]["mutex"],
                        "empty": final_summary["semaphores"]["empty"],
                        "full": final_summary["semaphores"]["full"],
                    },
                },
                model=model_name,
                latency_ms=elapsed_ms,
            )
        finally:
            if close_client:
                await client.aclose()

    async def _post_chat(
        self,
        client: httpx.AsyncClient,
        model_name: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0.2,
                "num_ctx": 2048,
                "num_predict": 160,
            },
        }
        if tools is not None:
            payload["tools"] = tools

        try:
            response = await client.post(f"{settings.ollama_base_url}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise EngineError(
                503,
                "OLLAMA_UNAVAILABLE",
                f"Local Ollama daemon unreachable at {settings.ollama_base_url}.",
                {"detail": str(exc)},
            ) from exc

        if response.status_code != 200:
            raise EngineError(
                503,
                "OLLAMA_ERROR",
                f"Ollama returned HTTP {response.status_code} for model '{model_name}'.",
                {"body": response.text[:300]},
            )
        return response.json()

    async def _execute_tool(
        self,
        tool_name: str,
        raw_args: dict[str, Any],
        engine: SimulationEngine,
        engine_lock: asyncio.Lock,
    ) -> tuple[dict[str, Any], bool, ToolExecutionRecord]:
        try:
            async with engine_lock:
                if tool_name == "get_simulation_state":
                    return (
                        engine.live_summary(),
                        False,
                        ToolExecutionRecord(tool=tool_name, arguments={}, status="success"),
                    )

                if tool_name == "control_simulation":
                    args = _ControlArgs.model_validate(raw_args)
                    if args.action == "play":
                        engine.play()
                    elif args.action == "pause":
                        engine.pause()
                    elif args.action == "step":
                        engine.step_once()
                    elif args.action == "reset":
                        engine.reset()
                    return (
                        {"ok": True, "summary": engine.live_summary()},
                        True,
                        ToolExecutionRecord(
                            tool=tool_name,
                            arguments=args.model_dump(),
                            status="success",
                        ),
                    )

                if tool_name == "update_actors":
                    args = _UpdateActorsArgs.model_validate(raw_args)
                    cur_prod = sum(1 for p in engine.processes if p.role == ProcessRole.PRODUCER)
                    cur_cons = sum(1 for p in engine.processes if p.role == ProcessRole.CONSUMER)
                    if args.producers_delta is not None and args.producers_delta != 0:
                        target_prod = max(1, min(12, cur_prod + args.producers_delta))
                    else:
                        target_prod = args.producer_count

                    if args.consumers_delta is not None and args.consumers_delta != 0:
                        target_cons = max(1, min(12, cur_cons + args.consumers_delta))
                    else:
                        target_cons = args.consumer_count

                    engine.apply_config(
                        ConfigPatchRequest(
                            producer_count=target_prod,
                            consumer_count=target_cons,
                        )
                    )
                    return (
                        {"ok": True, "summary": engine.live_summary()},
                        True,
                        ToolExecutionRecord(
                            tool=tool_name,
                            arguments=args.model_dump(exclude_none=True),
                            status="success",
                        ),
                    )

                if tool_name == "set_speeds":
                    args = _SetSpeedsArgs.model_validate(raw_args)
                    clean_actor_id = args.actor_id.strip() if args.actor_id else ""
                    actor_speeds = (
                        {clean_actor_id: args.actor_speed}
                        if clean_actor_id and args.actor_speed is not None
                        else None
                    )
                    engine.apply_config(
                        ConfigPatchRequest(
                            global_speed=args.global_speed,
                            producer_speed=args.producer_speed,
                            consumer_speed=args.consumer_speed,
                            actor_speeds=actor_speeds,
                        )
                    )
                    return (
                        {"ok": True, "summary": engine.live_summary()},
                        True,
                        ToolExecutionRecord(
                            tool=tool_name,
                            arguments=args.model_dump(exclude_none=True),
                            status="success",
                        ),
                    )

                if tool_name == "update_buffer_capacity":
                    args = _BufferCapArgs.model_validate(raw_args)
                    engine.apply_config(ConfigPatchRequest(buffer_capacity=args.capacity))
                    return (
                        {"ok": True, "summary": engine.live_summary()},
                        True,
                        ToolExecutionRecord(
                            tool=tool_name,
                            arguments=args.model_dump(),
                            status="success",
                        ),
                    )

                raise EngineError(400, "UNKNOWN_TOOL", f"Unsupported tool '{tool_name}'.")
        except (EngineError, ValidationError, ValueError, TypeError) as exc:
            return (
                {"ok": False, "error": str(exc)},
                False,
                ToolExecutionRecord(
                    tool=tool_name,
                    arguments=raw_args,
                    status="error",
                ),
            )
