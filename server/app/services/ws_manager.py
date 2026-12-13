"""WebSocket ConnectionManager and non-blocking asyncio simulation ticker."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from app.config import settings
from app.engine.simulator import SimulationEngine
from app.models.domain import SimulationStatus


class ConnectionManager:
    """Manages active /ws/sim browser clients and broadcasts JSON state frames."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)

    async def send_frame(self, websocket: WebSocket, payload: dict[str, Any]) -> None:
        await websocket.send_json(payload)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        """Broadcast payload to all connected clients, pruning dropped sockets."""
        if not self._connections:
            return
        stale: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except (WebSocketDisconnect, RuntimeError, OSError):
                stale.append(ws)
        for ws in stale:
            self._connections.discard(ws)


async def simulation_ticker_loop(
    engine: SimulationEngine,
    engine_lock: asyncio.Lock,
    ws_manager: ConnectionManager,
    stop_event: asyncio.Event,
) -> None:
    """Advance the simulation engine on a fixed cadence and broadcast outside engine_lock."""
    while not stop_event.is_set():
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(stop_event.wait(), timeout=settings.tick_interval_seconds)
            break

        frame_payload: dict[str, Any] | None = None
        async with engine_lock:
            if engine.status == SimulationStatus.RUNNING:
                engine.step_tick()
                frame_payload = engine.to_ws_frame().model_dump(mode="json")

        if frame_payload is not None:
            await ws_manager.broadcast(frame_payload)
