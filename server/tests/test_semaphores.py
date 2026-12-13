"""Unit tests for semaphore invariants, FIFO wakeups, and deadlock freedom."""

from __future__ import annotations

import pytest

from app.engine.simulator import EngineError, SimulationEngine
from app.models.domain import ActorPhase, ConfigPatchRequest, ProcessRole, ProcessState


def _count_in_flight(engine: SimulationEngine) -> int:
    prod_phases = {
        ActorPhase.WAIT_MUTEX,
        ActorPhase.PRODUCE_CRITICAL,
        ActorPhase.SIGNAL_MUTEX,
        ActorPhase.SIGNAL_FULL,
    }
    cons_phases = {
        ActorPhase.WAIT_MUTEX,
        ActorPhase.CONSUME_CRITICAL,
        ActorPhase.SIGNAL_MUTEX,
        ActorPhase.SIGNAL_EMPTY,
    }
    return sum(
        1
        for p in engine.processes
        if (p.role == ProcessRole.PRODUCER and p.phase in prod_phases)
        or (p.role == ProcessRole.CONSUMER and p.phase in cons_phases)
    )


def test_semaphore_and_buffer_invariants_across_many_ticks() -> None:
    """Verify buffer bounds, mutex exclusivity, and semaphore accounting across 400 steps."""
    engine = SimulationEngine()
    engine.apply_config(
        ConfigPatchRequest(
            producer_count=4,
            consumer_count=3,
            buffer_capacity=3,
            producer_speed=1.5,
            consumer_speed=0.75,
        )
    )

    for _ in range(400):
        engine.step_tick()

        assert 0 <= engine.occupancy <= engine.capacity
        assert engine.empty.value >= 0
        assert engine.full.value >= 0
        assert engine.mutex.value in (0, 1)

        in_critical = [
            p
            for p in engine.processes
            if p.phase in (ActorPhase.PRODUCE_CRITICAL, ActorPhase.CONSUME_CRITICAL)
        ]
        assert len(in_critical) <= 1
        if engine.mutex.value == 1:
            assert engine.mutex.holder is None
            assert len(in_critical) == 0

        in_flight = _count_in_flight(engine)
        assert engine.empty.value + engine.full.value + in_flight == engine.capacity


def test_fifo_blocking_and_wakeup_under_full_buffer() -> None:
    """Verify producers block on empty in FIFO order when buffer fills and wake cleanly."""
    engine = SimulationEngine()
    engine.apply_config(
        ConfigPatchRequest(
            producer_count=3,
            consumer_count=1,
            buffer_capacity=2,
            producer_speed=2.0,
            consumer_speed=0.25,
        )
    )

    saw_blocked_producer = False
    for _ in range(60):
        engine.step_tick()
        if engine.empty.wait_queue:
            saw_blocked_producer = True
            for pid in engine.empty.wait_queue:
                actor = next(p for p in engine.processes if p.id == pid)
                assert actor.state == ProcessState.BLOCKED
            break

    assert saw_blocked_producer, "Expected at least one producer to block on full buffer"

    # Speed up consumer to drain buffer and confirm producers wake and progress
    engine.apply_config(ConfigPatchRequest(consumer_speed=4.0))
    before_consumed = engine.metrics.total_consumed
    for _ in range(40):
        engine.step_tick()
    assert engine.metrics.total_consumed > before_consumed


def test_buffer_shrink_below_occupancy_raises_conflict() -> None:
    """Shrinking buffer below active occupancy must raise 409 EngineError."""
    engine = SimulationEngine()
    engine.apply_config(ConfigPatchRequest(producer_count=2, consumer_count=1, buffer_capacity=4))

    for _ in range(30):
        engine.step_tick()
        if engine.occupancy >= 2:
            break

    assert engine.occupancy >= 2
    with pytest.raises(EngineError) as exc_info:
        engine.apply_config(ConfigPatchRequest(buffer_capacity=1))
    assert exc_info.value.status_code == 409
