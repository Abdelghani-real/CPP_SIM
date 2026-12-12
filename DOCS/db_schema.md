# Database & Snapshot Schema

## Storage Architecture Overview

This system deliberately separates **hot simulation state** from **persistent metadata** to guarantee real-time animation performance without disk I/O bottlenecks:

1. **In-Memory RAM (`SimulationEngine`)**: Holds every live tick (`step_index`, buffer slots, `mutex`/`empty`/`full` counters, FIFO wait queues, and per-actor speeds). **Zero disk writes occur per simulation step.**
2. **SQLite (`data/app.db` via SQLAlchemy)**: Stores lightweight relational metadata:
   - `presets`: Built-in Producer-Consumer educational configurations seeded on startup.
   - `saved_scenarios`: Metadata index for exported `.json` snapshots (filename, preset reference, counts, step checkpoint, timestamps).
   - `chat_history`: Persistent local AI conversation turns (with optional tool-call logs) keyed by `session_id` and optionally linked to a scenario.
3. **On-Demand `.json` Snapshots (`v1.0`)**: Portable, human-readable JSON files downloaded via `/api/sim/export` and re-hydrated into RAM via `/api/sim/import` to resume at the exact stopped state.

---

## Entity-Relationship Diagram

```mermaid
erDiagram
    PRESETS ||--o{ SAVED_SCENARIOS : "inspires_or_seeds"
    SAVED_SCENARIOS ||--o{ CHAT_HISTORY : "contextualizes"

    PRESETS {
        int id PK
        string slug UK
        string name
        string description
        int producer_count
        int consumer_count
        int buffer_capacity
        float default_producer_speed
        float default_consumer_speed
        boolean is_default
        datetime created_at
    }

    SAVED_SCENARIOS {
        string id PK
        int preset_id FK
        string name
        string file_name UK
        string description
        string schema_version
        int producer_count
        int consumer_count
        int buffer_capacity
        int step_index
        string snapshot_sha256
        datetime created_at
        datetime updated_at
    }

    CHAT_HISTORY {
        int id PK
        string session_id
        string scenario_id FK
        string role
        text content
        text tool_calls_json
        string model_name
        int sim_step_index
        datetime created_at
    }
```

---

## SQLite Relational Schema (`SQLAlchemy` / DDL)

### 1. `presets`
Stores immutable/default educational templates loaded on launch or via the Preset dropdown.

```sql
CREATE TABLE presets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    producer_count INTEGER NOT NULL CHECK (producer_count BETWEEN 1 AND 12),
    consumer_count INTEGER NOT NULL CHECK (consumer_count BETWEEN 1 AND 12),
    buffer_capacity INTEGER NOT NULL CHECK (buffer_capacity BETWEEN 1 AND 20),
    default_producer_speed REAL NOT NULL DEFAULT 1.0 CHECK (default_producer_speed BETWEEN 0.25 AND 4.0),
    default_consumer_speed REAL NOT NULL DEFAULT 1.0 CHECK (default_consumer_speed BETWEEN 0.25 AND 4.0),
    is_default BOOLEAN NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

### 2. `saved_scenarios`
Tracks metadata for user-named `.json` snapshot exports so the UI and report can catalog saved cases without parsing every JSON file on disk.

```sql
CREATE TABLE saved_scenarios (
    id TEXT PRIMARY KEY, -- e.g. "scn_8f31c2a0"
    preset_id INTEGER NULL REFERENCES presets(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    file_name TEXT NOT NULL UNIQUE,
    description TEXT NULL,
    schema_version TEXT NOT NULL DEFAULT '1.0',
    producer_count INTEGER NOT NULL CHECK (producer_count BETWEEN 1 AND 12),
    consumer_count INTEGER NOT NULL CHECK (consumer_count BETWEEN 1 AND 12),
    buffer_capacity INTEGER NOT NULL CHECK (buffer_capacity BETWEEN 1 AND 20),
    step_index INTEGER NOT NULL DEFAULT 0 CHECK (step_index >= 0),
    snapshot_sha256 TEXT NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_saved_scenarios_created_at ON saved_scenarios(created_at DESC);
```

### 3. `chat_history`
Persists local Qwen assistant messages and executed tool-call records across browser refreshes.

```sql
CREATE TABLE chat_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL DEFAULT 'default',
    scenario_id TEXT NULL REFERENCES saved_scenarios(id) ON DELETE SET NULL,
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
    content TEXT NOT NULL,
    tool_calls_json TEXT NULL, -- JSON array of executed tool calls, if any
    model_name TEXT NOT NULL DEFAULT 'qwen2.5:3b-instruct',
    sim_step_index INTEGER NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_chat_session_created ON chat_history(session_id, created_at ASC);
```

---

## Default Seed Data (`presets`)

Executed idempotently on FastAPI startup (`seed_presets()`):

```sql
INSERT OR IGNORE INTO presets (
    slug, name, description,
    producer_count, consumer_count, buffer_capacity,
    default_producer_speed, default_consumer_speed, is_default
) VALUES
(
    'balanced-default',
    'Balanced (Default)',
    '2 producers and 2 consumers sharing a 5-slot buffer at equal 1.0x speed.',
    2, 2, 5, 1.0, 1.0, 1
),
(
    'fast-producer-overflow',
    'Fast Producers / Slow Consumers',
    'Demonstrates producers blocking on the empty semaphore when the buffer becomes full.',
    3, 1, 4, 2.0, 0.5, 0
),
(
    'fast-consumer-underflow',
    'Slow Producers / Fast Consumers',
    'Demonstrates consumers blocking on the full semaphore when the buffer is empty.',
    1, 3, 4, 0.5, 2.0, 0
),
(
    'high-mutex-contention',
    'High Mutex Contention',
    '4 producers and 4 consumers competing for a tight 2-slot buffer to highlight FIFO mutex queuing.',
    4, 4, 2, 1.5, 1.5, 0
),
(
    'single-slot-handoff',
    'Single-Slot Rendezvous',
    'Capacity-1 buffer enforcing strict alternating handoff between 1 producer and 1 consumer.',
    1, 1, 1, 1.0, 1.0, 0
);
```

---

## Formal JSON Snapshot Schema (`v1.0`)

Every exported `.json` file conforms to `schema_version: "1.0"` so any saved case can be validated by Pydantic on `/api/sim/import` and restored identically into RAM.

### Schema Definition

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "ProducerConsumerSnapshotV1",
  "type": "object",
  "required": ["schema_version", "metadata", "simulation"],
  "properties": {
    "schema_version": { "type": "string", "const": "1.0" },
    "metadata": {
      "type": "object",
      "required": ["scenario_id", "scenario_name", "file_name", "saved_at"],
      "properties": {
        "scenario_id": { "type": "string" },
        "preset_id": { "type": ["integer", "null"] },
        "scenario_name": { "type": "string" },
        "file_name": { "type": "string" },
        "description": { "type": ["string", "null"] },
        "saved_at": { "type": "string", "format": "date-time" }
      }
    },
    "simulation": {
      "type": "object",
      "required": ["status", "step_index", "global_speed", "next_item_seq", "buffer", "semaphores", "processes", "metrics"],
      "properties": {
        "status": { "type": "string", "enum": ["paused", "running", "idle"] },
        "step_index": { "type": "integer", "minimum": 0 },
        "global_speed": { "type": "number", "minimum": 0.25, "maximum": 4.0 },
        "next_item_seq": { "type": "integer", "minimum": 1 },
        "buffer": {
          "type": "object",
          "required": ["capacity", "in_ptr", "out_ptr", "slots"],
          "properties": {
            "capacity": { "type": "integer", "minimum": 1, "maximum": 20 },
            "in_ptr": { "type": "integer", "minimum": 0 },
            "out_ptr": { "type": "integer", "minimum": 0 },
            "slots": {
              "type": "array",
              "items": {
                "type": "object",
                "required": ["index", "item"],
                "properties": {
                  "index": { "type": "integer" },
                  "item": {
                    "type": ["object", "null"],
                    "required": ["id", "produced_by", "created_step"],
                    "properties": {
                      "id": { "type": "string" },
                      "produced_by": { "type": "string" },
                      "created_step": { "type": "integer" }
                    }
                  }
                }
              }
            }
          }
        },
        "semaphores": {
          "type": "object",
          "required": ["mutex", "empty", "full"],
          "properties": {
            "mutex": { "$ref": "#/$defs/semaphore" },
            "empty": { "$ref": "#/$defs/semaphore" },
            "full": { "$ref": "#/$defs/semaphore" }
          }
        },
        "processes": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["id", "role", "state", "ui_color", "phase", "blocked_on", "speed", "tick_accumulator", "items_processed"],
            "properties": {
              "id": { "type": "string" },
              "role": { "type": "string", "enum": ["producer", "consumer"] },
              "state": { "type": "string", "enum": ["running", "waiting", "blocked", "idle", "completed"] },
              "ui_color": { "type": "string", "enum": ["green", "yellow", "gray"] },
              "phase": { "type": "string" },
              "blocked_on": { "type": ["string", "null"], "enum": ["mutex", "empty", "full", null] },
              "speed": { "type": "number", "minimum": 0.25, "maximum": 4.0 },
              "tick_accumulator": { "type": "number", "minimum": 0.0 },
              "items_processed": { "type": "integer", "minimum": 0 }
            }
          }
        },
        "metrics": {
          "type": "object",
          "required": ["total_produced", "total_consumed", "mutex_acquisitions", "block_events"],
          "properties": {
            "total_produced": { "type": "integer", "minimum": 0 },
            "total_consumed": { "type": "integer", "minimum": 0 },
            "mutex_acquisitions": { "type": "integer", "minimum": 0 },
            "block_events": { "type": "integer", "minimum": 0 }
          }
        }
      }
    }
  },
  "$defs": {
    "semaphore": {
      "type": "object",
      "required": ["value", "holder", "wait_queue"],
      "properties": {
        "value": { "type": "integer", "minimum": 0 },
        "holder": { "type": ["string", "null"] },
        "wait_queue": { "type": "array", "items": { "type": "string" } }
      }
    }
  }
}
```

### Mapping Between JSON Snapshot (`v1.0`) and SQLite `saved_scenarios`

| JSON Snapshot Field | SQLite `saved_scenarios` Column | Purpose |
| :--- | :--- | :--- |
| `metadata.scenario_id` | `id` | Unique identifier linking exported files, metadata rows, and optional chat logs. |
| `metadata.preset_id` | `preset_id` | Traces which educational preset the custom case originated from (nullable). |
| `metadata.scenario_name` | `name` | Display title shown in UI history/reports. |
| `metadata.file_name` | `file_name` | User-specified `.json` file name. |
| `metadata.description` | `description` | Optional user summary of the scenario. |
| `schema_version` | `schema_version` | Ensures forward-compatible validation (`"1.0"`). |
| Count of `processes` where `role == "producer"` | `producer_count` | Indexed summary column for fast SQLite listing without JSON parsing. |
| Count of `processes` where `role == "consumer"` | `consumer_count` | Indexed summary column for fast SQLite listing without JSON parsing. |
| `simulation.buffer.capacity` | `buffer_capacity` | Indexed summary column for scenario comparison. |
| `simulation.step_index` | `step_index` | Displays exact checkpoint step where the user paused/exported. |
| SHA-256 of canonical `simulation` JSON | `snapshot_sha256` | Integrity verification to detect corrupted/modified `.json` files on import. |
| `metadata.saved_at` | `created_at` / `updated_at` | Audit timestamps. |
