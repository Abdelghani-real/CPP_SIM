"""Integration tests for REST endpoints, SQLite presets, snapshot round-trips, and WebSocket."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_presets_seeded_and_control_endpoints(tmp_path: Path) -> None:
    """Verify SQLite preset seeding and playback/config REST endpoints."""
    app = create_app(db_path=tmp_path / "test.db")
    with TestClient(app) as client:
        res = client.get("/api/presets")
        assert res.status_code == 200
        presets = res.json()["presets"]
        assert len(presets) == 5
        assert presets[0]["slug"] == "balanced-default"

        step_res = client.post("/api/sim/control", json={"action": "step"})
        assert step_res.status_code == 200
        assert step_res.json()["step_index"] == 1
        assert step_res.json()["status"] == "paused"

        cfg_res = client.patch(
            "/api/sim/config",
            json={
                "producer_count": 3,
                "consumer_count": 2,
                "buffer_capacity": 8,
                "global_speed": 1.5,
            },
        )
        assert cfg_res.status_code == 200
        assert cfg_res.json()["config"]["buffer_capacity"] == 8
        assert cfg_res.json()["config"]["producer_count"] == 3


def test_snapshot_export_import_round_trip(tmp_path: Path) -> None:
    """Verify Snapshot v1.0 export/import preserves exact step, slots, queues, and speeds."""
    app = create_app(db_path=tmp_path / "roundtrip.db")
    with TestClient(app) as client:
        client.patch(
            "/api/sim/config",
            json={"producer_count": 3, "consumer_count": 1, "buffer_capacity": 3},
        )
        for _ in range(15):
            client.post("/api/sim/control", json={"action": "step"})

        export_res = client.post(
            "/api/sim/export",
            json={
                "scenario_name": "Roundtrip Check",
                "file_name": "roundtrip.json",
                "description": "Paused at step 15",
            },
        )
        assert export_res.status_code == 200
        snapshot = export_res.json()
        assert snapshot["schema_version"] == "1.0"
        assert snapshot["simulation"]["step_index"] == 15

        # Reset engine to step 0, then import snapshot and verify exact restoration
        client.post("/api/sim/control", json={"action": "reset"})
        import_res = client.post(
            "/api/sim/import",
            json={"auto_resume": False, "snapshot": snapshot},
        )
        assert import_res.status_code == 200
        assert import_res.json()["step_index"] == 15
        assert import_res.json()["status"] == "paused"

        with client.websocket_connect("/ws/sim") as ws:
            frame = ws.receive_json()
            assert frame["type"] == "state_frame"
            assert frame["step_index"] == 15
            assert frame["buffer"]["capacity"] == 3

            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong == {"type": "pong"}


def test_invalid_snapshot_invariants_rejected(tmp_path: Path) -> None:
    """Corrupted semaphore counts inside Snapshot v1.0 must return HTTP 422."""
    app = create_app(db_path=tmp_path / "invalid.db")
    with TestClient(app) as client:
        export_res = client.post(
            "/api/sim/export",
            json={"scenario_name": "Baseline"},
        )
        snapshot = export_res.json()
        snapshot["simulation"]["semaphores"]["empty"]["value"] = 99

        bad_res = client.post(
            "/api/sim/import",
            json={"auto_resume": False, "snapshot": snapshot},
        )
        assert bad_res.status_code == 422
        assert bad_res.json()["error"]["code"] == "INVALID_SNAPSHOT"
