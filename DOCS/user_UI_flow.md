# User Journey & UI Layout Flow

## 1. UI Layout Wireframe

The single-page web interface divides the viewport into four synchronized regions so students can simultaneously observe **Buffer Occupancy**, **Semaphore Queues**, **Process States**, and **AI Explanations**:

```text
+---------------------------------------------------------------------------------------------------+
| TOP CONTROL BAR                                                                                   |
| [▶ Play] [⏸ Pause] [⏭ Step] [↺ Reset]  Step: 42   Preset: [Balanced (Default) v]                 |
| Global Speed: [1.0x ----o----]   [💾 Save Case (.json)]  [📂 Resume Case (.json)]   [💬 AI Chat]  |
+---------------------------------------------------------------------------------------------------+
|                                                                             |                     |
|  BUFFER & SEMAPHORE STAGE                                                   |  AI CHATBOT DRAWER  |
|  +-----------------------------------------------------------------------+  |  (Collapsible)      |
|  | Semaphores:                                                           |  |  Model:             |
|  |   mutex = 1   Holder: None    Wait Queue: [ ]                         |  |  qwen2.5:3b-instruct|
|  |   empty = 0   Wait Queue: [ P1, P2 ]  <-- Blocked producers (Yellow)  |  |  -----------------  |
|  |   full  = 4   Wait Queue: [ ]                                         |  |  [Explain State]    |
|  +-----------------------------------------------------------------------+  |  [Pause Sim]        |
|  | Shared Bounded Buffer (Capacity: 4 | Occupancy: 4/4 | in:0 | out:0)   |  |  -----------------  |
|  |  [ Slot 0: ITEM-15 ] [ Slot 1: ITEM-16 ] [ Slot 2: ITEM-17 ] [ 3: 18 ]|  |  User: Slow down    |
|  +-----------------------------------------------------------------------+  |  producers & add 1  |
|                                                                             |  consumer.          |
|  PROCESS SWIMLANES                                                          |                     |
|  +-----------------------------------+ +---------------------------------+  |  AI: [Tool:         |
|  | PRODUCERS  [ + Add ] [ - Remove ] | | CONSUMERS [ + Add ] [ - Remove ]|  |  set_speeds,        |
|  | Buffer Slots: [ + ] [ - ]         | |                                 |  |  update_actors]     |
|  |                                   | |                                 |  |  Done! Producers at |
|  | [YELLOW] P1 | BLOCKED (empty)     | | [GREEN]  C1 | RUNNING           |  |  0.5x, added C3.    |
|  |   Phase: WAIT_EMPTY | Spd: [1.5x] | |   Phase: CONSUME | Spd: [0.75x] |  |                     |
|  |                                   | |                                 |  |  +---------------+  |
|  | [YELLOW] P2 | BLOCKED (empty)     | | [GRAY]   C2 | IDLE              |  |  | Ask OS / cmd..|  |
|  |   Phase: WAIT_EMPTY | Spd: [1.0x] | |   Phase: IDLE    | Spd: [1.0x]  |  |  +---------------+  |
|  +-----------------------------------+ +---------------------------------+  |  [ Send ]           |
|                                                                             |                     |
|  LIVE EVENT TICKER: [Step 42] P2 called wait(empty) -> blocked (empty == 0) |                     |
+---------------------------------------------------------------------------------------------------+
```

### Visual Color Legend

| UI Color | Process State(s) | Meaning to Student |
| :--- | :--- | :--- |
| **Green** (`#22c55e`) | `running` | Actor acquired required semaphore(s) or is executing inside the critical section. |
| **Yellow** (`#eab308`) | `waiting`, `blocked` | Actor is blocked in a semaphore FIFO `wait_queue` (`empty`, `full`, or `mutex`) or queued for its next tick. |
| **Gray / Blue** (`#64748b` / `#3b82f6`) | `idle`, `completed` | Actor is resting between cycles or simulation is reset/completed. |

---

## 2. End-to-End User Interaction Flowchart

```mermaid
flowchart TD
    Start(["User Opens Local App URL"]) --> InitLoad["GET /api/presets & Connect WS /ws/sim"]
    InitLoad --> DefaultState["Render Balanced Default Preset in RAM (P1, P2, C1, C2, Cap=5)"]

    DefaultState --> ActionChoice{"User Chooses Action"}

    %% Branch 1: Live Playback Controls
    ActionChoice -->|"Play / Pause / Step / Reset"| ControlReq["POST /api/sim/control"]
    ControlReq --> EngineLock1["Acquire engine_lock & Update RAM Engine"]
    EngineLock1 --> WSBroadcast1["Broadcast state_frame via /ws/sim"]
    WSBroadcast1 --> UpdateUI["Update Buffer Slots, Semaphore Queues & Green/Yellow/Gray Cards"]

    %% Branch 2: Speed & Actor/Buffer Mutation
    ActionChoice -->|"Adjust Speeds or +/- Actors / Slots"| ConfigReq["PATCH /api/sim/config"]
    ConfigReq --> ValidateInvariant{"Capacity >= Occupancy & Safe Removal?"}
    ValidateInvariant -->|"Yes"| MutateRAM["Update Speeds / Actors / Empty Semaphore"]
    ValidateInvariant -->|"No (409 Conflict)"| ShowWarning["Show Non-Destructive Warning Toast"]
    MutateRAM --> WSBroadcast1

    %% Branch 3: JSON Save & Resume
    ActionChoice -->|"Save Case (.json)"| NamePrompt["User Enters Scenario Name"]
    NamePrompt --> ExportReq["POST /api/sim/export"]
    ExportReq --> SaveMeta["Record Metadata in SQLite saved_scenarios & Download .json"]

    ActionChoice -->|"Resume Case (.json)"| FileSelect["User Selects Local .json Snapshot"]
    FileSelect --> ImportReq["POST /api/sim/import"]
    ImportReq --> ValidateSnap{"Valid Schema v1.0 & Invariants?"}
    ValidateSnap -->|"Yes"| HydrateRAM["Restore Exact step_index, Buffer, Queues & Speeds (Paused)"]
    ValidateSnap -->|"No (400 / 422)"| ShowWarning
    HydrateRAM --> WSBroadcast1

    %% Branch 4: Local Qwen Chatbot & Tool Execution
    ActionChoice -->|"Send Prompt to AI Drawer"| ChatReq["POST /api/chat (with Live RAM Context)"]
    ChatReq --> CallOllama["Call Local Ollama qwen2.5:3b-instruct"]
    CallOllama --> OllamaStatus{"Ollama Reachable?"}
    OllamaStatus -->|"No (503)"| OfflineMsg["Show Local Ollama Offline Notice (Sim Continues Normally)"]
    OllamaStatus -->|"Yes"| HasTools{"Qwen Emits Tool Calls?"}
    HasTools -->|"No (OS Q&A / Explain)"| RenderReply["Display Grounded Explanation in Chat Drawer"]
    HasTools -->|"Yes (e.g. Slow Producers, Add 2 Consumers, Pause)"| ExecTools["Validate & Execute Tools under engine_lock"]
    ExecTools --> WSBroadcast2["Broadcast Mutated state_frame via /ws/sim"]
    WSBroadcast2 --> SynthReply["Qwen Synthesizes Confirmation + Tool Badges"]
    SynthReply --> RenderReply
```

---

## 3. Core User Journeys (Step-by-Step)

### Journey A: Default Launch & Observation
1. User opens `http://127.0.0.1:8000`.
2. Frontend fetches `GET /api/presets` and opens `ws://127.0.0.1:8000/ws/sim`.
3. Server immediately streams the default **Balanced** configuration (`2` producers, `2` consumers, `5`-slot buffer).
4. User clicks **Play** (`POST /api/sim/control` with `action: "play"`) and observes Green (`running`) cards acquiring `empty`/`full` and `mutex`, Yellow (`blocked`) cards entering FIFO wait queues when contention occurs, and Gray/Blue (`idle`) cards between cycles.

### Journey B: Speed & Actor Experimentation
1. User drags Producer `P1` speed slider to `2.0x` and Consumer `C1` to `0.5x`, or clicks **+ Add Producer** / **- Remove Slot**.
2. Frontend dispatches `PATCH /api/sim/config`.
3. Backend updates RAM state and broadcasts a new `state_frame`; the buffer fills rapidly and producers turn **Yellow** in `empty.wait_queue`.

### Journey C: Save & Exact Resume via `.json`
1. User clicks **Pause** at `step_index = 42`, then clicks **Save Case** and enters `"overflow_test"`.
2. `POST /api/sim/export` returns `overflow_test.json` (Snapshot `v1.0`) and inserts a summary row into SQLite `saved_scenarios`.
3. Later (even after restarting the server), user clicks **Resume Case**, picks `overflow_test.json`, and `POST /api/sim/import` restores the exact buffer items, semaphore counts, wait queues, speeds, and `step_index = 42` in RAM. Clicking **Play** or **Step** continues seamlessly from step 42.

### Journey D: Integrated Local AI Assistant
1. User types *"Explain why P1 is yellow right now"* -> Backend injects live RAM state (`empty=0`, `P1 blocked_on="empty"`) into Qwen 2.5 (`3B`), which explains the full-buffer blocking condition offline.
2. User types *"Slow down producers to 0.5x, add 2 consumers, and play"* -> Qwen emits `set_speeds`, `update_actors`, and `control_simulation` tool calls; backend executes them atomically, updates the UI over `/ws/sim`, and displays tool execution badges in the chat drawer.
