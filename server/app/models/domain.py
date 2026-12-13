"""Pydantic domain models, REST schemas, and Snapshot v1.0 definitions."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class ProcessRole(str, Enum):
    """Supported actor roles in the Producer-Consumer simulation."""

    PRODUCER = "producer"
    CONSUMER = "consumer"


class ProcessState(str, Enum):
    """Discrete scheduler states mapped to UI color indicators."""

    RUNNING = "running"
    WAITING = "waiting"
    BLOCKED = "blocked"
    IDLE = "idle"
    COMPLETED = "completed"


class UiColor(str, Enum):
    """Canonical color legend from DOCS/user_UI_flow.md."""

    GREEN = "green"
    YELLOW = "yellow"
    GRAY = "gray"


class SemaphoreName(str, Enum):
    """Named synchronization primitives protecting the bounded buffer."""

    MUTEX = "mutex"
    EMPTY = "empty"
    FULL = "full"


class ActorPhase(str, Enum):
    """Deterministic state-machine instruction steps for producers and consumers."""

    IDLE = "IDLE"
    WAIT_EMPTY = "WAIT_EMPTY"
    WAIT_FULL = "WAIT_FULL"
    WAIT_MUTEX = "WAIT_MUTEX"
    PRODUCE_CRITICAL = "PRODUCE_CRITICAL"
    CONSUME_CRITICAL = "CONSUME_CRITICAL"
    SIGNAL_MUTEX = "SIGNAL_MUTEX"
    SIGNAL_FULL = "SIGNAL_FULL"
    SIGNAL_EMPTY = "SIGNAL_EMPTY"


class SimulationStatus(str, Enum):
    """Global execution status of the SimulationEngine."""

    RUNNING = "running"
    PAUSED = "paused"
    IDLE = "idle"


class ControlAction(str, Enum):
    """Allowed playback actions for POST /api/sim/control."""

    PLAY = "play"
    PAUSE = "pause"
    STEP = "step"
    RESET = "reset"
    LOAD_PRESET = "load_preset"


class BufferItem(BaseModel):
    """Single item stored in a bounded buffer slot."""

    id: str
    produced_by: str
    created_step: int = Field(ge=0)


class BufferSlot(BaseModel):
    """Indexed slot within the circular bounded buffer."""

    index: int = Field(ge=0)
    item: BufferItem | None = None


class BufferSnapshot(BaseModel):
    """Buffer state inside Snapshot v1.0."""

    capacity: int = Field(ge=1, le=20)
    in_ptr: int = Field(ge=0)
    out_ptr: int = Field(ge=0)
    slots: list[BufferSlot]


class BufferFrame(BufferSnapshot):
    """Buffer state broadcast over WebSocket frames (includes computed occupancy)."""

    occupancy: int = Field(ge=0)


class SemaphoreSnapshot(BaseModel):
    """Serializable semaphore counter, optional holder, and FIFO wait queue."""

    value: int = Field(ge=0)
    holder: str | None = None
    wait_queue: list[str] = Field(default_factory=list)


class SemaphoresBundle(BaseModel):
    """All three Producer-Consumer semaphores."""

    mutex: SemaphoreSnapshot
    empty: SemaphoreSnapshot
    full: SemaphoreSnapshot


class ProcessSnapshot(BaseModel):
    """Serializable actor record stored inside Snapshot v1.0."""

    id: str
    role: ProcessRole
    state: ProcessState
    ui_color: UiColor
    phase: ActorPhase
    blocked_on: SemaphoreName | None = None
    speed: float = Field(ge=0.25, le=4.0)
    tick_accumulator: float = Field(ge=0.0)
    items_processed: int = Field(ge=0)


class ProcessFrame(ProcessSnapshot):
    """Extended actor state streamed to the React visualizer."""

    name: str
    last_action: str
    current_op: str


class EventLogEntry(BaseModel):
    """Single discrete-step event entry for the live ticker."""

    step: int = Field(ge=0)
    actor: str
    event: str
    detail: str


class MetricsState(BaseModel):
    """Cumulative simulation counters."""

    total_produced: int = Field(ge=0)
    total_consumed: int = Field(ge=0)
    mutex_acquisitions: int = Field(ge=0)
    block_events: int = Field(ge=0)


class SimulationStateFrame(BaseModel):
    """Full WebSocket state_frame payload matching DOCS/api.md."""

    type: Literal["state_frame"] = "state_frame"
    timestamp: str
    status: SimulationStatus
    step_index: int = Field(ge=0)
    global_speed: float = Field(ge=0.25, le=4.0)
    next_item_seq: int = Field(ge=1)
    scenario_file_name: str
    producer_connector_label: str
    consumer_connector_label: str
    buffer: BufferFrame
    semaphores: SemaphoresBundle
    processes: list[ProcessFrame]
    event_log: list[EventLogEntry]
    metrics: MetricsState


class SnapshotMetadata(BaseModel):
    """Metadata block for Snapshot v1.0."""

    scenario_id: str
    preset_id: int | None = None
    scenario_name: str
    file_name: str
    description: str | None = None
    saved_at: str


class SnapshotSimulationData(BaseModel):
    """Complete RAM simulation state captured in Snapshot v1.0."""

    status: SimulationStatus
    step_index: int = Field(ge=0)
    global_speed: float = Field(ge=0.25, le=4.0)
    next_item_seq: int = Field(ge=1)
    buffer: BufferSnapshot
    semaphores: SemaphoresBundle
    processes: list[ProcessSnapshot]
    metrics: MetricsState


class SnapshotV1(BaseModel):
    """Formal v1.0 portable JSON snapshot matching DOCS/db_schema.md."""

    schema_version: Literal["1.0"] = "1.0"
    metadata: SnapshotMetadata
    simulation: SnapshotSimulationData


class PresetResponse(BaseModel):
    """Preset item returned by GET /api/presets."""

    id: int
    slug: str
    name: str
    file_name: str
    description: str
    producer_count: int
    consumer_count: int
    buffer_capacity: int
    default_producer_speed: float
    default_consumer_speed: float
    is_default: bool


class PresetsListResponse(BaseModel):
    """Wrapper returned by GET /api/presets."""

    presets: list[PresetResponse]


class ControlRequest(BaseModel):
    """Request body for POST /api/sim/control."""

    action: ControlAction
    preset_id: int | None = None


class ControlResponse(BaseModel):
    """Response body for POST /api/sim/control."""

    ok: bool = True
    status: SimulationStatus
    step_index: int
    message: str


class ConfigPatchRequest(BaseModel):
    """Partial configuration mutation for PATCH /api/sim/config."""

    producer_count: int | None = Field(default=None, ge=1, le=12)
    consumer_count: int | None = Field(default=None, ge=1, le=12)
    buffer_capacity: int | None = Field(default=None, ge=1, le=20)
    global_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    producer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    consumer_speed: float | None = Field(default=None, ge=0.25, le=4.0)
    actor_speeds: dict[str, float] | None = None

    @field_validator("actor_speeds")
    @classmethod
    def validate_actor_speeds(cls, value: dict[str, float] | None) -> dict[str, float] | None:
        if value is None:
            return None
        for actor_id, speed in value.items():
            if not (0.25 <= speed <= 4.0):
                raise ValueError(f"Speed for {actor_id} must be between 0.25 and 4.0.")
        return value


class ExportRequest(BaseModel):
    """Request body for POST /api/sim/export."""

    scenario_name: str = Field(min_length=1, max_length=120)
    file_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=500)


class ImportRequest(BaseModel):
    """JSON body for POST /api/sim/import."""

    auto_resume: bool = False
    snapshot: SnapshotV1


class ImportResponse(BaseModel):
    """Response body for POST /api/sim/import."""

    ok: bool = True
    restored_scenario: str
    step_index: int
    status: SimulationStatus
    message: str


class ChatRequest(BaseModel):
    """Request body for POST /api/chat."""

    session_id: str = Field(default="default", min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=4000)


class ToolExecutionRecord(BaseModel):
    """Record of an executed Ollama function tool call."""

    tool: str
    arguments: dict[str, Any]
    status: Literal["success", "error"]


class ChatResponse(BaseModel):
    """Response body for POST /api/chat."""

    session_id: str
    reply: str
    tool_calls_executed: list[ToolExecutionRecord]
    simulation_snapshot_summary: dict[str, Any]
    state_frame: SimulationStateFrame | None = None
    model: str
    latency_ms: int
