"""Simulation control, config, snapshot export/import, and WebSocket stream router."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.engine.simulator import EngineError
from app.models.domain import (
    ConfigPatchRequest,
    ControlAction,
    ControlRequest,
    ControlResponse,
    ExportRequest,
    ImportRequest,
    ImportResponse,
    ProcessRole,
    SnapshotV1,
)

router = APIRouter(tags=["simulation"])


async def _broadcast_current_frame(request: Request) -> dict[str, Any]:
    """Serialize current engine frame under lock and broadcast outside lock."""
    engine = request.app.state.engine
    lock = request.app.state.engine_lock
    async with lock:
        frame = engine.to_ws_frame().model_dump(mode="json")
    await request.app.state.ws_manager.broadcast(frame)
    return frame


@router.post("/api/sim/control", response_model=ControlResponse)
async def control_simulation(body: ControlRequest, request: Request) -> ControlResponse:
    """Execute play, pause, step, reset, or load_preset under engine_lock."""
    engine = request.app.state.engine
    lock = request.app.state.engine_lock
    persistence = request.app.state.persistence

    message = ""
    async with lock:
        if body.action == ControlAction.PLAY:
            engine.play()
            message = "Simulation resumed."
        elif body.action == ControlAction.PAUSE:
            engine.pause()
            message = "Simulation paused."
        elif body.action == ControlAction.STEP:
            engine.step_once()
            message = f"Stepped forward to step {engine.step_index}."
        elif body.action == ControlAction.RESET:
            engine.reset()
            message = "Simulation reset."
        elif body.action == ControlAction.LOAD_PRESET:
            if body.preset_id is None:
                raise EngineError(422, "MISSING_PRESET_ID", "preset_id is required when action is load_preset.")
            preset = persistence.get_preset(body.preset_id)
            if preset is None:
                raise EngineError(404, "PRESET_NOT_FOUND", f"Preset {body.preset_id} not found.")
            engine.load_preset(preset)
            message = f"Loaded preset '{preset.name}'."

        status_val = engine.status
        step_val = engine.step_index
        frame = engine.to_ws_frame().model_dump(mode="json")

    await request.app.state.ws_manager.broadcast(frame)
    return ControlResponse(
        ok=True,
        status=status_val,
        step_index=step_val,
        message=message,
    )


@router.patch("/api/sim/config")
async def update_simulation_config(body: ConfigPatchRequest, request: Request) -> dict[str, Any]:
    """Mutate actor counts, buffer capacity, or speed multipliers without resetting progress."""
    engine = request.app.state.engine
    lock = request.app.state.engine_lock

    async with lock:
        engine.apply_config(body)
        frame = engine.to_ws_frame().model_dump(mode="json")
        prod_count = sum(1 for p in engine.processes if p.role == ProcessRole.PRODUCER)
        cons_count = sum(1 for p in engine.processes if p.role == ProcessRole.CONSUMER)
        summary = {
            "ok": True,
            "config": {
                "producer_count": prod_count,
                "consumer_count": cons_count,
                "buffer_capacity": engine.capacity,
                "global_speed": engine.global_speed,
            },
            "semaphores": frame["semaphores"],
        }

    await request.app.state.ws_manager.broadcast(frame)
    return summary


@router.post("/api/sim/export")
async def export_simulation_snapshot(body: ExportRequest, request: Request) -> JSONResponse:
    """Serialize live RAM state to Snapshot v1.0, record metadata in SQLite, and return JSON."""
    engine = request.app.state.engine
    lock = request.app.state.engine_lock
    persistence = request.app.state.persistence

    async with lock:
        snapshot = engine.to_snapshot(
            scenario_name=body.scenario_name,
            file_name=body.file_name,
            description=body.description,
        )

    persistence.upsert_saved_scenario(snapshot)
    return JSONResponse(
        content=snapshot.model_dump(mode="json"),
        headers={
            "Content-Disposition": f'attachment; filename="{snapshot.metadata.file_name}"'
        },
    )


@router.post("/api/sim/import", response_model=ImportResponse)
async def import_simulation_snapshot(request: Request) -> ImportResponse:
    """Restore RAM engine state from a JSON body or multipart .json file upload."""
    content_type = request.headers.get("content-type", "")
    auto_resume = False

    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            auto_resume = str(form.get("auto_resume", "false")).lower() == "true"
            uploaded = form.get("file")
            if uploaded is None or not hasattr(uploaded, "read"):
                raise EngineError(400, "INVALID_UPLOAD", "Expected multipart form field 'file'.")
            raw_bytes = await uploaded.read()
            raw_json = json.loads(raw_bytes.decode("utf-8"))
            snapshot = SnapshotV1.model_validate(raw_json)
        else:
            raw_body = await request.json()
            if isinstance(raw_body, dict) and "snapshot" in raw_body:
                parsed = ImportRequest.model_validate(raw_body)
                auto_resume = parsed.auto_resume
                snapshot = parsed.snapshot
            else:
                snapshot = SnapshotV1.model_validate(raw_body)
    except EngineError:
        raise
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise EngineError(400, "MALFORMED_JSON", "Invalid JSON syntax in snapshot payload.") from exc
    except ValidationError as exc:
        raise EngineError(
            422,
            "INVALID_SNAPSHOT",
            "Snapshot schema validation failed.",
            {"errors": exc.errors()},
        ) from exc

    engine = request.app.state.engine
    lock = request.app.state.engine_lock
    persistence = request.app.state.persistence

    async with lock:
        engine.import_snapshot(snapshot, auto_resume=auto_resume)
        restored_status = engine.status
        restored_step = engine.step_index
        frame = engine.to_ws_frame().model_dump(mode="json")

    persistence.upsert_saved_scenario(snapshot)
    await request.app.state.ws_manager.broadcast(frame)

    return ImportResponse(
        ok=True,
        restored_scenario=snapshot.metadata.scenario_name,
        step_index=restored_step,
        status=restored_status,
        message=f"Snapshot restored at step {restored_step}. Ready to resume.",
    )


@router.websocket("/ws/sim")
async def simulation_websocket(websocket: WebSocket) -> None:
    """Stream initial and live state_frame updates to connected UI clients."""
    ws_manager = websocket.app.state.ws_manager
    engine = websocket.app.state.engine
    lock = websocket.app.state.engine_lock

    await ws_manager.connect(websocket)
    try:
        async with lock:
            initial_frame = engine.to_ws_frame().model_dump(mode="json")
        await ws_manager.send_frame(websocket, initial_frame)

        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
                if isinstance(msg, dict) and msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
            except json.JSONDecodeError:
                pass
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        ws_manager.disconnect(websocket)
