"""Non-blocking discrete-step CountingSemaphore and Mutex with FIFO queues."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.models.domain import SemaphoreName, SemaphoreSnapshot


@dataclass
class CountingSemaphore:
    """Discrete-step counting semaphore with deterministic FIFO wakeup queue."""

    name: SemaphoreName
    value: int
    holder: str | None = None
    wait_queue: list[str] = field(default_factory=list)
    is_mutex: bool = False

    def wait(self, actor_id: str) -> bool:
        """Attempt to acquire semaphore; return True if acquired, False if blocked."""
        if self.value > 0:
            self.value -= 1
            if self.is_mutex:
                self.holder = actor_id
            return True

        if actor_id not in self.wait_queue:
            self.wait_queue.append(actor_id)
        return False

    def signal(self) -> str | None:
        """Release semaphore; wake and return the oldest waiting actor ID if queued."""
        if self.is_mutex:
            self.holder = None

        if self.wait_queue:
            next_actor_id = self.wait_queue.pop(0)
            if self.is_mutex:
                self.holder = next_actor_id
            return next_actor_id

        self.value += 1
        return None

    def remove_waiter(self, actor_id: str) -> None:
        """Remove an actor ID from the FIFO wait queue if present."""
        if actor_id in self.wait_queue:
            self.wait_queue = [uid for uid in self.wait_queue if uid != actor_id]

    def to_snapshot(self) -> SemaphoreSnapshot:
        """Serialize current semaphore state."""
        return SemaphoreSnapshot(
            value=self.value,
            holder=self.holder,
            wait_queue=list(self.wait_queue),
        )


class Mutex(CountingSemaphore):
    """Binary mutex semaphore initialized to 1 with holder tracking."""

    def __init__(
        self,
        value: int = 1,
        holder: str | None = None,
        wait_queue: list[str] | None = None,
    ) -> None:
        super().__init__(
            name=SemaphoreName.MUTEX,
            value=value,
            holder=holder,
            wait_queue=list(wait_queue or []),
            is_mutex=True,
        )
