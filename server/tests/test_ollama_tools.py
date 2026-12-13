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
                "message": "Slow down producers to 0.5x and add 2 consumers",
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

        with client.websocket_connect("/ws/sim") as ws:
            frame = ws.receive_json()
            producers = [p for p in frame["processes"] if p["role"] == "producer"]
            consumers = [p for p in frame["processes"] if p["role"] == "consumer"]
            assert len(consumers) == 4
            assert all(p["speed"] == 0.5 for p in producers)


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
