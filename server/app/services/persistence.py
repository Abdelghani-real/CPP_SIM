"""SQLite persistence layer for presets, saved scenarios, and chat history."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.models.db import Base, ChatHistory, Preset, SavedScenario
from app.models.domain import PresetResponse, SnapshotV1

SEED_PRESETS: tuple[dict[str, object], ...] = (
    {
        "slug": "balanced-default",
        "name": "Balanced (Default)",
        "file_name": "Default_Bounded_Buffer.json",
        "description": "2 producers and 2 consumers sharing a 5-slot buffer at equal 1.0x speed.",
        "producer_count": 2,
        "consumer_count": 2,
        "buffer_capacity": 5,
        "default_producer_speed": 1.0,
        "default_consumer_speed": 1.0,
        "is_default": True,
    },
    {
        "slug": "fast-producer-overflow",
        "name": "Fast Producers / Slow Consumers",
        "file_name": "Fast_Producer_Overflow.json",
        "description": "Demonstrates producers blocking on the empty semaphore when the buffer becomes full.",
        "producer_count": 3,
        "consumer_count": 1,
        "buffer_capacity": 4,
        "default_producer_speed": 2.0,
        "default_consumer_speed": 0.5,
        "is_default": False,
    },
    {
        "slug": "fast-consumer-underflow",
        "name": "Slow Producers / Fast Consumers",
        "file_name": "Fast_Consumer_Underflow.json",
        "description": "Demonstrates consumers blocking on the full semaphore when the buffer is empty.",
        "producer_count": 1,
        "consumer_count": 3,
        "buffer_capacity": 4,
        "default_producer_speed": 0.5,
        "default_consumer_speed": 2.0,
        "is_default": False,
    },
    {
        "slug": "high-mutex-contention",
        "name": "High Mutex Contention",
        "file_name": "High_Mutex_Contention.json",
        "description": "4 producers and 4 consumers competing for a tight 2-slot buffer to highlight FIFO mutex queuing.",
        "producer_count": 4,
        "consumer_count": 4,
        "buffer_capacity": 2,
        "default_producer_speed": 1.5,
        "default_consumer_speed": 1.5,
        "is_default": False,
    },
    {
        "slug": "single-slot-handoff",
        "name": "Single-Slot Rendezvous",
        "file_name": "Single_Slot_Rendezvous.json",
        "description": "Capacity-1 buffer enforcing strict alternating handoff between 1 producer and 1 consumer.",
        "producer_count": 1,
        "consumer_count": 1,
        "buffer_capacity": 1,
        "default_producer_speed": 1.0,
        "default_consumer_speed": 1.0,
        "is_default": False,
    },
)


def compute_snapshot_sha256(snapshot: SnapshotV1) -> str:
    """Compute canonical SHA-256 hex digest of the simulation payload."""
    canonical = json.dumps(
        snapshot.simulation.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class PersistenceService:
    """Encapsulates SQLite engine setup, preset seeding, and CRUD operations."""

    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            f"sqlite:///{db_path}",
            connect_args={"check_same_thread": False},
        )
        self.session_factory = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False)

    def init_db(self) -> None:
        """Create schema tables and idempotently seed built-in presets."""
        Base.metadata.create_all(self.engine)
        with self.session_factory() as session:
            self._seed_presets(session)

    def _seed_presets(self, session: Session) -> None:
        existing_slugs = set(session.scalars(select(Preset.slug)).all())
        for item in SEED_PRESETS:
            if item["slug"] not in existing_slugs:
                session.add(Preset(**item))
        session.commit()

    def list_presets(self) -> list[PresetResponse]:
        """Return all seeded presets ordered by id."""
        with self.session_factory() as session:
            rows = session.scalars(select(Preset).order_by(Preset.id.asc())).all()
            return [
                PresetResponse(
                    id=row.id,
                    slug=row.slug,
                    name=row.name,
                    file_name=row.file_name,
                    description=row.description,
                    producer_count=row.producer_count,
                    consumer_count=row.consumer_count,
                    buffer_capacity=row.buffer_capacity,
                    default_producer_speed=row.default_producer_speed,
                    default_consumer_speed=row.default_consumer_speed,
                    is_default=row.is_default,
                )
                for row in rows
            ]

    def get_preset(self, preset_id: int) -> PresetResponse | None:
        """Fetch a single preset by ID."""
        with self.session_factory() as session:
            row = session.get(Preset, preset_id)
            if row is None:
                return None
            return PresetResponse(
                id=row.id,
                slug=row.slug,
                name=row.name,
                file_name=row.file_name,
                description=row.description,
                producer_count=row.producer_count,
                consumer_count=row.consumer_count,
                buffer_capacity=row.buffer_capacity,
                default_producer_speed=row.default_producer_speed,
                default_consumer_speed=row.default_consumer_speed,
                is_default=row.is_default,
            )

    def get_default_preset(self) -> PresetResponse | None:
        """Fetch the default preset row."""
        with self.session_factory() as session:
            row = session.scalar(select(Preset).where(Preset.is_default.is_(True)))
            if row is None:
                row = session.scalar(select(Preset).order_by(Preset.id.asc()))
            if row is None:
                return None
            return PresetResponse(
                id=row.id,
                slug=row.slug,
                name=row.name,
                file_name=row.file_name,
                description=row.description,
                producer_count=row.producer_count,
                consumer_count=row.consumer_count,
                buffer_capacity=row.buffer_capacity,
                default_producer_speed=row.default_producer_speed,
                default_consumer_speed=row.default_consumer_speed,
                is_default=row.is_default,
            )

    def upsert_saved_scenario(self, snapshot: SnapshotV1) -> str:
        """Record or update metadata for an exported/imported Snapshot v1.0."""
        sha256 = compute_snapshot_sha256(snapshot)
        meta = snapshot.metadata
        sim = snapshot.simulation
        prod_count = sum(1 for p in sim.processes if p.role.value == "producer")
        cons_count = sum(1 for p in sim.processes if p.role.value == "consumer")

        with self.session_factory() as session:
            existing = session.scalar(
                select(SavedScenario).where(SavedScenario.file_name == meta.file_name)
            )
            if existing is not None:
                existing.name = meta.scenario_name
                existing.description = meta.description
                existing.preset_id = meta.preset_id
                existing.producer_count = prod_count
                existing.consumer_count = cons_count
                existing.buffer_capacity = sim.buffer.capacity
                existing.step_index = sim.step_index
                existing.snapshot_sha256 = sha256
                session.commit()
                return existing.id

            row = SavedScenario(
                id=meta.scenario_id,
                preset_id=meta.preset_id,
                name=meta.scenario_name,
                file_name=meta.file_name,
                description=meta.description,
                schema_version=snapshot.schema_version,
                producer_count=prod_count,
                consumer_count=cons_count,
                buffer_capacity=sim.buffer.capacity,
                step_index=sim.step_index,
                snapshot_sha256=sha256,
            )
            session.add(row)
            session.commit()
            return row.id

    def get_recent_chat_turns(self, session_id: str, limit: int = 6) -> list[dict[str, str]]:
        """Load the most recent user/assistant turns for prompt context."""
        with self.session_factory() as session:
            rows = session.scalars(
                select(ChatHistory)
                .where(
                    ChatHistory.session_id == session_id,
                    ChatHistory.role.in_(("user", "assistant")),
                )
                .order_by(ChatHistory.id.desc())
                .limit(limit)
            ).all()
            return [{"role": row.role, "content": row.content} for row in reversed(rows)]

    def record_chat_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        model_name: str,
        sim_step_index: int,
        tool_calls_json: str | None = None,
    ) -> None:
        """Persist a chat message turn into SQLite chat_history."""
        with self.session_factory() as session:
            session.add(
                ChatHistory(
                    session_id=session_id,
                    role=role,
                    content=content,
                    tool_calls_json=tool_calls_json,
                    model_name=model_name,
                    sim_step_index=sim_step_index,
                )
            )
            session.commit()
