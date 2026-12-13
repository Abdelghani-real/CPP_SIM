# Producer–Consumer Concurrency Visualizer with Local AI Assistant

An interactive, 100% local concurrency laboratory built for **Operating Systems II** (**University of Yahia Fares of Médéa — L3 Computer Science**). It visualizes the classic **Producer–Consumer bounded-buffer problem** using deterministic discrete-step semaphores (`mutex`, `empty`, `full`), FIFO wait queues, portable `.json` state snapshots, and an offline **OS Tutor** powered by a local **Ollama** (`qwen2.5:3b`) language model.

---

## 1. Project Overview & Key Features

- **Deadlock-Free Bounded-Buffer Synchronization (`mutex`, `empty`, `full`):**
  - Producers execute `wait(empty) → wait(mutex) → write(buf[in]) → signal(mutex) → signal(full)`.
  - Consumers execute `wait(full) → wait(mutex) → read(buf[out]) → signal(mutex) → signal(empty)`.
  - Deterministic FIFO wakeup queues guarantee fair thread scheduling without OS-thread race conditions.
- **Real-Time Visualizers & Playback Controls:**
  - Color-coded actor states: **Green** = `Running`, **Yellow** = `Waiting / Blocked` on a semaphore queue, **Slate** = `Ready / Idle`.
  - Live **Semaphore Monitor**, **Bounded Buffer** ring-buffer view (`head` / `tail` pointers & occupancy bar), and **Scheduler Queue**.
  - **Play**, **Pause**, **Step Forward** (1 discrete tick), **Reset**, **Preset Mix** (5 built-in scenarios), global and per-actor speed sliders (`0.25×`–`4.0×`), and dynamic `+` / `-` controls for producers, consumers, and buffer capacity.
- **Portable Save & Exact Resume (`.json` Snapshot `v1.0`):**
  - Export the exact RAM simulation state (step index, buffer slots, semaphore counters, FIFO wait queues, speeds) as a `.json` file and resume later at the exact paused step.
- **Offline Local AI Assistant (`OS Tutor` via Ollama `qwen2.5:3b`):**
  - Context-aware assistant injected with live RAM state and native tool calling (`control_simulation`, `update_actors`, `set_speeds`, `update_buffer_capacity`, `get_simulation_state`).
  - Enforces an Operating Systems II scope guardrail so off-topic queries are politely declined.

---

## 2. System Requirements

| Component | Minimum | Recommended |
| :--- | :--- | :--- |
| **Operating System** | Linux (Ubuntu 22.04+), Windows 10/11 (64-bit), macOS 13+ | Linux (Ubuntu 24.04), Windows 11 (WSL2), macOS 14+ |
| **CPU** | 4-core x86_64 or Apple Silicon | 8-core x86_64 or Apple M1/M2/M3 (or NVIDIA/Apple GPU for faster LLM inference) |
| **RAM** | **8 GB** (required to host `qwen2.5:3b` ~1.9 GB + app containers) | **16 GB+** |
| **Storage** | **4 GB** free disk space (`qwen2.5:3b` + Docker images / dependencies) | **8 GB+** SSD |
| **Docker Mode** | Docker Engine 24+ / Docker Desktop + Docker Compose v2 | Latest Docker Engine / Docker Desktop |
| **Native Mode** | Python `3.10+` (`3.12` recommended), Node.js `20.19+` (`22` recommended) | Python `3.12`, Node.js `22 LTS` |

---

## 3. Prerequisites — Step 1: Install Ollama & Pull `qwen2.5:3b` (Required for Both Modes)

The AI Tutor runs **100% locally** on your host machine via Ollama so no internet connection or paid API keys are required during runtime.

### Install Ollama

- **Linux:**
  ```bash
  curl -fsSL https://ollama.com/install.sh | sh
  ```
- **Windows (PowerShell):**
  ```powershell
  irm https://ollama.com/install.ps1 | iex
  ```
- **macOS:**
  ```bash
  brew install ollama
  ```
  *(Or download the macOS installer directly from [ollama.com/download](https://ollama.com/download).)*

### Pull the Model & Verify Ollama Is Running

```bash
ollama pull qwen2.5:3b
```

Verify that Ollama is running and listening on port `11434`:
```bash
ollama list
curl http://localhost:11434/api/tags
```
*(If Ollama is not running as a background service, start it in a dedicated terminal with `ollama serve`.)*

---

## 4. Option A: Run with Docker (Recommended)

Docker Compose builds both the FastAPI backend (`python:3.12-slim`) and the React/Nginx frontend (`node:22-alpine` → `nginx:alpine`), persists SQLite data in a named Docker volume (`sqlite_data`), and proxies `/api/*` and `/ws/*` seamlessly through Nginx.

> **Linux Host-Networking Note for Ollama:**
> By default on Linux, `ollama serve` binds only to `127.0.0.1:11434`, which blocks requests coming from inside the Docker bridge network via `host.docker.internal`. Before starting Docker on Linux, ensure Ollama listens on all interfaces:
> - **Temporary session:** stop the local daemon and run `OLLAMA_HOST=0.0.0.0:11434 ollama serve`
> - **Permanent systemd service:** run `sudo systemctl edit ollama`, add:
>   ```ini
>   [Service]
>   Environment="OLLAMA_HOST=0.0.0.0:11434"
>   ```
>   then run `sudo systemctl daemon-reload && sudo systemctl restart ollama`.
>
> *(On Windows and macOS Docker Desktop, `host.docker.internal` works out of the box.)*

### Start the Application

From the repository root:
```bash
docker compose up --build
```

### Access URLs
- **Web Visualizer (Frontend):** [http://localhost:3000](http://localhost:3000)
- **FastAPI Interactive API Docs:** [http://localhost:8000/docs](http://localhost:8000/docs)

### Stop the Application
```bash
docker compose down
```
*(To also wipe the persisted SQLite database volume, run `docker compose down -v`.)*

---

## 5. Option B: Run Natively (Manual Setup without Docker)

All commands below use relative paths from the repository root (`CPP_SIM/`).

### 1. Backend Setup (FastAPI + SQLite + WebSockets)

- **Linux / macOS (Bash):**
  ```bash
  python3 -m venv server/.venv
  source server/.venv/bin/activate
  pip install -r server/requirements.txt
  uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir server
  ```

- **Windows (PowerShell):**
  ```powershell
  python -m venv server\.venv
  .\server\.venv\Scripts\Activate.ps1
  pip install -r server\requirements.txt
  uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir server
  ```

> The backend automatically reads `OLLAMA_BASE_URL` (defaulting to `http://localhost:11434`) and initializes the SQLite database at `data/app.db`.

### 2. Frontend Setup (React + Vite)

Open a **second terminal** at the repository root:

- **Linux / macOS / Windows:**
  ```bash
  cd client
  npm install
  npm run dev
  ```

Open the Vite development server at **[http://localhost:5173](http://localhost:5173)** (Vite automatically proxies `/api` and `/ws` to `http://127.0.0.1:8000`).

*(Optional single-process production mode: run `npm run build` inside `client/`, then open [http://127.0.0.1:8000](http://127.0.0.1:8000) directly — FastAPI serves `client/dist/` automatically.)*

### 3. Run Backend Tests & Linter

From the `server/` directory with `.venv` activated:
```bash
pytest -v
ruff check app tests
```

---

## 6. Project Directory Structure

```text
CPP_SIM/
├── DOCS/                          # Architecture, API, DB schema & UI specifications
│   ├── Implementation.md
│   ├── api.md
│   ├── db_schema.md
│   ├── project_overiew.md
│   ├── tools_used.md
│   └── user_UI_flow.md
├── client/                        # React + TypeScript + Vite frontend
│   ├── src/
│   │   ├── components/            # TopHeader, SemaphoreSidebar, SimulationStage, ControlDock, OsTutorDrawer, CaseModals
│   │   ├── engine/                # Client-side fallback simulator & default presets
│   │   ├── hooks/                 # useSimulation hook (REST + WebSocket auto-reconnect)
│   │   ├── services/              # API client & local tutor fallback
│   │   ├── styles/                # Engineering-notebook CSS theme
│   │   └── types/                 # TypeScript domain contracts
│   ├── Dockerfile                 # Multi-stage Node 22 build + Nginx static/proxy runtime
│   ├── nginx.conf                 # SPA fallback + /api and /ws reverse proxy to backend:8000
│   ├── package.json
│   └── vite.config.ts
├── server/                        # Python 3.12+ FastAPI + Uvicorn + SQLite backend
│   ├── app/
│   │   ├── engine/                # Discrete CountingSemaphore, Mutex & SimulationEngine
│   │   ├── models/                # Pydantic domain schemas & SQLAlchemy ORM models
│   │   ├── routers/               # /api/presets, /api/sim/*, /ws/sim, /api/chat
│   │   ├── services/              # WebSocket manager, SQLite persistence, Ollama agent
│   │   ├── config.py              # Env-driven settings (OLLAMA_BASE_URL, DB path, timeouts)
│   │   └── main.py                # FastAPI app, lifespan & static dist serving
│   ├── tests/                     # pytest unit, API & Ollama tool-calling tests
│   ├── Dockerfile                 # python:3.12-slim backend image
│   ├── pytest.ini
│   └── requirements.txt
├── data/                          # Local SQLite database directory (gitignored)
├── docker-compose.yml             # Multi-container orchestration (backend + frontend + sqlite_data)
└── README.md
```

---

## 7. Academic Metadata

- **Institution:** University of Yahia Fares of Médéa — Faculty of Sciences, Department of Computer Science
- **Level / Course:** L3 Computer Science — Operating Systems II (OS II)
- **Project Title:** CPP SIM (Consumer Producer Problem Simulator)
- **Authors (Binôme):** *Abdelghani Sadi* 
- **Group:** *02*
- **Academic Year:** 2026 / 2027
