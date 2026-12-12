# System Architecture & Implementation Guide

## 1. Three-Tier Local Architecture

The application is designed around a **100% local, single-process backend** (FastAPI + Uvicorn) coupled with a **local LLM inference server** (Ollama) and a **zero-build browser UI**:

| Layer | Component | Storage / Medium | Responsibility |
| :--- | :--- | :--- | :--- |
| **Hot Execution State** | `SimulationEngine` | **Python RAM** | Executes discrete-step semaphore state transitions, maintains ring buffer (`in_ptr`/`out_ptr`), FIFO wait queues, and actor speed accumulators. Never writes per-step frames to disk. |
| **Relational Metadata** | `SQLite` (`data/app.db`) | **Local Disk (SQLAlchemy)** | Stores seeded `presets`, exported snapshot metadata (`saved_scenarios`), and `chat_history`. |
| **Portable State Snapshots** | `.json` (`v1.0`) | **On-Demand Export/Import** | Serializes/re-hydrates the complete RAM state on explicit user action so cases can be paused, exported, shared, and resumed at the exact step. |
| **Real-Time Streaming** | `/ws/sim` | **WebSocket (`asyncio`)** | Pushes deterministic `state_frame` JSON updates to connected browser clients. |
| **Local AI Assistant** | `OllamaClient` | **HTTP (`localhost:11434`)** | Queries `qwen2.5:3b-instruct` (or `qwen2.5-coder:3b-instruct`) with live RAM state context and executes native tool calls under the engine's `asyncio.Lock`. |

---

## 2. `SimulationEngine` State Machine & Deadlock-Free Semaphore Logic

### Why Discrete-Step Simulation Instead of OS Threads?
Using raw Python OS threads (`threading.Semaphore`) makes deterministic **Step Forward**, exact **JSON snapshotting**, and **pause-in-place** debugging unreliable because OS scheduling is non-deterministic. Instead, `SimulationEngine` implements an **explicit discrete-step semaphore state machine** in RAM:

- **No OS thread deadlocks:** Blocked actors do not stall the FastAPI event loop; they remain in `blocked` state inside a semaphore's FIFO `wait_queue`.
- **Canonical Lock Ordering (Deadlock Prevention):**
  - **Producer cycle:** `WAIT_EMPTY` (`wait(empty)`) -> `WAIT_MUTEX` (`wait(mutex)`) -> `PRODUCE_CRITICAL` (write slot at `in_ptr`) -> `SIGNAL_MUTEX` (`signal(mutex)`) -> `SIGNAL_FULL` (`signal(full)`) -> `IDLE`.
  - **Consumer cycle:** `WAIT_FULL` (`wait(full)`) -> `WAIT_MUTEX` (`wait(mutex)`) -> `CONSUME_CRITICAL` (read slot at `out_ptr`) -> `SIGNAL_MUTEX` (`signal(mutex)`) -> `SIGNAL_EMPTY` (`signal(empty)`) -> `IDLE`.
  - Because `empty`/`full` are always acquired *before* `mutex` and never while holding `mutex`, circular wait is mathematically impossible—eliminating the classic Producer-Consumer deadlock.

### Process States & Visual Color Mapping

| Engine `state` | `ui_color` | Condition |
| :--- | :--- | :--- |
| `running` | **Green** | Actor is actively advancing its current instruction or executing inside the buffer critical section (`PRODUCE_CRITICAL` / `CONSUME_CRITICAL`). |
| `waiting` | **Yellow** | Actor is eligible to run (ready queue or woken from semaphore) and queued for its next tick or `mutex` turn. |
| `blocked` | **Yellow** | Actor executed `wait(S)` when `S.value == 0` and is suspended in `S.wait_queue` (`blocked_on` is `"empty"`, `"full"`, or `"mutex"`). |
| `idle` / `completed` | **Gray/Blue** | Actor has finished a cycle (`IDLE`) and is awaiting its next speed-accumulator trigger, or simulation is reset/completed. |

### `wait()` and `signal()` Transition Rules

```text
wait(sem, actor):
    if sem.value > 0:
        sem.value -= 1
        if sem is mutex:
            sem.holder = actor.id
        actor.blocked_on = None
        actor.advance_to_next_phase()
        actor.state = "running"   # Green
    else:
        sem.wait_queue.append(actor.id)  # FIFO queue
        actor.blocked_on = sem.name
        actor.state = "blocked"          # Yellow

signal(sem, actor):
    if sem is mutex:
        sem.holder = None
    if len(sem.wait_queue) > 0:
        next_actor_id = sem.wait_queue.pop(0)  # Deterministic FIFO wakeup
        next_actor = processes[next_actor_id]
        next_actor.blocked_on = None
        if sem is mutex:
            sem.holder = next_actor.id
        next_actor.advance_to_next_phase()
        next_actor.state = "waiting"           # Yellow -> turns Green on its execution tick
    else:
        sem.value += 1
    actor.advance_to_next_phase()
```

*Invariant check:* When `mutex.value == 1` (no actor inside critical section) and no `signal(full)`/`signal(empty)` is mid-handoff, `empty.value + full.value == buffer.capacity` always holds.

### Per-Actor Speed Scheduling
Each actor tracks `tick_accumulator += actor.speed * global_speed` per base tick (`250ms` default):
- When `tick_accumulator >= 1.0` and the actor is not `blocked`, it executes 1 state-machine phase and decrements `tick_accumulator -= 1.0`.
- Slowing producers to `0.5x` while speeding consumers to `2.0x` causes consumers to execute 4x as often as producers, visually draining the buffer without altering semaphore correctness.

### Safe Dynamic Mutation (Add/Remove Actors & Buffer Resize)
- **Adding actors:** New actors start in `idle` (`IDLE`, Gray/Blue) with default group speed.
- **Removing actors:** Prefer removing `idle` or `waiting` actors first. If an actor is in `wait_queue`, remove its ID from `sem.wait_queue`. **Guard:** Never immediately delete an actor currently holding `mutex` (`mutex.holder == actor.id`); instead mark it `retiring` or reject removal if it is the sole actor holding `mutex` until `SIGNAL_MUTEX` completes (or return `409 Conflict` if unsafe).
- **Resizing buffer (`new_cap`):** `delta = new_cap - old_cap`. If `new_cap < occupancy`, return `409 Conflict`. Otherwise update `empty.value += delta` and resize `buffer.slots` (normalizing `in_ptr`/`out_ptr`).

---

## 3. `asyncio` Broadcast Loop & Concurrency Safety

All access to `SimulationEngine` (the background ticker, REST endpoints, and Chatbot tool calls) is synchronized through a single `asyncio.Lock` (`engine_lock`):

```python
async def simulation_ticker_loop(app_state):
    BASE_TICK_SECONDS = 0.25
    while app_state.running_flag:
        await asyncio.sleep(BASE_TICK_SECONDS)
        frame_to_send = None
        async with app_state.engine_lock:
            if app_state.engine.status == "running":
                app_state.engine.step_tick()
                frame_to_send = app_state.engine.to_ws_frame()
        if frame_to_send is not None:
            await app_state.ws_manager.broadcast(frame_to_send)
```

- **Why broadcast outside `engine_lock`?** Network I/O (`websocket.send_json`) is performed *after* releasing `engine_lock` so a slow browser tab never blocks REST mutations or step progression.
- **Immediate mutation feedback:** `POST /api/sim/control`, `PATCH /api/sim/config`, `POST /api/sim/import`, and tool-calling actions in `POST /api/chat` also call `await ws_manager.broadcast(frame)` right after mutating RAM so the UI updates instantaneously even while `paused`.

---

## 4. Local Ollama Qwen 2.5 Function-Calling Pipeline

### Model & Endpoint
- **Runtime:** Ollama local daemon at `http://127.0.0.1:11434/api/chat`
- **Model:** `qwen2.5:3b-instruct` (primary) or `qwen2.5-coder:3b-instruct`
- **Streaming:** `stream: false` (simplifies deterministic multi-step tool dispatch before returning the HTTP response).

### Tool Definitions Provided to Qwen 2.5

| Tool Name | Parameters | Backend Effect |
| :--- | :--- | :--- |
| `get_simulation_state` | `{}` | Returns exact RAM summary (`status`, `step_index`, `buffer`, `semaphores`, `processes`). |
| `control_simulation` | `{"action": "play" \| "pause" \| "step" \| "reset"}` | Calls `engine.control(action)` under `engine_lock` and broadcasts WebSocket frame. |
| `update_actors` | `{"producers_delta": int, "consumers_delta": int, "producer_count": int, "consumer_count": int}` | Adds/removes producers or consumers safely within bounds (`1..12`). |
| `set_speeds` | `{"global_speed": float, "producer_speed": float, "consumer_speed": float, "actor_id": str, "actor_speed": float}` | Updates speed multipliers (`0.25..4.0`) for groups or individual actors. |
| `update_buffer_capacity` | `{"capacity": int}` | Resizes bounded buffer (`1..20`) and updates `empty` semaphore value. |

### Execution Flow
1. **Context Snapshot:** Read a lightweight summary of `SimulationEngine` under `engine_lock` (step, buffer `occupancy/capacity`, `mutex`/`empty`/`full` values + wait queues, actor states and speeds).
2. **Prompt Assembly:** Construct messages:
   - `system`: OS II expert persona + strict rule to use tools for state mutations + concise **live RAM context block**.
   - Recent turns from SQLite `chat_history` (last 6 messages for low latency on 3B model).
   - `user`: Current prompt.
3. **Ollama Call #1:** `POST http://localhost:11434/api/chat` with `tools=[...]`, `temperature: 0.2`.
4. **Tool Dispatch (if `message.tool_calls` is non-empty):**
   - Validate each tool call with Pydantic schemas.
   - Acquire `engine_lock`, execute mutations, release `engine_lock`, and trigger `ws_manager.broadcast(...)`.
   - Append `role: "tool"` result messages containing updated state confirmation.
5. **Ollama Call #2 (Final Synthesis):** Send tool results back to Ollama so Qwen produces a grounded explanation referencing the exact new state (e.g., *"Paused at step 42 and added 2 consumers..."*).
6. **Persist & Respond:** Save user/assistant turns and `tool_calls_json` to SQLite `chat_history` and return HTTP `200 OK`.

---

## 5. Repository Directory Tree

```text
CPP_SIM/
├── DOCS/
│   ├── project_overiew.md        # Problem overview, user stories, features & engineering tasks
│   ├── api.md                    # REST & WebSocket (/ws/sim) contracts
│   ├── db_schema.md              # SQLite DDL, Mermaid ER diagram & JSON Snapshot v1.0 schema
│   ├── Implementation.md         # Architecture, state machine, asyncio loop & Qwen tool pipeline
│   ├── tools_used.md             # Tech stack versions & architectural justifications
│   └── user_UI_flow.md           # Wireframes & Mermaid UI interaction flowchart
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py               # FastAPI app, lifespan, static mount & router registration
│   │   ├── config.py             # Local settings (DB path, Ollama URL, Qwen model tag)
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── domain.py         # Pydantic models for Engine, Snapshot v1.0 & WS frames
│   │   │   └── db.py             # SQLAlchemy ORM models (Preset, SavedScenario, ChatHistory)
│   │   ├── engine/
│   │   │   ├── __init__.py
│   │   │   ├── semaphores.py     # Discrete CountingSemaphore & Mutex with FIFO queues
│   │   │   └── simulator.py      # SimulationEngine state machine & snapshot hydration
│   │   ├── services/
│   │   │   ├── __init__.py
│   │   │   ├── ws_manager.py     # WebSocket ConnectionManager & broadcast loop
│   │   │   ├── persistence.py    # SQLite session, preset seeding & snapshot metadata sync
│   │   │   └── ollama_agent.py   # Ollama HTTPX client, RAM prompt builder & tool dispatcher
│   │   └── routers/
│   │       ├── __init__.py
│   │       ├── presets.py        # GET /api/presets
│   │       ├── simulation.py     # /api/sim/control, /config, /export, /import & /ws/sim
│   │       └── chat.py           # POST /api/chat
│   └── tests/
│       ├── test_semaphores.py    # Invariant & deadlock-freedom unit tests
│       ├── test_api.py           # REST, WebSocket & JSON round-trip integration tests
│       └── test_ollama_tools.py  # Mocked & local Qwen tool-calling tests
├── frontend/
│   ├── index.html                # Single-page UI layout (Control bar, Stage, Swimlanes, Chat)
│   ├── css/
│   │   └── styles.css            # Color-coded states (Green/Yellow/Gray) & CSS transitions
│   └── js/
│       ├── app.js                # App initialization & UI state synchronization
│       ├── ws_client.js          # WebSocket client with exponential backoff reconnect
│       ├── controls.js           # Playback, speed sliders, actor/buffer & JSON import/export
│       └── chatbot.js            # Local AI drawer, quick prompts & tool-badge rendering
├── data/
│   └── app.db                    # Auto-generated SQLite database (gitignored)
├── requirements.txt              # Pinned Python dependencies
└── README.md                     # Local setup instructions (venv, Ollama pull, Uvicorn run)
```
