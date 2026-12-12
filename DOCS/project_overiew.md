# MVP tasks and features and user stories

## Consumer-Producer Problem

A classic **synchronization** challenge where a producer thread generates data into a _shared, fixed-size buffer_ while a consumer thread removes it. The core problem is coordinating them so the producer **does not add to a full buffer**, the consumer **does not read from an empty one**, and both **do not corrupt shared data by accessing it simultaneously**.

## Semaphore

A **signaling variable** used to **_control access_** to shared resources across multiple concurrent threads. It uses an _integer counter_ with two _atomic operations_ (wait to decrement and block if zero, signal to increment and wake waiting threads) to enforce mutual exclusion and coordinate execution order.

### user stories

- The user entered the website and tried the default **cosnumer-producer problem** animation & visuals.
- The user watched each process **status** (running, waiting, blocked).
- The user tried to simulate **different cases** with different number of consumers or producers or different buffer size.
- The user saved the case he created as a **file** and gave it a name.
- The user **_resumed_** the case he created and the status that he stopped at.
- The user **slowed down** the animations & visuals.
- The user **sped up** the animations & visuals
- the user sent a message to the **_chatbot_** to ask a question about OS-related topics.
- the user asked the chatbot to **explain** the current consumer-producer case cenario
- the user asked the chatbot to **add/delete/edit** the cenario
- the user asked the chatbot to **slow-down/speed-up/pause/resume** the case

### features

- **Default Simulation & Visualization**: Launch immediately into a pre-configured, interactive **Consumer-Producer** simulation with animations illustrating producers, consumers, the shared fixed-size buffer, and semaphore signaling.
- **Live Process Status Tracking**: Real-time visual status indicators for every producer and consumer process (`running`, `waiting`, `blocked`), alongside current buffer occupancy and semaphore counter states.
- **Customizable Scenario Configuration**: Interactive controls to add, remove, or adjust the number of producers, number of consumers, and shared buffer size to simulate different synchronization scenarios.
- **Save Case as Named File**: Export the current scenario configuration and simulation state to a user-named file for later reuse.
- **Load & Resume Saved Cases**: Import a previously saved case file and resume the simulation from the exact state and process statuses where it was stopped.
- **Animation & Playback Speed Controls**: Controls to pause, resume, **slow down**, and **speed up** the simulation animations and execution rate.
- **OS-Topics AI Chatbot**: Built-in conversational assistant where users can ask questions about Operating Systems, concurrency, synchronization, and semaphores.
- **Context-Aware Scenario Explanation**: Chatbot ability to read the active simulation state and explain the current consumer-producer behavior, thread states, and semaphore interactions.
- **Chatbot-Driven Scenario Editing**: Control the simulation setup via natural language by asking the chatbot to **add**, **delete**, or **edit** producers, consumers, and buffer parameters.
- **Chatbot-Driven Playback Control**: Control simulation execution via chat by asking the chatbot to **slow down**, **speed up**, **pause**, or **resume** the active case.

---

## Engineering Tasks Breakdown

Tasks are organized into 5 sequential delivery phases and prioritized as **P0 (Critical Path)**, **P1 (Core Feature)**, or **P2 (Polish & Academic Delivery)**.

### Phase 1: Simulation Engine & Semaphores

| ID | Priority | Task | Details & Acceptance Criteria | Dependencies |
| :--- | :---: | :--- | :--- | :--- |
| **T1.1** | P0 | Define Core Domain Models (`Pydantic` / Dataclasses) | Model `ProcessState` (`running`, `waiting`, `blocked`, `idle`, `completed`), `SemaphoreState` (`mutex`, `empty`, `full` with FIFO wait queues), `BufferSlot`, and `SimulationSnapshot` (`v1.0`). | — |
| **T1.2** | P0 | Implement `CountingSemaphore` & `Mutex` Primitives | Non-blocking discrete-step `wait()` and `signal()` operations with deterministic FIFO wakeup queues so a blocked actor transitions cleanly from `blocked` -> `waiting` -> `running` without OS thread deadlocks. | T1.1 |
| **T1.3** | P0 | Build `SimulationEngine` State Machine | Implement discrete-tick step advancement: Producers execute `wait(empty) -> wait(mutex) -> produce() -> signal(mutex) -> signal(full)`; Consumers execute `wait(full) -> wait(mutex) -> consume() -> signal(mutex) -> signal(empty)`. | T1.2 |
| **T1.4** | P1 | Per-Actor Speed & Dynamic Mutation Support | Support independent speed multipliers (`0.25x`–`4.0x`) per producer/consumer using tick accumulators, plus runtime add/remove of producers, consumers, and buffer capacity without corrupting active semaphore counts. | T1.3 |
| **T1.5** | P1 | Snapshot Serialization & Hydration | Implement `to_snapshot()` and `from_snapshot()` to capture/restore exact `step_index`, buffer slots, semaphore counters/wait queues, actor states, and speeds in RAM. | T1.1, T1.3 |

### Phase 2: FastAPI + WebSockets + SQLite + JSON Snapshots

| ID | Priority | Task | Details & Acceptance Criteria | Dependencies |
| :--- | :---: | :--- | :--- | :--- |
| **T2.1** | P0 | FastAPI App Skeleton & Lifespan Management | Initialize FastAPI app, `asyncio.Lock` around `SimulationEngine`, CORS/static serving, and graceful startup/shutdown of background ticker task. | T1.3 |
| **T2.2** | P0 | WebSocket Stream (`/ws/sim`) & Broadcast Loop | Implement `ConnectionManager` and an `asyncio` tick loop that advances the engine when status is `running` and broadcasts JSON state frames to all connected UI clients. | T2.1 |
| **T2.3** | P0 | Playback & Config REST Endpoints | Implement `POST /api/sim/control` (`play`, `pause`, `step`, `reset`) and `PATCH /api/sim/config` (actor counts, buffer capacity, per-actor/group speeds), triggering immediate WebSocket broadcasts on mutation. | T2.1, T2.2 |
| **T2.4** | P1 | SQLite Schema & Seed Presets (`SQLAlchemy`) | Create SQLite tables (`presets`, `saved_scenarios`, `chat_history`), run auto-migration on startup, seed 4+ default presets (Balanced, Fast Producer/Slow Consumer, Contention Stress, Single Buffer), and expose `GET /api/presets`. | T2.1 |
| **T2.5** | P1 | On-Demand `.json` Export & Import Endpoints | Implement `POST /api/sim/export` (downloads named `.json` snapshot + logs metadata to `saved_scenarios`) and `POST /api/sim/import` (validates schema `v1.0`, restores RAM engine state, and broadcasts restored frame). | T1.5, T2.4 |

### Phase 3: Frontend Visualizer & Controls

| ID | Priority | Task | Details & Acceptance Criteria | Dependencies |
| :--- | :---: | :--- | :--- | :--- |
| **T3.1** | P0 | Base Layout & Responsive Grid (`HTML5` / `CSS3`) | Build 4-region layout: Top Control Bar, Buffer & Semaphore Stage, Producer/Consumer Swimlanes, and collapsible AI Chatbot Drawer. | — |
| **T3.2** | P0 | WebSocket Client & State Renderer (`app.js`) | Connect to `/ws/sim` with auto-reconnect; render buffer slots, item tokens, semaphore counters, FIFO wait queues, and live event ticker. | T2.2, T3.1 |
| **T3.3** | P0 | Color-Coded Process Cards & CSS Transitions | Visualize process states consistently (**Green** = Running, **Yellow** = Waiting/Blocked on semaphore, **Gray/Blue** = Idle/Completed) with smooth CSS transitions showing active semaphore acquisition. | T3.2 |
| **T3.4** | P1 | Interactive Controls & Speed Sliders | Wire Play, Pause, Step Forward, Reset, Preset selector, `+`/`-` Producer/Consumer/Buffer buttons, and individual/group speed sliders to REST endpoints. | T2.3, T3.2 |
| **T3.5** | P1 | Save/Resume File Modal & Uploader | Add "Save Case" dialog (prompts for filename, triggers `.json` download) and "Resume Case" file picker (uploads `.json` to `/api/sim/import` and resumes paused at saved step). | T2.5, T3.4 |

### Phase 4: Local Qwen Ollama Integration & Tool Calling

| ID | Priority | Task | Details & Acceptance Criteria | Dependencies |
| :--- | :---: | :--- | :--- | :--- |
| **T4.1** | P0 | Ollama Async Client (`httpx`) | Implement local client targeting `http://localhost:11434/api/chat` with `qwen2.5:3b-instruct` (or `qwen2.5-coder:3b-instruct`), configurable timeout, and offline health check fallback. | T2.1 |
| **T4.2** | P0 | Live RAM Context Injection & System Prompt | Format live `SimulationEngine` state (step, semaphore values, blocked queues, buffer occupancy, speeds) into a concise system context block for every `/api/chat` request so explanations reflect real-time execution. | T1.3, T4.1 |
| **T4.3** | P0 | Define & Bind Native Tool Schemas | Expose JSON tool definitions to Qwen: `control_simulation`, `update_actors`, `set_speeds`, `update_buffer_capacity`, and `get_simulation_state`. | T2.3, T4.1 |
| **T4.4** | P1 | Tool-Call Execution Loop & `/api/chat` Endpoint | Parse `tool_calls` from Ollama response, validate arguments with Pydantic, mutate `SimulationEngine` under `asyncio.Lock`, broadcast updated UI frame via WebSocket, and return final assistant explanation. | T4.2, T4.3 |
| **T4.5** | P1 | Frontend AI Chatbot Drawer | Build chat panel with message history, "Explain Current State" quick button, tool-execution status badges (e.g., *"Paused simulation"*), and clear error toast if Ollama daemon is not running. | T3.1, T4.4 |

### Phase 5: Testing & Final Report

| ID | Priority | Task | Details & Acceptance Criteria | Dependencies |
| :--- | :---: | :--- | :--- | :--- |
| **T5.1** | P0 | Unit Tests for Semaphore Invariants | Verify with `pytest` that buffer count never falls below `0` or exceeds `capacity`, `empty + full == capacity` outside critical sections, and `mutex` never permits >1 actor in critical section simultaneously. | T1.3 |
| **T5.2** | P1 | API, Snapshot & WebSocket Integration Tests | Test all REST endpoints, WebSocket state streaming, `.json` export/import round-trip fidelity (exact step, queues, and buffer items restored), and SQLite preset seeding. | T2.5 |
| **T5.3** | P1 | Mocked & Live Ollama Tool-Calling Tests | Validate tool-call dispatch for commands (*"Slow down producers and speed up consumers"*, *"Add 2 consumers"*, *"Pause"*) with both mocked Ollama responses and live local `qwen2.5:3b-instruct` verification. | T4.4 |
| **T5.4** | P2 | End-to-End Demo Verification & OS II Report | Record demo scenarios (deadlock-free contention, full/empty blocking, JSON resume, AI control) and finalize project report + `DOCS/` architecture diagrams. | T3.5, T4.5, T5.1–T5.3 |


