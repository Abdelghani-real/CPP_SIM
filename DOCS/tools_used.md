# Tools, Libraries & Architectural Justifications

All technologies are selected to satisfy the project's **100% offline/local execution constraint**, deterministic concurrency visualization, low hardware footprint on student laptops, and clean maintainability for a 3rd-Year Operating Systems II deliverable.

---

## 1. Backend & Simulation Engine

| Category | Tool / Library | Target Version / Tag | Role in Project | Architectural Justification |
| :--- | :--- | :--- | :--- | :--- |
| **Language** | Python | `3.11+` (`3.11` / `3.12`/`3.15`) | Primary backend & simulation language | Native `asyncio` improvements, clean typing (`Enum`, `dataclass`, `|` unions), and universal compatibility with FastAPI, SQLAlchemy, and Pydantic. |
| **Web Framework** | FastAPI | `0.115.6` | REST API & WebSocket server | Built-in ASGI WebSocket support, automatic Pydantic validation (`422` errors), and OpenAPI `/docs` generation for easy API testing and academic demos. |
| **ASGI Server** | Uvicorn (`standard`) | `0.32.1` | Local HTTP/WebSocket server runtime | High-performance `asyncio` event loop serving both REST/WebSockets and static frontend assets from a single `uvicorn` process. |
| **Data Validation** | Pydantic | `2.10.3` | Request/response, WS frame & JSON Snapshot `v1.0` validation | Enforces strict bounds (`speed` `0.25..4.0`, `capacity` `1..20`) and validates imported `.json` snapshots before touching RAM state. |
| **Async HTTP Client** | `httpx` | `0.28.1` | Non-blocking HTTP calls to Ollama | Native `async/await` support ensures waiting for local LLM inference never blocks the WebSocket simulation ticker loop. |
| **Local LLM Runtime** | `Ollama` | `0.6.5` | Local LLM **management** and inference runtime | Runs and manages locally hosted language models, providing a local API for AI-powered features without relying on external cloud services. Integrates with httpx through asynchronous HTTP requests to prevent LLM inference from blocking the WebSocket simulation loop. |
---

## 2. Database & State Persistence

| Category | Tool / Library | Target Version / Tag | Role in Project | Architectural Justification |
| :--- | :--- | :--- | :--- | :--- |
| **Simulation State** | In-Memory Python RAM | Built-in | Live `SimulationEngine` state (`step_index`, buffer, semaphores, queues) | **Why RAM over DB-per-step:** Writing every `250ms` tick to SQLite would introduce disk I/O latency, lock contention, and unnecessary wear. Keeping live state in RAM ensures deterministic sub-millisecond transitions and smooth UI animations. |
| **Relational DB** | SQLite | `3.45+` (bundled with Python) | Embedded zero-config database (`data/app.db`) | Requires zero external server setup (unlike PostgreSQL), runs 100% offline in a single file, and cleanly persists presets, scenario metadata, and chat history. |
| **ORM** | SQLAlchemy | `2.0.36` | Schema definition, queries, and startup preset seeding | Type-safe declarative models (`Preset`, `SavedScenario`, `ChatHistory`) with clean migration/initialization on startup. |
| **Snapshot Format** | JSON (`v1.0`) | RFC 8259 | On-demand save/resume of exact simulation snapshots | Human-readable, portable `.json` files let students inspect, share, and resume exact semaphore & buffer states without touching the database. |

---

## 3. Local AI Assistant & Inference Runtime

| Category | Tool / Library | Target Version / Tag | Role in Project | Architectural Justification |
| :--- | :--- | :--- | :--- | :--- |
| **LLM Runtime** | Ollama | `0.4.x+` (`http://localhost:11434`) | Local model server & OpenAI/Ollama chat API | Provides one-command local model serving, GPU/CPU automatic offloading, and native structured `tools` / `tool_calls` support offline. |
| **LLM Model** | Qwen 2.5 (`3B`) | `qwen2.5:3b-instruct` (alt: `qwen2.5-coder:3b-instruct`) | OS Q&A, live state explanation, and simulation control | **Why Local Qwen 2.5 (3B):** (1) Runs smoothly on consumer CPUs or 4–6 GB VRAM GPUs (~2.0 GB quantized footprint), (2) requires zero internet or paid cloud API keys, (3) reliably supports native JSON tool calling unlike smaller <1.5B models, and (4) keeps live RAM context private and low-latency. |

---

## 4. Frontend Visualizer

| Category | Tool / Library | Target Version / Tag | Role in Project | Architectural Justification |
| :--- | :--- | :--- | :--- | :--- |
| **Markup** | HTML5 | Standard | Semantic layout (Control Bar, Buffer Stage, Swimlanes, Chat Drawer) | Zero build tooling (`npm`/`vite` unnecessary), opens directly via FastAPI static files or browser. |
| **Styling** | CSS3 | Standard (Grid, Flexbox, Transitions) | Color-coded states (Green/Yellow/Gray-Blue) & token animations | Hardware-accelerated CSS transitions cleanly animate buffer slots, semaphore queues, and actor state changes with minimal complexity. |
| **Client Logic** | Vanilla JavaScript | ES2022+ | WebSocket client, DOM diffing, REST controls & file upload/download | Eliminates framework boilerplate and dependency rot while demonstrating pure browser WebSocket + `fetch` + `Blob`/`FileReader` APIs. |

---

## 5. Development, Design, Testing & Documentation Software

| Category | Tool / Library | Target Version / Tag | Role in Project | Architectural Justification |
| :--- | :--- | :--- | :--- | :--- |
| **IDE / Code Editor** | Visual Studio Code (VS Code) | `1.95+` | Primary code editor & debugging environment | Lightweight extensible IDE with integrated Python/FastAPI debugging, SQLite inspection, Git integration, and live Markdown/Mermaid preview. |
| **UI/UX Design** | Figma | Desktop / Web | UI wireframing, layout prototyping & color system design | Used to design the 4-region visualizer layout (Control Bar, Buffer & Semaphore Stage, Swimlanes, Chatbot Drawer) and verify Green/Yellow/Gray-Blue state contrast before writing HTML/CSS. |
| **DB Modeling** | dbdiagram.io | Web (DBML) | Relational schema design & ER diagram visualization | Rapidly models `presets`, `saved_scenarios`, and `chat_history` tables using DBML to validate foreign keys and export clean ER diagrams for documentation. |
| **Test Runner** | `pytest` + `pytest-asyncio` | `8.3.4` / `0.24.0` | Unit tests for semaphore invariants & async FastAPI endpoints | Verifies critical OS properties (`empty + full == capacity`, mutual exclusion, FIFO queue wakeups, snapshot round-trips) automatically. |
| **Linter / Formatter** | `ruff` | `0.8.x` | Fast Python linting & code formatting | Keeps backend code clean and PEP-8 compliant in milliseconds. |
| **Diagrams** | Mermaid.js | `10.x` / `11.x` | ER diagrams (`db_schema.md`) & UI flowcharts (`user_UI_flow.md`) | Plain-text version-controlled diagrams that render natively in GitHub/VS Code and export directly to SVG/PNG for the final OS II report. |
| **Version Control** | Git | `2.40+` | Source control & milestone tracking | Tracks phases cleanly across documentation, engine, API, UI, and AI integration. |
