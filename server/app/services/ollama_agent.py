"""Local Ollama Qwen 2.5 async client with live RAM context and tool calling."""

from __future__ import annotations

import asyncio
import json
import re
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

_WORD_NUMBERS: dict[str, int] = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
}

OS_REFUSAL_MESSAGE = (
    "I can only answer Operating Systems (OS II) and Producer-Consumer simulation questions."
)

_OS_KEYWORDS_RE = re.compile(
    r"\b("
    r"os|os2|os\s*ii|operating\s+systems?|concurrency|concurrent|synchroniz\w*|sync|"
    r"producers?|consumers?|buffers?|bounded|slots?|semaphores?|mutex(?:es)?|locks?|unlock\w*|"
    r"deadlocks?|livelocks?|starvation|race\s+conditions?|critical\s+sections?|mutual\s+exclusion|"
    r"atomic\w*|spinlocks?|monitors?|condition\s+variables?|barriers?|schedul\w*|"
    r"context\s+switch\w*|preempt\w*|round\s+robin|fcfs|sjf|priority\s+inversion|"
    r"threads?|pthreads?|process(?:es)?|fork|exec|zombie|orphan|ipc|pipes?|shared\s+memory|"
    r"message\s+passing|virtual\s+memory|paging|page\s+faults?|thrashing|tlb|mmu|swap|"
    r"interrupts?|syscalls?|system\s+calls?|kernels?|cpu|memory|fifo|wait(?:ing)?|signal\w*|"
    r"blocked|running|idle|step|pause|play|resume|reset|speed|preset|snapshot|"
    r"banker|peterson|dekker|dining\s+philosophers|readers\s+writers|state|current\s+state|"
    r"p\d+|c\d+|hi|hello|hey|help"
    r")\b",
    re.IGNORECASE,
)

_OFF_TOPIC_RE = re.compile(
    r"\b(equations?|algebra|calculus|solve\s+for\s+[a-z]|polynomial|quadratic|"
    r"recipe|cook|bake|cake|weather|football|world\s+cup|movie|song|poem|joke)\b",
    re.IGNORECASE,
)


def is_os_or_sim_query(message: str) -> bool:
    """Return True if the prompt is about Operating Systems, concurrency, or this simulation."""
    text = message.strip()
    if not text:
        return False
    has_os_keyword = bool(_OS_KEYWORDS_RE.search(text))
    if _OFF_TOPIC_RE.search(text) and not has_os_keyword:
        return False
    return has_os_keyword


class _ControlArgs(BaseModel):
    action: str = Field(pattern="^(play|pause|step|reset)$")


class _UpdateActorsArgs(BaseModel):
    producers_delta: int | None = None
    consumers_delta: int | None = None
    producer_count: int | None = None
    consumer_count: int | None = None


class _SetSpeedsArgs(BaseModel):
    global_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    producer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    consumer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    actor_id: str | None = None
    actor_speed: float | None = Field(default=None, ge=0.25, le=4.0)


class _BufferCapArgs(BaseModel):
    capacity: int = Field(ge=1, le=20)


def _parse_qty(token: str) -> int:
    lowered = token.strip().lower()
    if lowered.isdigit():
        return int(lowered)
    return _WORD_NUMBERS.get(lowered, 1)


def _extract_fallback_tool_calls(user_message: str) -> list[tuple[str, dict[str, Any]]]:
    """Deterministically parse explicit simulation commands if the 3B model omits tool calls."""
    lower = user_message.lower()
    calls: list[tuple[str, dict[str, Any]]] = []

    if re.search(r"\b(pause|stop)\b", lower):
        calls.append(("control_simulation", {"action": "pause"}))
    elif re.search(r"\b(play|resume|start)\b", lower):
        calls.append(("control_simulation", {"action": "play"}))
    elif re.search(r"\bstep\b", lower):
        calls.append(("control_simulation", {"action": "step"}))
    elif re.search(r"\breset\b", lower):
        calls.append(("control_simulation", {"action": "reset"}))

    actor_args: dict[str, Any] = {}
    qty_pat = r"(?:(\d+|a|an|one|two|three|four|five|six)\s+)?"
    if m := re.search(rf"\b(?:add|create|spawn)\s+{qty_pat}producers?\b", lower):
        actor_args["producers_delta"] = _parse_qty(m.group(1) or "1")
    elif m := re.search(rf"\b(?:remove|delete|drop)\s+{qty_pat}producers?\b", lower):
        actor_args["producers_delta"] = -_parse_qty(m.group(1) or "1")

    if m := re.search(rf"\b(?:add|create|spawn)\s+{qty_pat}consumers?\b", lower):
        actor_args["consumers_delta"] = _parse_qty(m.group(1) or "1")
    elif m := re.search(rf"\b(?:remove|delete|drop)\s+{qty_pat}consumers?\b", lower):
        actor_args["consumers_delta"] = -_parse_qty(m.group(1) or "1")

    if actor_args:
        calls.append(("update_actors", actor_args))

    speed_args: dict[str, Any] = {}
    speed_match = re.search(r"(\d+(?:\.\d+)?)\s*x", lower)
    explicit_speed = float(speed_match.group(1)) if speed_match else None
    if re.search(r"slow\s*(?:down)?\s*producers?", lower):
        speed_args["producer_speed"] = explicit_speed if explicit_speed is not None else 0.5
    elif re.search(r"speed\s*up\s*producers?", lower):
        speed_args["producer_speed"] = explicit_speed if explicit_speed is not None else 2.0

    if re.search(r"slow\s*(?:down)?\s*consumers?", lower):
        speed_args["consumer_speed"] = explicit_speed if explicit_speed is not None else 0.5
    elif re.search(r"speed\s*up\s*consumers?", lower):
        speed_args["consumer_speed"] = explicit_speed if explicit_speed is not None else 2.0

    if speed_args:
        calls.append(("set_speeds", speed_args))

    if m := re.search(r"\bbuffer(?:\s+capacity|\s+size)?\s+(?:to\s+)?(\d+)\b", lower):
        calls.append(("update_buffer_capacity", {"capacity": int(m.group(1))}))

    return calls


def _sanitize_tool_args(
    tool_name: str,
    raw_args: dict[str, Any],
    user_message: str,
) -> dict[str, Any]:
    """Strip unrequested fields hallucinated by small 3B models."""
    lower = user_message.lower()
    if tool_name == "update_actors":
        mentions_prod = "producer" in lower
        mentions_cons = "consumer" in lower
        cleaned = dict(raw_args)
        if mentions_cons and not mentions_prod:
            cleaned.pop("producers_delta", None)
            cleaned.pop("producer_count", None)
        if mentions_prod and not mentions_cons:
            cleaned.pop("consumers_delta", None)
            cleaned.pop("consumer_count", None)
        if cleaned.get("producers_delta"):
            cleaned.pop("producer_count", None)
        if cleaned.get("consumers_delta"):
            cleaned.pop("consumer_count", None)
        return cleaned

    if tool_name == "set_speeds":
        cleaned = dict(raw_args)
        if not cleaned.get("actor_id"):
            cleaned.pop("actor_id", None)
            cleaned.pop("actor_speed", None)
        if "producer" in lower and "consumer" not in lower:
            cleaned.pop("consumer_speed", None)
            if "global" not in lower:
                cleaned.pop("global_speed", None)
        if "consumer" in lower and "producer" not in lower:
            cleaned.pop("producer_speed", None)
            if "global" not in lower:
                cleaned.pop("global_speed", None)
        return cleaned

    return raw_args


def _needs_explanation(user_message: str) -> bool:
    lower = user_message.lower()
    return "?" in lower or any(
        kw in lower for kw in ("explain", "why", "what happens", "how", "describe", "summarize")
    )


def _format_deterministic_tool_reply(
    tool_results: list[dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    """Build a zero-hallucination confirmation directly from executed tool results and RAM state."""
    procs = summary.get("processes", [])
    prods = [p for p in procs if p["role"] == "producer"]
    conss = [p for p in procs if p["role"] == "consumer"]
    sems = summary.get("semaphores", {})

    parts: list[str] = []
    for item in tool_results:
        tool = item["tool"]
        if item["status"] == "error":
            parts.append(f"Could not run {tool}: {item['result'].get('error')}")
        elif tool == "control_simulation":
            parts.append(f"Simulation is now {summary['status']} (step #{summary['step_index']})")
        elif tool == "update_actors":
            parts.append(
                f"Updated actors to {len(prods)} producer(s) and {len(conss)} consumer(s)"
            )
        elif tool == "set_speeds":
            parts.append(
                f"Updated speeds (global {summary['global_speed']}x; "
                f"producers {prods[0]['speed']}x, consumers {conss[0]['speed']}x)"
            )
        elif tool == "update_buffer_capacity":
            parts.append(f"Buffer occupancy is now {summary['buffer_occupancy']}")
        elif tool == "get_simulation_state":
            parts.append(f"Step #{summary['step_index']} ({summary['status']})")

    summary_line = (
        f"Live state: {len(prods)} producer(s), {len(conss)} consumer(s), "
        f"buffer {summary['buffer_occupancy']}, "
        f"semaphores mutex={sems.get('mutex')}, empty={sems.get('empty')}, full={sems.get('full')}."
    )
    return f"{'. '.join(parts)}. {summary_line}" if parts else summary_line


def _format_state_text(summary: dict[str, Any]) -> str:
    """Format live RAM state as clear plain English so 3B models read exact numbers."""
    procs = summary.get("processes", [])
    prods = [p for p in procs if p["role"] == "producer"]
    conss = [p for p in procs if p["role"] == "consumer"]
    sems = summary.get("semaphores", {})
    occ, cap = str(summary.get("buffer_occupancy", "0/0")).split("/")
    prod_list = ", ".join(f"{p['id']}({p['state']}, {p['speed']}x)" for p in prods)
    cons_list = ", ".join(f"{c['id']}({c['state']}, {c['speed']}x)" for c in conss)
    return (
        f"- Status: {summary['status']} | Step: #{summary['step_index']} | Global Speed: {summary['global_speed']}x\n"
        f"- Producers ({len(prods)}): {prod_list}\n"
        f"- Consumers ({len(conss)}): {cons_list}\n"
        f"- Buffer: {occ} of {cap} slots occupied (capacity = {cap}, head = {summary['out_ptr']}, tail = {summary['in_ptr']})\n"
        f"- Semaphores: mutex={sems.get('mutex')} (holder={sems.get('mutex_holder')}), "
        f"empty={sems.get('empty')} (wait_queue={sems.get('empty_wait_queue')}), "
        f"full={sems.get('full')} (wait_queue={sems.get('full_wait_queue')})"
    )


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
            "STRICT SCOPE RULE: You MUST ONLY answer questions related to Operating Systems "
            "(processes, threads, concurrency, synchronization, semaphores, mutexes, deadlocks, "
            "scheduling, memory management, IPC) or this Producer-Consumer simulation. "
            f"If the user asks anything unrelated to Operating Systems, reply ONLY with: {OS_REFUSAL_MESSAGE!r} "
            "Answer concisely (1-3 sentences) using ONLY the exact numbers in LIVE STATE below. "
            "If the user asks to change actors, speeds, buffer size, or playback, "
            "call the matching tool instead of replying with text.\n\n"
            f"LIVE STATE:\n{_format_state_text(summary)}"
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
        """Execute Ollama chat with live RAM context, validated tool calls, and WS broadcast."""
        started = time.perf_counter()

        async with engine_lock:
            initial_summary = engine.live_summary()
            initial_step = engine.step_index

        if not is_os_or_sim_query(user_message) and not _extract_fallback_tool_calls(user_message):
            persistence.record_chat_turn(
                session_id=session_id,
                role="user",
                content=user_message,
                model_name="scope-guard",
                sim_step_index=initial_step,
            )
            persistence.record_chat_turn(
                session_id=session_id,
                role="assistant",
                content=OS_REFUSAL_MESSAGE,
                model_name="scope-guard",
                sim_step_index=initial_step,
            )
            async with engine_lock:
                final_frame = engine.to_ws_frame()
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ChatResponse(
                session_id=session_id,
                reply=OS_REFUSAL_MESSAGE,
                tool_calls_executed=[],
                simulation_snapshot_summary={
                    "step_index": initial_summary["step_index"],
                    "status": initial_summary["status"],
                    "buffer_occupancy": initial_summary["buffer_occupancy"],
                    "semaphores": {
                        "mutex": initial_summary["semaphores"]["mutex"],
                        "empty": initial_summary["semaphores"]["empty"],
                        "full": initial_summary["semaphores"]["full"],
                    },
                },
                state_frame=final_frame,
                model="os-tutor-guard",
                latency_ms=elapsed_ms,
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._build_system_prompt(initial_summary)},
            {"role": "user", "content": user_message},
        ]

        close_client = self._external_client is None
        client = self._external_client or httpx.AsyncClient(timeout=settings.ollama_timeout_seconds)

        try:
            model_name = await self._resolve_model(client)
            first_data = await self._post_chat(client, model_name, messages, tools=OLLAMA_TOOLS)
            assistant_msg = first_data.get("message", {})
            raw_tool_calls = assistant_msg.get("tool_calls") or []

            tool_calls_to_run: list[tuple[str, dict[str, Any]]] = []
            for call in raw_tool_calls:
                fn = call.get("function", {})
                tool_name = fn.get("name", "")
                raw_args = fn.get("arguments") or {}
                if isinstance(raw_args, str):
                    raw_args = json.loads(raw_args)
                tool_calls_to_run.append(
                    (tool_name, _sanitize_tool_args(tool_name, raw_args, user_message))
                )

            # Safety net: if the user issued an explicit simulation command and the 3B model
            # skipped tool calling, run the deterministic parsed tool call(s).
            if not tool_calls_to_run:
                tool_calls_to_run = _extract_fallback_tool_calls(user_message)

            executed_records: list[ToolExecutionRecord] = []
            tool_results: list[dict[str, Any]] = []
            frame_to_broadcast: dict[str, Any] | None = None

            if tool_calls_to_run:
                for tool_name, clean_args in tool_calls_to_run:
                    result_payload, mutated, record = await self._execute_tool(
                        tool_name, clean_args, engine, engine_lock
                    )
                    executed_records.append(record)
                    tool_results.append(
                        {"tool": tool_name, "status": record.status, "result": result_payload}
                    )
                    if mutated:
                        async with engine_lock:
                            frame_to_broadcast = engine.to_ws_frame().model_dump(mode="json")

                if frame_to_broadcast is not None:
                    await ws_manager.broadcast(frame_to_broadcast)

                async with engine_lock:
                    post_summary = engine.live_summary()

                errors = [r["result"].get("error") for r in tool_results if r["status"] == "error"]
                if errors or not _needs_explanation(user_message):
                    reply_text = _format_deterministic_tool_reply(tool_results, post_summary)
                else:
                    synth_messages = [
                        {
                            "role": "system",
                            "content": (
                                "You are reporting the result of an already-completed action and explaining it. "
                                "Do NOT apply any delta again. Quote the EXACT numbers from FINAL STATE "
                                "in 1-2 short sentences.\n\n"
                                f"COMPLETED ACTIONS: {json.dumps(tool_results, separators=(',', ':'))}\n"
                                f"FINAL STATE (ALREADY UPDATED):\n{_format_state_text(post_summary)}"
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                f"User asked: {user_message!r}. "
                                "Explain the outcome using ONLY the exact counts in FINAL STATE."
                            ),
                        },
                    ]
                    second_data = await self._post_chat(client, model_name, synth_messages, tools=None)
                    reply_text = (second_data.get("message", {}).get("content") or "").strip()
            else:
                reply_text = (assistant_msg.get("content") or "").strip()

            if not reply_text:
                reply_text = "Completed your request against the live simulation state."

            async with engine_lock:
                final_summary = engine.live_summary()
                final_step = engine.step_index
                final_frame = engine.to_ws_frame()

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
                state_frame=final_frame,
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
                "temperature": 0.1,
                "num_ctx": 2048,
                "num_predict": 140,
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

                    target_prod: int | None = None
                    if args.producers_delta is not None and args.producers_delta != 0:
                        raw_prod = cur_prod + args.producers_delta
                        if raw_prod < 1 or raw_prod > 12:
                            raise EngineError(
                                422,
                                "ACTOR_BOUNDS",
                                f"Producer count must stay between 1 and 12 (currently {cur_prod}).",
                            )
                        target_prod = raw_prod
                    elif args.producer_count is not None:
                        if args.producer_count < 1 or args.producer_count > 12:
                            raise EngineError(
                                422,
                                "ACTOR_BOUNDS",
                                f"Producer count must stay between 1 and 12 (currently {cur_prod}).",
                            )
                        target_prod = args.producer_count

                    target_cons: int | None = None
                    if args.consumers_delta is not None and args.consumers_delta != 0:
                        raw_cons = cur_cons + args.consumers_delta
                        if raw_cons < 1 or raw_cons > 12:
                            raise EngineError(
                                422,
                                "ACTOR_BOUNDS",
                                f"Consumer count must stay between 1 and 12 (currently {cur_cons}).",
                            )
                        target_cons = raw_cons
                    elif args.consumer_count is not None:
                        if args.consumer_count < 1 or args.consumer_count > 12:
                            raise EngineError(
                                422,
                                "ACTOR_BOUNDS",
                                f"Consumer count must stay between 1 and 12 (currently {cur_cons}).",
                            )
                        target_cons = args.consumer_count

                    if target_prod is None and target_cons is None:
                        raise EngineError(
                            400,
                            "NO_ACTOR_CHANGE",
                            "No valid producer or consumer count change was provided.",
                        )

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
            err_msg = exc.message if isinstance(exc, EngineError) else str(exc)
            return (
                {"ok": False, "error": err_msg},
                False,
                ToolExecutionRecord(
                    tool=tool_name,
                    arguments=raw_args,
                    status="error",
                ),
            )
