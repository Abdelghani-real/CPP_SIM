"""In-memory discrete-step SimulationEngine for the Producer-Consumer problem."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.engine.semaphores import CountingSemaphore, Mutex
from app.models.domain import (
    ActorPhase,
    BufferFrame,
    BufferItem,
    BufferSlot,
    BufferSnapshot,
    ConfigPatchRequest,
    EventLogEntry,
    MetricsState,
    PresetResponse,
    ProcessFrame,
    ProcessRole,
    ProcessSnapshot,
    ProcessState,
    SemaphoreName,
    SemaphoresBundle,
    SimulationStateFrame,
    SimulationStatus,
    SnapshotMetadata,
    SnapshotSimulationData,
    SnapshotV1,
    UiColor,
)


class EngineError(Exception):
    """Base domain error mapped to structured API responses."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


_PRODUCER_NEXT_PHASE: dict[ActorPhase, ActorPhase] = {
    ActorPhase.IDLE: ActorPhase.WAIT_EMPTY,
    ActorPhase.WAIT_EMPTY: ActorPhase.WAIT_MUTEX,
    ActorPhase.WAIT_MUTEX: ActorPhase.PRODUCE_CRITICAL,
    ActorPhase.PRODUCE_CRITICAL: ActorPhase.SIGNAL_MUTEX,
    ActorPhase.SIGNAL_MUTEX: ActorPhase.SIGNAL_FULL,
    ActorPhase.SIGNAL_FULL: ActorPhase.IDLE,
}

_CONSUMER_NEXT_PHASE: dict[ActorPhase, ActorPhase] = {
    ActorPhase.IDLE: ActorPhase.WAIT_FULL,
    ActorPhase.WAIT_FULL: ActorPhase.WAIT_MUTEX,
    ActorPhase.WAIT_MUTEX: ActorPhase.CONSUME_CRITICAL,
    ActorPhase.CONSUME_CRITICAL: ActorPhase.SIGNAL_MUTEX,
    ActorPhase.SIGNAL_MUTEX: ActorPhase.SIGNAL_EMPTY,
    ActorPhase.SIGNAL_EMPTY: ActorPhase.IDLE,
}

_PRODUCER_RESERVED_PHASES = {
    ActorPhase.WAIT_MUTEX,
    ActorPhase.PRODUCE_CRITICAL,
    ActorPhase.SIGNAL_MUTEX,
    ActorPhase.SIGNAL_FULL,
}

_CONSUMER_RESERVED_PHASES = {
    ActorPhase.WAIT_MUTEX,
    ActorPhase.CONSUME_CRITICAL,
    ActorPhase.SIGNAL_MUTEX,
    ActorPhase.SIGNAL_EMPTY,
}


def _state_to_ui_color(state: ProcessState) -> UiColor:
    if state == ProcessState.RUNNING:
        return UiColor.GREEN
    if state in (ProcessState.WAITING, ProcessState.BLOCKED):
        return UiColor.YELLOW
    return UiColor.GRAY


def _next_phase(role: ProcessRole, phase: ActorPhase) -> ActorPhase:
    table = _PRODUCER_NEXT_PHASE if role == ProcessRole.PRODUCER else _CONSUMER_NEXT_PHASE
    return table.get(phase, ActorPhase.IDLE)


def _format_operation(role: ProcessRole, phase: ActorPhase, state: ProcessState, in_ptr: int, out_ptr: int) -> str:
    if phase == ActorPhase.WAIT_EMPTY:
        return "wait(empty) [blocked]" if state == ProcessState.BLOCKED else "wait(empty)"
    if phase == ActorPhase.WAIT_FULL:
        return "wait(full) [blocked]" if state == ProcessState.BLOCKED else "wait(full)"
    if phase == ActorPhase.WAIT_MUTEX:
        return "wait(mutex) [blocked]" if state == ProcessState.BLOCKED else "wait(mutex)"
    if phase == ActorPhase.PRODUCE_CRITICAL:
        return f"write(buf[{in_ptr}])"
    if phase == ActorPhase.CONSUME_CRITICAL:
        return f"read(buf[{out_ptr}])"
    if phase == ActorPhase.SIGNAL_MUTEX:
        return "signal(mutex)"
    if phase == ActorPhase.SIGNAL_FULL:
        return "signal(full)"
    if phase == ActorPhase.SIGNAL_EMPTY:
        return "signal(empty)"
    return "make_item()" if role == ProcessRole.PRODUCER else "process_item()"


@dataclass
class ActorRecord:
    """Mutable per-actor runtime state kept in RAM."""

    id: str
    role: ProcessRole
    state: ProcessState = ProcessState.IDLE
    phase: ActorPhase = ActorPhase.IDLE
    blocked_on: SemaphoreName | None = None
    speed: float = 1.0
    tick_accumulator: float = 0.0
    items_processed: int = 0
    last_action: str = "Ready for next cycle"

    @property
    def display_name(self) -> str:
        prefix = "Producer" if self.role == ProcessRole.PRODUCER else "Consumer"
        return f"{prefix} {self.id[1:]}"

    def to_frame(self, in_ptr: int, out_ptr: int) -> ProcessFrame:
        return ProcessFrame(
            id=self.id,
            name=self.display_name,
            role=self.role,
            state=self.state,
            ui_color=_state_to_ui_color(self.state),
            phase=self.phase,
            blocked_on=self.blocked_on,
            speed=self.speed,
            tick_accumulator=round(self.tick_accumulator, 4),
            items_processed=self.items_processed,
            last_action=self.last_action,
            current_op=_format_operation(self.role, self.phase, self.state, in_ptr, out_ptr),
        )

    def to_snapshot(self) -> ProcessSnapshot:
        return ProcessSnapshot(
            id=self.id,
            role=self.role,
            state=self.state,
            ui_color=_state_to_ui_color(self.state),
            phase=self.phase,
            blocked_on=self.blocked_on,
            speed=self.speed,
            tick_accumulator=round(self.tick_accumulator, 4),
            items_processed=self.items_processed,
        )


class SimulationEngine:
    """Deterministic discrete-step Producer-Consumer state machine in RAM."""

    def __init__(self) -> None:
        self.status: SimulationStatus = SimulationStatus.PAUSED
        self.step_index: int = 0
        self.global_speed: float = 1.0
        self.next_item_seq: int = 1
        self.active_preset_id: int | None = 1
        self.active_file_name: str = "Default_Bounded_Buffer.json"

        self.capacity: int = 5
        self.in_ptr: int = 0
        self.out_ptr: int = 0
        self.slots: list[BufferItem | None] = [None] * self.capacity

        self.mutex: Mutex = Mutex()
        self.empty: CountingSemaphore = CountingSemaphore(SemaphoreName.EMPTY, value=self.capacity)
        self.full: CountingSemaphore = CountingSemaphore(SemaphoreName.FULL, value=0)

        self.processes: list[ActorRecord] = []
        self.event_log: list[EventLogEntry] = []
        self.metrics: MetricsState = MetricsState(
            total_produced=0,
            total_consumed=0,
            mutex_acquisitions=0,
            block_events=0,
        )
        self._last_producer_op: str = "wait(empty)"
        self._last_consumer_op: str = "signal(empty)"
        self._reset_internal(2, 2, 1.0, 1.0)

    @property
    def occupancy(self) -> int:
        return sum(1 for item in self.slots if item is not None)

    def _find_actor(self, actor_id: str) -> ActorRecord | None:
        return next((actor for actor in self.processes if actor.id == actor_id), None)

    def _sem_map(self) -> dict[SemaphoreName, CountingSemaphore]:
        return {
            SemaphoreName.MUTEX: self.mutex,
            SemaphoreName.EMPTY: self.empty,
            SemaphoreName.FULL: self.full,
        }

    def _push_event(self, actor: str, event: str, detail: str) -> None:
        self.event_log.insert(
            0,
            EventLogEntry(step=self.step_index, actor=actor, event=event, detail=detail),
        )
        if len(self.event_log) > 25:
            del self.event_log[25:]

    def _reset_internal(
        self,
        producer_count: int,
        consumer_count: int,
        producer_speed: float,
        consumer_speed: float,
    ) -> None:
        self.status = SimulationStatus.PAUSED
        self.step_index = 0
        self.next_item_seq = 1
        self.in_ptr = 0
        self.out_ptr = 0
        self.slots = [None] * self.capacity

        self.mutex = Mutex(value=1)
        self.empty = CountingSemaphore(SemaphoreName.EMPTY, value=self.capacity)
        self.full = CountingSemaphore(SemaphoreName.FULL, value=0)

        self.processes = [
            ActorRecord(id=f"P{i}", role=ProcessRole.PRODUCER, speed=producer_speed)
            for i in range(1, producer_count + 1)
        ] + [
            ActorRecord(id=f"C{i}", role=ProcessRole.CONSUMER, speed=consumer_speed)
            for i in range(1, consumer_count + 1)
        ]

        self.metrics = MetricsState(
            total_produced=0,
            total_consumed=0,
            mutex_acquisitions=0,
            block_events=0,
        )
        self.event_log = []
        self._last_producer_op = "wait(empty)"
        self._last_consumer_op = "signal(empty)"
        self._push_event(
            "SYSTEM",
            "RESET",
            f"Initialized {producer_count} producers, {consumer_count} consumers, capacity {self.capacity}.",
        )

    def load_preset(self, preset: PresetResponse) -> None:
        """Reset engine to a database preset configuration."""
        self.active_preset_id = preset.id
        self.active_file_name = preset.file_name
        self.capacity = preset.buffer_capacity
        self.global_speed = 1.0
        self._reset_internal(
            preset.producer_count,
            preset.consumer_count,
            preset.default_producer_speed,
            preset.default_consumer_speed,
        )

    def reset(self) -> None:
        """Reset buffer, semaphores, and step index while preserving current actor counts and speeds."""
        producers = [p for p in self.processes if p.role == ProcessRole.PRODUCER]
        consumers = [c for c in self.processes if c.role == ProcessRole.CONSUMER]
        prod_speed = producers[0].speed if producers else 1.0
        cons_speed = consumers[0].speed if consumers else 1.0
        self._reset_internal(len(producers) or 2, len(consumers) or 2, prod_speed, cons_speed)

    def play(self) -> None:
        self.status = SimulationStatus.RUNNING

    def pause(self) -> None:
        self.status = SimulationStatus.PAUSED

    def step_once(self) -> None:
        """Pause automatic playback if active and advance exactly 1 discrete tick."""
        self.status = SimulationStatus.PAUSED
        self.step_tick()

    def step_tick(self) -> None:
        """Advance all ready actors according to speed accumulators for one discrete tick."""
        self.step_index += 1
        any_acted = False

        for actor in list(self.processes):
            if actor.state == ProcessState.BLOCKED:
                continue
            actor.tick_accumulator += actor.speed * self.global_speed
            if actor.tick_accumulator >= 1.0:
                actor.tick_accumulator -= 1.0
                self._advance_actor(actor)
                any_acted = True

        # Guarantee progress when stepping manually even if multipliers are < 1.0
        if not any_acted:
            eligible = next((p for p in self.processes if p.state != ProcessState.BLOCKED), None)
            if eligible is not None:
                eligible.tick_accumulator = 0.0
                self._advance_actor(eligible)

    def _advance_actor(self, actor: ActorRecord) -> None:
        if actor.phase == ActorPhase.IDLE:
            actor.phase = _next_phase(actor.role, ActorPhase.IDLE)
            actor.state = ProcessState.RUNNING
            actor.last_action = (
                "Prepared item; entering wait(empty)"
                if actor.role == ProcessRole.PRODUCER
                else "Ready; entering wait(full)"
            )
            return

        if actor.phase == ActorPhase.WAIT_EMPTY:
            self._wait_sem(self.empty, actor)
            self._last_producer_op = "wait(empty)"
            return

        if actor.phase == ActorPhase.WAIT_FULL:
            self._wait_sem(self.full, actor)
            self._last_consumer_op = "wait(full)"
            return

        if actor.phase == ActorPhase.WAIT_MUTEX:
            acquired = self._wait_sem(self.mutex, actor)
            if acquired:
                self.metrics.mutex_acquisitions += 1
            return

        if actor.phase == ActorPhase.PRODUCE_CRITICAL:
            item_id = f"ITEM-{self.next_item_seq}"
            self.next_item_seq += 1
            slot_idx = self.in_ptr
            self.slots[slot_idx] = BufferItem(
                id=item_id,
                produced_by=actor.id,
                created_step=self.step_index,
            )
            self.in_ptr = (self.in_ptr + 1) % self.capacity
            actor.items_processed += 1
            self.metrics.total_produced += 1
            actor.phase = ActorPhase.SIGNAL_MUTEX
            actor.state = ProcessState.RUNNING
            actor.last_action = f"Wrote {item_id} into buf[{slot_idx}]"
            self._push_event(actor.id, "PRODUCE_CRITICAL", f"{actor.id} wrote {item_id} at slot [{slot_idx}].")
            return

        if actor.phase == ActorPhase.CONSUME_CRITICAL:
            slot_idx = self.out_ptr
            consumed = self.slots[slot_idx]
            item_id = consumed.id if consumed is not None else f"ITEM-{self.next_item_seq}"
            self.slots[slot_idx] = None
            self.out_ptr = (self.out_ptr + 1) % self.capacity
            actor.items_processed += 1
            self.metrics.total_consumed += 1
            actor.phase = ActorPhase.SIGNAL_MUTEX
            actor.state = ProcessState.RUNNING
            actor.last_action = f"Read {item_id} from buf[{slot_idx}]"
            self._push_event(actor.id, "CONSUME_CRITICAL", f"{actor.id} consumed {item_id} from slot [{slot_idx}].")
            return

        if actor.phase == ActorPhase.SIGNAL_MUTEX:
            self._signal_sem(self.mutex, actor)
            return

        if actor.phase == ActorPhase.SIGNAL_FULL:
            self._signal_sem(self.full, actor)
            self._last_producer_op = "signal(full)"
            return

        if actor.phase == ActorPhase.SIGNAL_EMPTY:
            self._signal_sem(self.empty, actor)
            self._last_consumer_op = "signal(empty)"

    def _wait_sem(self, sem: CountingSemaphore, actor: ActorRecord) -> bool:
        prev_val = sem.value
        if sem.wait(actor.id):
            actor.blocked_on = None
            actor.phase = _next_phase(actor.role, actor.phase)
            actor.state = ProcessState.RUNNING
            actor.last_action = f"Acquired {sem.name.value} ({prev_val} -> {sem.value})"
            self._push_event(
                actor.id,
                f"WAIT_{sem.name.value.upper()}",
                f"{actor.id} acquired {sem.name.value} ({prev_val} -> {sem.value}).",
            )
            return True

        actor.blocked_on = sem.name
        actor.state = ProcessState.BLOCKED
        self.metrics.block_events += 1
        actor.last_action = f"wait({sem.name.value}) -> blocked ({sem.name.value} == 0)"
        self._push_event(
            actor.id,
            "BLOCKED",
            f"{actor.id} called wait({sem.name.value}) -> blocked ({sem.name.value} == 0).",
        )
        return False

    def _signal_sem(self, sem: CountingSemaphore, actor: ActorRecord) -> None:
        prev_val = sem.value
        woken_id = sem.signal()
        if woken_id is not None:
            woken_actor = self._find_actor(woken_id)
            if woken_actor is not None:
                woken_actor.blocked_on = None
                if sem.is_mutex:
                    self.metrics.mutex_acquisitions += 1
                woken_actor.phase = _next_phase(woken_actor.role, woken_actor.phase)
                woken_actor.state = ProcessState.WAITING
                woken_actor.last_action = f"Woken from {sem.name.value} queue; ready for next tick"
                self._push_event(
                    actor.id,
                    f"SIGNAL_{sem.name.value.upper()}",
                    f"{actor.id} signaled {sem.name.value} and woke {woken_actor.id} from FIFO queue.",
                )
        else:
            self._push_event(
                actor.id,
                f"SIGNAL_{sem.name.value.upper()}",
                f"{actor.id} signaled {sem.name.value} ({prev_val} -> {sem.value}).",
            )

        next_phase = _next_phase(actor.role, actor.phase)
        actor.phase = next_phase
        if next_phase == ActorPhase.IDLE:
            actor.state = ProcessState.IDLE
            actor.last_action = "Completed cycle; resting in IDLE"
        else:
            actor.state = ProcessState.RUNNING
            actor.last_action = f"Released {sem.name.value}; proceeding to {next_phase.value}"

    def apply_config(self, patch: ConfigPatchRequest) -> None:
        """Apply partial configuration updates while enforcing semaphore invariants."""
        if patch.actor_speeds:
            for actor_id in patch.actor_speeds:
                if self._find_actor(actor_id) is None:
                    raise EngineError(
                        404,
                        "ACTOR_NOT_FOUND",
                        f"Actor '{actor_id}' does not exist.",
                        {"actor_id": actor_id},
                    )

        if patch.buffer_capacity is not None:
            self._resize_buffer(patch.buffer_capacity)

        if patch.producer_count is not None:
            self._resize_role(ProcessRole.PRODUCER, patch.producer_count)

        if patch.consumer_count is not None:
            self._resize_role(ProcessRole.CONSUMER, patch.consumer_count)

        if patch.global_speed is not None:
            self.global_speed = patch.global_speed

        if patch.producer_speed is not None:
            for actor in self.processes:
                if actor.role == ProcessRole.PRODUCER:
                    actor.speed = patch.producer_speed

        if patch.consumer_speed is not None:
            for actor in self.processes:
                if actor.role == ProcessRole.CONSUMER:
                    actor.speed = patch.consumer_speed

        if patch.actor_speeds:
            for actor_id, speed in patch.actor_speeds.items():
                actor = self._find_actor(actor_id)
                if actor is not None:
                    actor.speed = speed

    def _resize_buffer(self, new_capacity: int) -> None:
        if new_capacity == self.capacity:
            return
        occ = self.occupancy
        if new_capacity < occ:
            raise EngineError(
                409,
                "INVALID_CONFIGURATION",
                f"Buffer capacity cannot be reduced below current occupancy ({occ} items).",
                {"requested_capacity": new_capacity, "current_occupancy": occ},
            )

        delta = new_capacity - self.capacity
        if delta > 0:
            self.slots.extend([None] * delta)
            self.empty.value += delta
            while self.empty.value > 0 and self.empty.wait_queue:
                self.empty.value -= 1
                woken_id = self.empty.wait_queue.pop(0)
                woken = self._find_actor(woken_id)
                if woken is not None:
                    woken.blocked_on = None
                    woken.phase = _next_phase(woken.role, woken.phase)
                    woken.state = ProcessState.WAITING
                    woken.last_action = "Woken from empty queue after buffer resize"
        else:
            if self.empty.value + delta < 0:
                raise EngineError(
                    409,
                    "INVALID_CONFIGURATION",
                    "Cannot shrink buffer while empty semaphore reservations are in flight.",
                    {"requested_capacity": new_capacity, "empty_value": self.empty.value},
                )
            active_items = [item for item in self.slots if item is not None]
            self.slots = active_items + [None] * (new_capacity - len(active_items))
            self.out_ptr = 0
            self.in_ptr = len(active_items) % new_capacity
            self.empty.value += delta

        self.capacity = new_capacity

    def _resize_role(self, role: ProcessRole, target_count: int) -> None:
        existing = [p for p in self.processes if p.role == role]
        if target_count > len(existing):
            prefix = "P" if role == ProcessRole.PRODUCER else "C"
            used_nums = {int(p.id[1:]) for p in existing if p.id[1:].isdigit()}
            default_speed = existing[0].speed if existing else 1.0
            next_num = 1
            for _ in range(target_count - len(existing)):
                while next_num in used_nums:
                    next_num += 1
                used_nums.add(next_num)
                self.processes.append(
                    ActorRecord(id=f"{prefix}{next_num}", role=role, speed=default_speed)
                )
            return

        if target_count < len(existing):
            to_remove = len(existing) - target_count
            priority_order = [
                ProcessState.IDLE,
                ProcessState.COMPLETED,
                ProcessState.WAITING,
                ProcessState.BLOCKED,
                ProcessState.RUNNING,
            ]
            for st in priority_order:
                if to_remove == 0:
                    break
                candidates = [
                    p
                    for p in reversed(self.processes)
                    if p.role == role and p.state == st and self.mutex.holder != p.id
                ]
                for cand in candidates:
                    if to_remove == 0:
                        break
                    # Avoid removing actors carrying in-flight empty/full reservations
                    if self._has_in_flight_reservation(cand):
                        continue
                    self._remove_actor(cand.id)
                    to_remove -= 1

            if to_remove > 0:
                raise EngineError(
                    409,
                    "ACTOR_IN_CRITICAL_SECTION",
                    f"Cannot safely remove {role.value} while active inside critical section or semaphore handoff.",
                    {"role": role.value, "remaining_to_remove": to_remove},
                )

    def _has_in_flight_reservation(self, actor: ActorRecord) -> bool:
        if actor.role == ProcessRole.PRODUCER:
            return actor.phase in _PRODUCER_RESERVED_PHASES
        return actor.phase in _CONSUMER_RESERVED_PHASES

    def _remove_actor(self, actor_id: str) -> None:
        self.processes = [p for p in self.processes if p.id != actor_id]
        for sem in self._sem_map().values():
            sem.remove_waiter(actor_id)

    def to_ws_frame(self) -> SimulationStateFrame:
        """Build a complete WebSocket state_frame payload."""
        return SimulationStateFrame(
            timestamp=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            status=self.status,
            step_index=self.step_index,
            global_speed=self.global_speed,
            next_item_seq=self.next_item_seq,
            scenario_file_name=self.active_file_name,
            producer_connector_label=self._last_producer_op,
            consumer_connector_label=self._last_consumer_op,
            buffer=BufferFrame(
                capacity=self.capacity,
                occupancy=self.occupancy,
                in_ptr=self.in_ptr,
                out_ptr=self.out_ptr,
                slots=[
                    BufferSlot(index=idx, item=item)
                    for idx, item in enumerate(self.slots)
                ],
            ),
            semaphores=SemaphoresBundle(
                mutex=self.mutex.to_snapshot(),
                empty=self.empty.to_snapshot(),
                full=self.full.to_snapshot(),
            ),
            processes=[p.to_frame(self.in_ptr, self.out_ptr) for p in self.processes],
            event_log=list(self.event_log),
            metrics=self.metrics.model_copy(),
        )

    def to_snapshot(
        self,
        scenario_name: str,
        file_name: str | None = None,
        description: str | None = None,
    ) -> SnapshotV1:
        """Serialize complete in-memory simulation state into Snapshot v1.0."""
        raw_name = (file_name or scenario_name.strip().replace(" ", "_")).strip()
        if not raw_name.lower().endswith(".json"):
            raw_name = f"{raw_name}.json"

        return SnapshotV1(
            schema_version="1.0",
            metadata=SnapshotMetadata(
                scenario_id=f"scn_{uuid.uuid4().hex[:8]}",
                preset_id=self.active_preset_id,
                scenario_name=scenario_name.strip(),
                file_name=raw_name,
                description=description.strip() if description else None,
                saved_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            ),
            simulation=SnapshotSimulationData(
                status=SimulationStatus.PAUSED,
                step_index=self.step_index,
                global_speed=self.global_speed,
                next_item_seq=self.next_item_seq,
                buffer=BufferSnapshot(
                    capacity=self.capacity,
                    in_ptr=self.in_ptr,
                    out_ptr=self.out_ptr,
                    slots=[
                        BufferSlot(index=idx, item=item)
                        for idx, item in enumerate(self.slots)
                    ],
                ),
                semaphores=SemaphoresBundle(
                    mutex=self.mutex.to_snapshot(),
                    empty=self.empty.to_snapshot(),
                    full=self.full.to_snapshot(),
                ),
                processes=[p.to_snapshot() for p in self.processes],
                metrics=self.metrics.model_copy(),
            ),
        )

    def import_snapshot(self, snapshot: SnapshotV1, auto_resume: bool = False) -> None:
        """Validate invariants and hydrate exact simulation state from Snapshot v1.0."""
        sim = snapshot.simulation
        buf = sim.buffer
        if len(buf.slots) != buf.capacity:
            raise EngineError(
                422,
                "INVALID_SNAPSHOT",
                f"Buffer slots length ({len(buf.slots)}) does not match capacity ({buf.capacity}).",
            )
        if buf.in_ptr >= buf.capacity or buf.out_ptr >= buf.capacity:
            raise EngineError(
                422,
                "INVALID_SNAPSHOT",
                "Buffer in_ptr/out_ptr out of bounds for capacity.",
            )

        proc_ids = {p.id for p in sim.processes}
        sems = sim.semaphores
        for sem_name, sem in (("mutex", sems.mutex), ("empty", sems.empty), ("full", sems.full)):
            for waiter_id in sem.wait_queue:
                if waiter_id not in proc_ids:
                    raise EngineError(
                        422,
                        "INVALID_SNAPSHOT",
                        f"Unknown process ID '{waiter_id}' in {sem_name}.wait_queue.",
                    )
        if sems.mutex.holder is not None and sems.mutex.holder not in proc_ids:
            raise EngineError(
                422,
                "INVALID_SNAPSHOT",
                f"Unknown mutex holder '{sems.mutex.holder}'.",
            )

        in_flight = sum(
            1
            for p in sim.processes
            if (p.role == ProcessRole.PRODUCER and p.phase in _PRODUCER_RESERVED_PHASES)
            or (p.role == ProcessRole.CONSUMER and p.phase in _CONSUMER_RESERVED_PHASES)
        )
        if sems.empty.value + sems.full.value + in_flight != buf.capacity:
            raise EngineError(
                422,
                "INVALID_SNAPSHOT",
                "Semaphore invariant violated: empty + full + in-flight reservations must equal buffer capacity.",
                {
                    "empty": sems.empty.value,
                    "full": sems.full.value,
                    "in_flight": in_flight,
                    "capacity": buf.capacity,
                },
            )

        ordered_slots = sorted(buf.slots, key=lambda s: s.index)
        self.capacity = buf.capacity
        self.in_ptr = buf.in_ptr
        self.out_ptr = buf.out_ptr
        self.slots = [slot.item for slot in ordered_slots]

        self.mutex = Mutex(
            value=sems.mutex.value,
            holder=sems.mutex.holder,
            wait_queue=sems.mutex.wait_queue,
        )
        self.empty = CountingSemaphore(
            SemaphoreName.EMPTY,
            value=sems.empty.value,
            holder=sems.empty.holder,
            wait_queue=sems.empty.wait_queue,
        )
        self.full = CountingSemaphore(
            SemaphoreName.FULL,
            value=sems.full.value,
            holder=sems.full.holder,
            wait_queue=sems.full.wait_queue,
        )

        self.processes = [
            ActorRecord(
                id=p.id,
                role=p.role,
                state=p.state,
                phase=p.phase,
                blocked_on=p.blocked_on,
                speed=p.speed,
                tick_accumulator=p.tick_accumulator,
                items_processed=p.items_processed,
                last_action=f"Restored at step #{sim.step_index}",
            )
            for p in sim.processes
        ]

        self.status = SimulationStatus.RUNNING if auto_resume else SimulationStatus.PAUSED
        self.step_index = sim.step_index
        self.global_speed = sim.global_speed
        self.next_item_seq = sim.next_item_seq
        self.active_preset_id = snapshot.metadata.preset_id
        self.active_file_name = snapshot.metadata.file_name
        self.metrics = sim.metrics.model_copy()
        self._push_event(
            "SYSTEM",
            "IMPORT_SNAPSHOT",
            f"Restored '{snapshot.metadata.scenario_name}' at step #{sim.step_index}.",
        )

    def live_summary(self) -> dict[str, Any]:
        """Lightweight summary injected into AI prompts and chat responses."""
        return {
            "step_index": self.step_index,
            "status": self.status.value,
            "global_speed": self.global_speed,
            "buffer_occupancy": f"{self.occupancy}/{self.capacity}",
            "in_ptr": self.in_ptr,
            "out_ptr": self.out_ptr,
            "semaphores": {
                "mutex": self.mutex.value,
                "mutex_holder": self.mutex.holder,
                "empty": self.empty.value,
                "empty_wait_queue": list(self.empty.wait_queue),
                "full": self.full.value,
                "full_wait_queue": list(self.full.wait_queue),
            },
            "processes": [
                {
                    "id": p.id,
                    "role": p.role.value,
                    "state": p.state.value,
                    "phase": p.phase.value,
                    "blocked_on": p.blocked_on.value if p.blocked_on else None,
                    "speed": p.speed,
                }
                for p in self.processes
            ],
        }
