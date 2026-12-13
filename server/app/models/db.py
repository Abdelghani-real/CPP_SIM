
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    """Declarative base for SQLite relational metadata tables."""


class Preset(Base):
    """Immutable/seeded Producer-Consumer educational presets."""

    __tablename__ = "presets"
    __table_args__ = (
        CheckConstraint("producer_count BETWEEN 1 AND 12", name="ck_presets_producer_count"),
        CheckConstraint("consumer_count BETWEEN 1 AND 12", name="ck_presets_consumer_count"),
        CheckConstraint("buffer_capacity BETWEEN 1 AND 20", name="ck_presets_buffer_capacity"),
        CheckConstraint(
            "default_producer_speed BETWEEN 0.25 AND 4.0",
            name="ck_presets_prod_speed",
        ),
        CheckConstraint(
            "default_consumer_speed BETWEEN 0.25 AND 4.0",
            name="ck_presets_cons_speed",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    file_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    producer_count: Mapped[int] = mapped_column(Integer, nullable=False)
    consumer_count: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    default_producer_speed: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    default_consumer_speed: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)


class SavedScenario(Base):
    """Metadata index for exported JSON Snapshot v1.0 files."""

    __tablename__ = "saved_scenarios"
    __table_args__ = (
        CheckConstraint("producer_count BETWEEN 1 AND 12", name="ck_saved_producer_count"),
        CheckConstraint("consumer_count BETWEEN 1 AND 12", name="ck_saved_consumer_count"),
        CheckConstraint("buffer_capacity BETWEEN 1 AND 20", name="ck_saved_buffer_capacity"),
        CheckConstraint("step_index >= 0", name="ck_saved_step_index"),
        Index("idx_saved_scenarios_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    preset_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("presets.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    file_name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    producer_count: Mapped[int] = mapped_column(Integer, nullable=False)
    consumer_count: Mapped[int] = mapped_column(Integer, nullable=False)
    buffer_capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class ChatHistory(Base):
    """Persistent conversation turns and executed tool-call records."""

    __tablename__ = "chat_history"
    __table_args__ = (
        CheckConstraint("role IN ('system', 'user', 'assistant', 'tool')", name="ck_chat_role"),
        Index("idx_chat_session_created", "session_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    scenario_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("saved_scenarios.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False, default="qwen2.5:3b-instruct")
    sim_step_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utc_now)
