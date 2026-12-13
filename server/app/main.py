"""FastAPI application entrypoint, lifespan management, error handlers, and UI serving."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import CLIENT_DIST_DIR, settings
from app.engine.simulator import EngineError, SimulationEngine
from app.routers import chat, presets, simulation
from app.services.ollama_agent import OllamaAgentService
from app.services.persistence import PersistenceService
from app.services.ws_manager import ConnectionManager, simulation_ticker_loop


def create_app(
    db_path=None,
    ollama_agent: OllamaAgentService | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    persistence = PersistenceService(db_path or settings.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        persistence.init_db()
        engine = SimulationEngine()
        default_preset = persistence.get_default_preset()
        if default_preset is not None:
            engine.load_preset(default_preset)

        app.state.persistence = persistence
        app.state.engine = engine
        app.state.engine_lock = asyncio.Lock()
        app.state.ws_manager = ConnectionManager()
        app.state.ollama_agent = ollama_agent or OllamaAgentService()

        stop_event = asyncio.Event()
        ticker_task = asyncio.create_task(
            simulation_ticker_loop(
                engine=app.state.engine,
                engine_lock=app.state.engine_lock,
                ws_manager=app.state.ws_manager,
                stop_event=stop_event,
            )
        )
        try:
            yield
        finally:
            stop_event.set()
            ticker_task.cancel()
            with suppress(asyncio.CancelledError):
                await ticker_task

    app = FastAPI(title=settings.app_title, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:8080",
            "http://localhost:8080",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(EngineError)
    async def handle_engine_error(_request: Request, exc: EngineError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request validation failed.",
                    "details": {"errors": exc.errors()},
                }
            },
        )

    @app.get("/api/health")
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(presets.router)
    app.include_router(simulation.router)
    app.include_router(chat.router)

    if CLIENT_DIST_DIR.is_dir():
        assets_dir = CLIENT_DIST_DIR / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str) -> FileResponse:
            target = CLIENT_DIST_DIR / full_path
            if full_path and target.is_file():
                return FileResponse(target)
            return FileResponse(CLIENT_DIST_DIR / "index.html")

    return app


app = create_app()
