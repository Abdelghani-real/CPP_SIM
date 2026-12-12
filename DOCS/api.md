# API & WebSocket Specification

**Base URL (Local):** `http://127.0.0.1:8000`  
**WebSocket URL (Local):** `ws://127.0.0.1:8000/ws/sim`  
**Content-Type:** `application/json` (except multipart `.json` upload where noted)

All simulation mutations execute atomically in RAM under an `asyncio.Lock` and immediately trigger a WebSocket state frame broadcast to connected clients.

---

## Common Error Response Schema

All `4xx` and `5xx` responses return a consistent JSON error payload:

```json
{
  "error": {
    "code": "INVALID_CONFIGURATION",
    "message": "Buffer capacity cannot be reduced below current occupancy (4 items).",
    "details": {
      "requested_capacity": 2,
      "current_occupancy": 4
    }
  }
}
```

| HTTP Status | Meaning |
| :--- | :--- |
| `200 OK` | Request succeeded; response contains requested data or updated simulation summary. |
| `400 Bad Request` | Malformed JSON, unsupported action, or invalid snapshot file format. |
| `404 Not Found` | Referenced preset ID, scenario, or actor ID does not exist. |
| `409 Conflict` | Requested mutation conflicts with current simulation invariants (e.g., shrinking buffer below active items without reset). |
| `422 Unprocessable Entity` | Pydantic schema validation failure (out-of-range speed, negative actor count, etc.). |
| `503 Service Unavailable` | Local Ollama daemon (`http://localhost:11434`) is unreachable during `/api/chat`. |

---

## 1. Presets Endpoint

### `GET /api/presets`
Retrieves all seeded default Producer-Consumer scenarios stored in SQLite (`presets` table).

- **Request Body:** None
- **Query Parameters:** None

#### Response `200 OK`
```json
{
  "presets": [
    {
      "id": 1,
      "slug": "balanced-default",
      "name": "Balanced (Default)",
      "description": "2 producers and 2 consumers sharing a 5-slot buffer at 1.0x speed.",
      "producer_count": 2,
      "consumer_count": 2,
      "buffer_capacity": 5,
      "default_producer_speed": 1.0,
      "default_consumer_speed": 1.0,
      "is_default": true
    },
    {
      "id": 2,
      "slug": "fast-producer-overflow",
      "name": "Fast Producers / Slow Consumers",
      "description": "Demonstrates producers blocking on the 'empty' semaphore when the buffer fills.",
      "producer_count": 3,
      "consumer_count": 1,
      "buffer_capacity": 4,
      "default_producer_speed": 2.0,
      "default_consumer_speed": 0.5,
      "is_default": false
    }
  ]
}
```

---

## 2. Simulation Playback Control Endpoint

### `POST /api/sim/control`
Controls execution state (`play`, `pause`, `step`, `reset`, or `load_preset`) of the active in-memory `SimulationEngine`.

#### Request Body
```json
{
  "action": "play",
  "preset_id": null
}
```

| Field | Type | Required | Allowed Values / Constraints |
| :--- | :--- | :---: | :--- |
| `action` | `string` | Yes | `"play"`, `"pause"`, `"step"`, `"reset"`, `"load_preset"` |
| `preset_id` | `integer \| null` | Conditional | Required when `action == "load_preset"` |

- `play`: Sets simulation status to `"running"`; the background `asyncio` loop emits frames according to actor speeds.
- `pause`: Halts automatic tick progression while preserving exact RAM state (`step_index`, semaphores, buffer, queues).
- `step`: Advances the engine by **exactly 1 discrete step** (only valid when paused or auto-pauses if currently running).
- `reset`: Clears buffer, resets `step_index` to `0`, resets semaphores (`mutex=1`, `empty=capacity`, `full=0`), and puts all actors in `idle` (or `paused` ready state).
- `load_preset`: Loads configuration from SQLite `presets` row `preset_id` and resets the simulation to `step_index = 0`.

#### Response `200 OK`
```json
{
  "ok": true,
  "status": "running",
  "step_index": 42,
  "message": "Simulation resumed."
}
```

#### Error Responses
- `404 Not Found`: `preset_id` not found when `action == "load_preset"`.
- `422 Unprocessable Entity`: Invalid `action` enum.

---

## 3. Dynamic Simulation Configuration Endpoint

### `PATCH /api/sim/config`
Dynamically mutates simulation parameters (producers, consumers, buffer capacity, or playback/actor speeds) in RAM without resetting active progress unless invariants require it.

#### Request Body (all fields optional; send only fields to change)
```json
{
  "producer_count": 3,
  "consumer_count": 2,
  "buffer_capacity": 8,
  "global_speed": 1.0,
  "producer_speed": 0.5,
  "consumer_speed": 2.0,
  "actor_speeds": {
    "P1": 0.5,
    "C2": 2.5
  }
}
```

| Field | Type | Constraints | Behavior |
| :--- | :--- | :--- | :--- |
| `producer_count` | `integer` | `1 <= n <= 12` | Spawns new idle producers or safely removes non-critical-section producers. |
| `consumer_count` | `integer` | `1 <= n <= 12` | Spawns new idle consumers or safely removes non-critical-section consumers. |
| `buffer_capacity` | `integer` | `1 <= c <= 20` | Adjusts `empty` semaphore (`empty += delta_capacity`); fails with `409` if `c < current_occupancy`. |
| `global_speed` | `float` | `0.25 <= s <= 4.0` | Sets base simulation tick multiplier. |
| `producer_speed` | `float` | `0.25 <= s <= 4.0` | Updates speed multiplier for all active producers. |
| `consumer_speed` | `float` | `0.25 <= s <= 4.0` | Updates speed multiplier for all active consumers. |
| `actor_speeds` | `object` | `{ "<actor_id>": 0.25..4.0 }` | Overrides speed for specific actor IDs (e.g., `"P1"`, `"C2"`). |

#### Response `200 OK`
```json
{
  "ok": true,
  "config": {
    "producer_count": 3,
    "consumer_count": 2,
    "buffer_capacity": 8,
    "global_speed": 1.0
  },
  "semaphores": {
    "mutex": { "value": 1, "wait_queue": [] },
    "empty": { "value": 6, "wait_queue": [] },
    "full": { "value": 2, "wait_queue": [] }
  }
}
```

#### Error Responses
- `404 Not Found`: Actor ID in `actor_speeds` does not exist.
- `409 Conflict`: `buffer_capacity` is smaller than current buffer item count, or removing an actor currently holding `mutex` cannot complete safely.
- `422 Unprocessable Entity`: Out-of-bounds count or speed value.

---

## 4. Simulation Snapshot Export Endpoint

### `POST /api/sim/export`
Serializes the exact current in-memory simulation state into a `v1.0` `.json` snapshot file, records metadata in SQLite (`saved_scenarios`), and returns the downloadable JSON payload.

#### Request Body
```json
{
  "scenario_name": "Deadlock-Free Contention Test",
  "file_name": "contention_step_42.json",
  "description": "Paused right as P2 blocked on empty semaphore."
}
```

| Field | Type | Required | Notes |
| :--- | :--- | :---: | :--- |
| `scenario_name` | `string` | Yes | Human-readable label stored in SQLite `saved_scenarios`. |
| `file_name` | `string` | No | Defaults to sanitized `<scenario_name>.json`. |
| `description` | `string` | No | Optional user note stored in SQLite and snapshot metadata. |

#### Response `200 OK`
- **Headers:**
  - `Content-Type: application/json`
  - `Content-Disposition: attachment; filename="contention_step_42.json"`
- **Body:** Formal `v1.0` JSON Snapshot (see [db_schema.md](./db_schema.md) for full specification):

```json
{
  "schema_version": "1.0",
  "metadata": {
    "scenario_id": "scn_8f31c2a0",
    "scenario_name": "Deadlock-Free Contention Test",
    "file_name": "contention_step_42.json",
    "description": "Paused right as P2 blocked on empty semaphore.",
    "saved_at": "2026-12-11T12:15:00Z"
  },
  "simulation": {
    "status": "paused",
    "step_index": 42,
    "global_speed": 1.0,
    "next_item_seq": 19,
    "buffer": {
      "capacity": 4,
      "in_ptr": 2,
      "out_ptr": 2,
      "slots": [
        { "index": 0, "item": { "id": "ITEM-15", "produced_by": "P1", "created_step": 33 } },
        { "index": 1, "item": { "id": "ITEM-16", "produced_by": "P2", "created_step": 36 } },
        { "index": 2, "item": { "id": "ITEM-17", "produced_by": "P1", "created_step": 39 } },
        { "index": 3, "item": { "id": "ITEM-18", "produced_by": "P2", "created_step": 41 } }
      ]
    },
    "semaphores": {
      "mutex": { "value": 1, "holder": null, "wait_queue": [] },
      "empty": { "value": 0, "holder": null, "wait_queue": ["P1", "P2"] },
      "full": { "value": 4, "holder": null, "wait_queue": [] }
    },
    "processes": [
      {
        "id": "P1",
        "role": "producer",
        "state": "blocked",
        "ui_color": "yellow",
        "phase": "WAIT_EMPTY",
        "blocked_on": "empty",
        "speed": 1.5,
        "tick_accumulator": 0.5,
        "items_processed": 10
      },
      {
        "id": "C1",
        "role": "consumer",
        "state": "running",
        "ui_color": "green",
        "phase": "WAIT_FULL",
        "blocked_on": null,
        "speed": 0.75,
        "tick_accumulator": 0.75,
        "items_processed": 14
      }
    ],
    "metrics": {
      "total_produced": 18,
      "total_consumed": 14,
      "mutex_acquisitions": 32,
      "block_events": 7
    }
  }
}
```

---

## 5. Simulation Snapshot Import & Resume Endpoint

### `POST /api/sim/import`
Restores the exact simulation state in RAM from an uploaded `.json` snapshot file (`v1.0`), keeps it in `paused` state (or `running` if `auto_resume: true`), logs/updates metadata in SQLite, and broadcasts the restored state to `/ws/sim`.

#### Request Body (JSON payload)
```json
{
  "auto_resume": false,
  "snapshot": {
    "schema_version": "1.0",
    "metadata": { "...": "..." },
    "simulation": { "...": "..." }
  }
}
```

*(Note: Backend may also support `multipart/form-data` file upload on `/api/sim/import` by parsing the `.json` file directly into `snapshot`.)*

#### Response `200 OK`
```json
{
  "ok": true,
  "restored_scenario": "Deadlock-Free Contention Test",
  "step_index": 42,
  "status": "paused",
  "message": "Snapshot restored at step 42. Ready to resume."
}
```

#### Error Responses
- `400 Bad Request`: Invalid JSON syntax or unsupported `schema_version`.
- `422 Unprocessable Entity`: Inconsistent snapshot invariants (e.g., `empty + full != capacity` when `mutex == 1`, or unknown process ID in `wait_queue`).

---

## 6. Local AI Chatbot Endpoint

### `POST /api/chat`
Sends a user prompt to the local Ollama Qwen 2.5 (`3B`) instance (`http://localhost:11434/api/chat`) injected with live RAM simulation context and native tool definitions. If Qwen emits tool calls, the backend executes them against `SimulationEngine`, broadcasts the updated state via WebSocket, and returns the assistant's final natural-language response.

#### Request Body
```json
{
  "session_id": "default",
  "message": "Slow down producers to 0.5x, add 1 consumer, and explain what happens next."
}
```

#### Response `200 OK`
```json
{
  "session_id": "default",
  "reply": "I slowed all producers down to 0.5x speed and added consumer C3 (now 3 consumers total). Because consumers now drain slots faster than producers fill them, blocked producers waiting on 'empty' will wake up as soon as consumers signal 'empty'.",
  "tool_calls_executed": [
    {
      "tool": "set_speeds",
      "arguments": { "producer_speed": 0.5 },
      "status": "success"
    },
    {
      "tool": "update_actors",
      "arguments": { "consumers_delta": 1 },
      "status": "success"
    }
  ],
  "simulation_snapshot_summary": {
    "step_index": 42,
    "status": "paused",
    "buffer_occupancy": "4/4",
    "semaphores": { "mutex": 1, "empty": 0, "full": 4 }
  },
  "model": "qwen2.5:3b-instruct",
  "latency_ms": 640
}
```

#### Error Responses
- `503 Service Unavailable`: Ollama is not running on `localhost:11434` or model `qwen2.5:3b-instruct` is not pulled locally.

---

## 7. Real-Time WebSocket Protocol (`/ws/sim`)

### Connection Lifecycle
1. Client opens `ws://127.0.0.1:8000/ws/sim`.
2. Server immediately sends a `state_frame` containing the full current RAM state (no polling required).
3. Whenever the engine ticks (in `running` mode) or is mutated via `/api/sim/*` or `/api/chat`, the server broadcasts a `state_frame` to all connected clients.

### Server -> Client Broadcast Schema (`state_frame`)

```json
{
  "type": "state_frame",
  "timestamp": "2026-12-11T12:16:04.210Z",
  "status": "running",
  "step_index": 43,
  "global_speed": 1.0,
  "buffer": {
    "capacity": 4,
    "occupancy": 3,
    "in_ptr": 2,
    "out_ptr": 3,
    "slots": [
      { "index": 0, "item": { "id": "ITEM-15", "produced_by": "P1", "created_step": 33 } },
      { "index": 1, "item": { "id": "ITEM-16", "produced_by": "P2", "created_step": 36 } },
      { "index": 2, "item": null },
      { "index": 3, "item": { "id": "ITEM-18", "produced_by": "P2", "created_step": 41 } }
    ]
  },
  "semaphores": {
    "mutex": { "value": 1, "holder": null, "wait_queue": [] },
    "empty": { "value": 1, "holder": null, "wait_queue": ["P2"] },
    "full": { "value": 3, "holder": null, "wait_queue": [] }
  },
  "processes": [
    {
      "id": "P1",
      "role": "producer",
      "state": "waiting",
      "ui_color": "yellow",
      "phase": "WAIT_MUTEX",
      "blocked_on": null,
      "speed": 0.5,
      "items_processed": 10,
      "last_action": "Woken from empty queue; queued for mutex"
    },
    {
      "id": "P2",
      "role": "producer",
      "state": "blocked",
      "ui_color": "yellow",
      "phase": "WAIT_EMPTY",
      "blocked_on": "empty",
      "speed": 0.5,
      "items_processed": 8,
      "last_action": "wait(empty) -> blocked (empty == 0)"
    },
    {
      "id": "C1",
      "role": "consumer",
      "state": "running",
      "ui_color": "green",
      "phase": "SIGNAL_EMPTY",
      "blocked_on": null,
      "speed": 2.0,
      "items_processed": 15,
      "last_action": "Consumed ITEM-17; signaled empty (0 -> 1), woke P1"
    },
    {
      "id": "C2",
      "role": "consumer",
      "state": "idle",
      "ui_color": "gray",
      "phase": "IDLE",
      "blocked_on": null,
      "speed": 1.0,
      "items_processed": 0,
      "last_action": "Ready for next cycle"
    }
  ],
  "event_log": [
    {
      "step": 43,
      "actor": "C1",
      "event": "SIGNAL_EMPTY",
      "detail": "C1 released buffer slot 2 and woke P1 from empty queue."
    }
  ],
  "metrics": {
    "total_produced": 18,
    "total_consumed": 15,
    "mutex_acquisitions": 33,
    "block_events": 7
  }
}
```

### Optional Client -> Server Heartbeat
Clients may send `{ "type": "ping" }` and the server responds with `{ "type": "pong" }` to verify socket liveness. State mutations are performed over REST (`POST`/`PATCH`) so all changes have deterministic HTTP validation and responses.
