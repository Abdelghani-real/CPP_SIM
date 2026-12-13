# Producer–Consumer Lab (Operating Systems II)

Local interactive visualizer and AI tutor for the **Producer–Consumer synchronization problem** using discrete-step counting semaphores (`empty`, `full`, `mutex`), FIFO wait queues, portable `.json` state snapshots (`v1.0`), and a local Ollama (`qwen2.5:3b`) assistant.

## Architecture

- **`server/`**: FastAPI + WebSocket (`/ws/sim`) + SQLite (`data/app.db`) + discrete-step `SimulationEngine` in Python RAM + async `httpx` Ollama client.
- **`client/`**: React + TypeScript + Vite interactive visualizer (with full standalone fallback when the backend is stopped).
- **`DOCS/`**: System specifications (`project_overiew.md`, `api.md`, `db_schema.md`, `Implementation.md`, `tools_used.md`, `user_UI_flow.md`).

## Quick Start

### 1. Local AI Model (Optional for AI Tutor)
```bash
ollama pull qwen2.5:3b
ollama serve
```

### 2. Backend Setup & Run
```bash
cd server
/usr/bin/python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Frontend Build & Dev
```bash
cd client
npm install
npm run build   # Builds client/dist (served automatically by FastAPI on :8000)
npm run dev     # Or run Vite dev server on :5173 proxying /api and /ws to :8000
```

## Running Backend Tests

```bash
cd server
.venv/bin/pytest
.venv/bin/ruff check app tests
```
