"""Presets REST router."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.models.domain import PresetsListResponse

router = APIRouter(prefix="/api", tags=["presets"])


@router.get("/presets", response_model=PresetsListResponse)
async def list_presets(request: Request) -> PresetsListResponse:
    """Return all seeded Producer-Consumer educational presets."""
    presets = request.app.state.persistence.list_presets()
    return PresetsListResponse(presets=presets)
