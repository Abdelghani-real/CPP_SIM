import { useCallback, useEffect, useRef, useState } from "react";
import { LocalSimulationEngine } from "../engine/localSimulator";
import { DEFAULT_PRESETS } from "../engine/presets";
import {
  fetchPresets,
  runLocalTutorFallback,
  sendBackendChat,
  sendBackendConfig,
  sendBackendControl,
  triggerSnapshotDownload,
} from "../services/simulationApi";
import type {
  ChatMessage,
  PresetConfig,
  SimConfigPatch,
  SimulationStateFrame,
  SnapshotV1,
} from "../types/simulation";

export function useSimulation() {
  const engineRef = useRef<LocalSimulationEngine>(
    new LocalSimulationEngine(DEFAULT_PRESETS[0])
  );
  const wsRef = useRef<WebSocket | null>(null);

  const [frame, setFrame] = useState<SimulationStateFrame>(() =>
    engineRef.current.toFrame()
  );
  const [presets, setPresets] = useState<PresetConfig[]>(DEFAULT_PRESETS);
  const [backendConnected, setBackendConnected] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [toast, setToast] = useState<{ type: "error" | "info"; text: string } | null>(
    null
  );
  const [connectorLabels, setConnectorLabels] = useState(() =>
    engineRef.current.getConnectorLabels()
  );
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "Welcome to Producer-Consumer Lab! Ask me about semaphore states, deadlock prevention, or tell me to pause, adjust speeds, or add/remove actors.",
      timestamp: new Date().toISOString(),
      model: "qwen2.5:3b-instruct",
    },
  ]);
  const [chatLoading, setChatLoading] = useState(false);

  const showToast = useCallback((text: string, type: "error" | "info" = "error") => {
    setToast({ text, type });
    setTimeout(() => {
      setToast((prev) => (prev?.text === text ? null : prev));
    }, 4000);
  }, []);

  const syncFromLocal = useCallback(() => {
    setFrame(engineRef.current.toFrame());
    setConnectorLabels(engineRef.current.getConnectorLabels());
  }, []);

  // Load presets and connect WebSocket with exponential backoff reconnect
  useEffect(() => {
    let active = true;
    let reconnectTimer: number | undefined;
    let backoffMs = 500;

    const connectWs = () => {
      if (!active) return;
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${protocol}//${window.location.host}/ws/sim`;
      try {
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;
        ws.onopen = () => {
          if (!active) return;
          backoffMs = 500;
          setWsConnected(true);
          setBackendConnected(true);
        };
        ws.onmessage = (event) => {
          if (!active) return;
          try {
            const payload = JSON.parse(event.data);
            if (payload?.type === "state_frame") {
              setFrame(payload as SimulationStateFrame);
              if (
                payload.producer_connector_label ||
                payload.consumer_connector_label
              ) {
                setConnectorLabels({
                  producerLabel:
                    payload.producer_connector_label || "wait(empty)",
                  consumerLabel:
                    payload.consumer_connector_label || "signal(empty)",
                });
              }
            }
          } catch {
            // ignore malformed heartbeat
          }
        };
        ws.onclose = () => {
          if (!active) return;
          setWsConnected(false);
          reconnectTimer = window.setTimeout(connectWs, backoffMs);
          backoffMs = Math.min(backoffMs * 2, 5000);
        };
        ws.onerror = () => {
          if (!active) return;
          setWsConnected(false);
        };
      } catch {
        setWsConnected(false);
      }
    };

    fetchPresets().then(({ presets: loaded, backendOnline }) => {
      if (!active) return;
      setPresets(loaded);
      setBackendConnected(backendOnline);
      if (backendOnline) {
        connectWs();
      }
    });

    return () => {
      active = false;
      if (reconnectTimer !== undefined) {
        window.clearTimeout(reconnectTimer);
      }
      wsRef.current?.close();
    };
  }, []);

  // Local 250ms ticker when running in standalone mode (when backend WS is offline)
  useEffect(() => {
    if (wsConnected || frame.status !== "running") return;
    const timer = window.setInterval(() => {
      engineRef.current.stepTick();
      syncFromLocal();
    }, 250);
    return () => window.clearInterval(timer);
  }, [wsConnected, frame.status, syncFromLocal]);

  const control = useCallback(
    async (action: "play" | "pause" | "step" | "reset") => {
      if (backendConnected) {
        const ok = await sendBackendControl(action);
        if (ok) return;
      }
      engineRef.current.control(action);
      syncFromLocal();
    },
    [backendConnected, syncFromLocal]
  );

  const loadPreset = useCallback(
    async (preset: PresetConfig) => {
      if (backendConnected) {
        const ok = await sendBackendControl("load_preset", preset.id);
        if (ok) {
          showToast(`Loaded preset: ${preset.name}`, "info");
          return;
        }
      }
      engineRef.current.loadPreset(preset);
      syncFromLocal();
      showToast(`Loaded preset: ${preset.name}`, "info");
    },
    [backendConnected, syncFromLocal, showToast]
  );

  const updateConfig = useCallback(
    async (patch: SimConfigPatch) => {
      if (backendConnected) {
        const res = await sendBackendConfig(patch);
        if (res.ok) return true;
        if (!res.unreachable) {
          showToast(res.error || "Invalid configuration.", "error");
          return false;
        }
      }
      const res = engineRef.current.applyConfig(patch);
      if (!res.ok) {
        showToast(res.error || "Configuration conflict.", "error");
        return false;
      }
      syncFromLocal();
      return true;
    },
    [backendConnected, syncFromLocal, showToast]
  );

  const exportCase = useCallback(
    async (scenarioName: string, fileName?: string, description?: string) => {
      if (backendConnected) {
        try {
          const res = await fetch("/api/sim/export", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              scenario_name: scenarioName,
              file_name: fileName || undefined,
              description: description || undefined,
            }),
          });
          if (res.ok) {
            const snap: SnapshotV1 = await res.json();
            triggerSnapshotDownload(snap);
            showToast(`Saved ${snap.metadata.file_name}`, "info");
            return;
          }
        } catch {
          // fallback to local export
        }
      }
      const snap = engineRef.current.exportSnapshot(
        scenarioName,
        fileName,
        description
      );
      triggerSnapshotDownload(snap);
      showToast(`Saved ${snap.metadata.file_name}`, "info");
    },
    [backendConnected, showToast]
  );

  const importCase = useCallback(
    async (file: File, autoResume = false) => {
      try {
        const text = await file.text();
        const snapshot = JSON.parse(text) as SnapshotV1;

        if (backendConnected) {
          const res = await fetch("/api/sim/import", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ auto_resume: autoResume, snapshot }),
          });
          if (res.ok) {
            showToast(
              `Restored ${snapshot.metadata?.scenario_name || file.name} at step #${snapshot.simulation.step_index}`,
              "info"
            );
            return true;
          }
          const err = await res.json().catch(() => null);
          showToast(err?.error?.message || "Invalid snapshot file.", "error");
          return false;
        }

        const res = engineRef.current.importSnapshot(snapshot, autoResume);
        if (!res.ok) {
          showToast(res.error || "Invalid snapshot file.", "error");
          return false;
        }
        syncFromLocal();
        showToast(
          `Restored ${snapshot.metadata?.scenario_name || file.name} at step #${snapshot.simulation.step_index}`,
          "info"
        );
        return true;
      } catch {
        showToast("Could not parse JSON snapshot file.", "error");
        return false;
      }
    },
    [backendConnected, syncFromLocal, showToast]
  );

  const sendChatMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;

      const userMsg: ChatMessage = {
        id: `usr_${Date.now()}`,
        role: "user",
        content: trimmed,
        timestamp: new Date().toISOString(),
      };
      setChatMessages((prev) => [...prev, userMsg]);
      setChatLoading(true);

      if (backendConnected) {
        const res = await sendBackendChat(trimmed);
        if (res.ok && res.reply) {
          if (res.state_frame) {
            setFrame(res.state_frame);
            setConnectorLabels({
              producerLabel:
                res.state_frame.producer_connector_label || "wait(empty)",
              consumerLabel:
                res.state_frame.consumer_connector_label || "signal(empty)",
            });
          }
          setChatMessages((prev) => [
            ...prev,
            {
              id: `ai_${Date.now()}`,
              role: "assistant",
              content: res.reply!,
              tool_calls: res.tool_calls,
              timestamp: new Date().toISOString(),
              model: res.model || "qwen2.5:3b-instruct",
            },
          ]);
          setChatLoading(false);
          return;
        }
        showToast(
          res.error || "Local Ollama service is unavailable on port 11434.",
          "error"
        );
        setChatMessages((prev) => [
          ...prev,
          {
            id: `ai_err_${Date.now()}`,
            role: "assistant",
            content:
              res.error ||
              "Local Ollama service is unavailable. Make sure Ollama is running (`ollama serve`) with `qwen2.5:3b` pulled. Simulation controls continue working normally.",
            timestamp: new Date().toISOString(),
            model: "system",
          },
        ]);
        setChatLoading(false);
        return;
      }

      // Deterministic local simulation tutor fallback (standalone mode only)
      const aiMsg = runLocalTutorFallback(trimmed, engineRef.current);
      syncFromLocal();
      setChatMessages((prev) => [...prev, aiMsg]);
      setChatLoading(false);
    },
    [backendConnected, syncFromLocal]
  );

  return {
    frame,
    presets,
    backendConnected,
    wsConnected,
    connectorLabels,
    toast,
    setToast,
    control,
    loadPreset,
    updateConfig,
    exportCase,
    importCase,
    chatMessages,
    chatLoading,
    sendChatMessage,
  };
}
