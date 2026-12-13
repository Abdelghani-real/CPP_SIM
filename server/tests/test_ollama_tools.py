"""Mocked Ollama tool-calling and live context injection tests."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.ollama_agent import OllamaAgentService


def test_ollama_tool_call_dispatch_and_state_mutation(tmp_path: Path) -> None:
    """Verify /api/chat executes Qwen tool calls against SimulationEngine and persists history."""
    call_counter = {"count": 0}
    captured_system_prompts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})

        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            call_counter["count"] += 1
            if call_counter["count"] == 1:
                captured_system_prompts.append(body["messages"][0]["content"])
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "set_speeds",
                                        "arguments": {"producer_speed": 0.5},
                                    }
                                },
                                {
                                    "function": {
                                        "name": "update_actors",
                                        "arguments": {"consumers_delta": 2},
                                    }
                                },
                            ],
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "message": {
                        "role": "assistant",
                        "content": "Slowed producers to 0.5x and added 2 consumers.",
                    }
                },
            )
        return httpx.Response(404)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    agent = OllamaAgentService(http_client=mock_client)
    app = create_app(db_path=tmp_path / "chat.db", ollama_agent=agent)

    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={
                "session_id": "test-session",
                "message": "Slow down producers to 0.5x, add 2 consumers, and explain what happens next",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["model"] == "qwen2.5:3b"
        assert "Slowed producers" in data["reply"]
        assert len(data["tool_calls_executed"]) == 2
        assert data["tool_calls_executed"][0]["status"] == "success"
        assert data["tool_calls_executed"][1]["status"] == "success"
        assert "LIVE STATE:" in captured_system_prompts[0]
        assert data["state_frame"] is not None

        with client.websocket_connect("/ws/sim") as ws:
            frame = ws.receive_json()
            producers = [p for p in frame["processes"] if p["role"] == "producer"]
            consumers = [p for p in frame["processes"] if p["role"] == "consumer"]
            assert len(consumers) == 4
            assert all(p["speed"] == 0.5 for p in producers)


def test_sanitization_fallback_and_min_actor_guard(tmp_path: Path) -> None:
    """Verify spurious fields are stripped, omitted tool calls fall back cleanly, and min=1 errors."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})

        if request.url.path == "/api/chat":
            body = json.loads(request.content.decode("utf-8"))
            user_msg = body["messages"][-1]["content"]
            has_tools = "tools" in body

            # Simulate 3B model omitting tool_calls on pass 1 for explicit commands
            if has_tools and user_msg in ("add 1 producer", "remove a consumer"):
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "Hallucinated text without tool call.",
                        }
                    },
                )

            # Simulate 3B model echoing spurious producers_delta=-1 when user asked to add 1 consumer
            if has_tools and user_msg == "Add 1 consumer":
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "update_actors",
                                        "arguments": {"producers_delta": -1, "consumers_delta": 1},
                                    }
                                }
                            ],
                        }
                    },
                )

            return httpx.Response(
                200,
                json={"message": {"role": "assistant", "content": body["messages"][0]["content"]}},
            )
        return httpx.Response(404)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    agent = OllamaAgentService(http_client=mock_client)
    app = create_app(db_path=tmp_path / "guard.db", ollama_agent=agent)

    with TestClient(app) as client:
        # Load Fast Producers / Slow Consumers (3 producers, 1 consumer, capacity 4)
        client.post("/api/sim/control", json={"action": "load_preset", "preset_id": 2})

        # 1. Removing consumer at min=1 must report error status, not success
        rem_res = client.post("/api/chat", json={"session_id": "s1", "message": "remove a consumer"})
        assert rem_res.status_code == 200
        assert rem_res.json()["tool_calls_executed"][0]["status"] == "error"

        # 2. Adding 1 producer when model omitted tool_calls must still add P4 (3 -> 4)
        add_p = client.post("/api/chat", json={"session_id": "s1", "message": "add 1 producer"})
        assert add_p.status_code == 200
        assert add_p.json()["tool_calls_executed"][0]["status"] == "success"
        procs = add_p.json()["state_frame"]["processes"]
        assert sum(1 for p in procs if p["role"] == "producer") == 4

        # 3. Adding 1 consumer with spurious producers_delta=-1 must NOT remove a producer
        add_c = client.post("/api/chat", json={"session_id": "s1", "message": "Add 1 consumer"})
        assert add_c.status_code == 200
        procs2 = add_c.json()["state_frame"]["processes"]
        assert sum(1 for p in procs2 if p["role"] == "producer") == 4
        assert sum(1 for p in procs2 if p["role"] == "consumer") == 2


def test_off_topic_question_refused(tmp_path: Path) -> None:
    """Verify non-OS questions are refused with the OS-only message without calling Ollama."""
    called = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        called["count"] += 1
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "OK"}})

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    agent = OllamaAgentService(http_client=mock_client)
    app = create_app(db_path=tmp_path / "scope.db", ollama_agent=agent)

    with TestClient(app) as client:
        for q in (
            "how to solve an equation with 1 variable",
            "how to solve 2x + 3 = 7",
            "give me a cake recipe",
        ):
            res = client.post("/api/chat", json={"session_id": "s1", "message": q})
            assert res.status_code == 200
            assert "only answer Operating Systems" in res.json()["reply"]
            assert res.json()["tool_calls_executed"] == []
        assert called["count"] == 0


def test_ollama_unreachable_returns_503(tmp_path: Path) -> None:
    """Verify unreachable Ollama returns structured HTTP 503 without crashing app."""

    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(failing_handler))
    agent = OllamaAgentService(http_client=mock_client)
    app = create_app(db_path=tmp_path / "offline.db", ollama_agent=agent)

    with TestClient(app) as client:
        res = client.post(
            "/api/chat",
            json={"session_id": "default", "message": "Explain mutex"},
        )
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "OLLAMA_UNAVAILABLE"
