import type {
  ChatMessage,
  PresetConfig,
  SimConfigPatch,
  SimulationStateFrame,
  SnapshotV1,
  ToolCallRecord,
} from "../types/simulation";
import { LocalSimulationEngine } from "../engine/localSimulator";
import { DEFAULT_PRESETS } from "../engine/presets";

export async function fetchPresets(): Promise<{
  presets: PresetConfig[];
  backendOnline: boolean;
}> {
  try {
    const res = await fetch("/api/presets", { signal: AbortSignal.timeout(1500) });
    if (!res.ok) throw new Error("Non-OK response");
    const data = await res.json();
    if (Array.isArray(data?.presets) && data.presets.length > 0) {
      return { presets: data.presets, backendOnline: true };
    }
  } catch {
    // Fallback to local presets when FastAPI backend is offline
  }
  return { presets: DEFAULT_PRESETS, backendOnline: false };
}

export async function sendBackendControl(
  action: "play" | "pause" | "step" | "reset" | "load_preset",
  presetId?: number
): Promise<boolean> {
  try {
    const res = await fetch("/api/sim/control", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, preset_id: presetId ?? null }),
      signal: AbortSignal.timeout(2000),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function sendBackendConfig(
  patch: SimConfigPatch
): Promise<{ ok: boolean; error?: string; unreachable?: boolean }> {
  try {
    const res = await fetch("/api/sim/config", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
      signal: AbortSignal.timeout(2000),
    });
    if (res.ok) return { ok: true };
    const body = await res.json().catch(() => null);
    return {
      ok: false,
      error: body?.error?.message || `Configuration rejected (${res.status}).`,
    };
  } catch {
    return { ok: false, unreachable: true };
  }
}

export async function sendBackendChat(
  message: string,
  sessionId = "default"
): Promise<{
  ok: boolean;
  reply?: string;
  tool_calls?: ToolCallRecord[];
  state_frame?: SimulationStateFrame;
  model?: string;
  unreachable?: boolean;
  error?: string;
}> {
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message }),
      signal: AbortSignal.timeout(180000),
    });
    if (res.ok) {
      const data = await res.json();
      return {
        ok: true,
        reply: data.reply,
        tool_calls: data.tool_calls_executed,
        state_frame: data.state_frame,
        model: data.model,
      };
    }
    const errBody = await res.json().catch(() => null);
    return {
      ok: false,
      error: errBody?.error?.message || `Chat service returned ${res.status}`,
    };
  } catch {
    return { ok: false, unreachable: true };
  }
}

const OS_REFUSAL_MESSAGE =
  "I can only answer Operating Systems (OS II) and Producer-Consumer simulation questions.";

const OS_OR_SIM_RE =
  /\b(os|os2|operating systems?|concurrency|concurrent|synchroniz\w*|producers?|consumers?|buffers?|bounded|slots?|semaphores?|mutex(?:es)?|locks?|deadlocks?|starvation|race conditions?|critical sections?|threads?|process(?:es)?|schedul\w*|virtual memory|paging|thrashing|interrupts?|syscalls?|kernels?|ipc|fifo|wait|signal|blocked|running|idle|step|pause|play|resume|reset|speed|preset|snapshot|state|explain|p\d+|c\d+|hi|hello|hey|help)\b/i;

export function runLocalTutorFallback(
  prompt: string,
  engine: LocalSimulationEngine
): ChatMessage {
  const lower = prompt.toLowerCase();
  if (!OS_OR_SIM_RE.test(lower)) {
    return {
      id: `msg_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`,
      role: "assistant",
      content: OS_REFUSAL_MESSAGE,
      timestamp: new Date().toISOString(),
      model: "os-tutor-guard",
    };
  }
  const toolCalls: ToolCallRecord[] = [];
  const actions: string[] = [];

  // Control commands
  if (/\bpause\b|\bstop\b/.test(lower)) {
    engine.control("pause");
    toolCalls.push({
      tool: "control_simulation",
      arguments: { action: "pause" },
      status: "success",
    });
    actions.push("paused the simulation");
  } else if (/\bplay\b|\bresume\b|\bstart\b/.test(lower)) {
    engine.control("play");
    toolCalls.push({
      tool: "control_simulation",
      arguments: { action: "play" },
      status: "success",
    });
    actions.push("resumed simulation playback");
  } else if (/\bstep\b/.test(lower)) {
    engine.control("step");
    toolCalls.push({
      tool: "control_simulation",
      arguments: { action: "step" },
      status: "success",
    });
    actions.push(`advanced 1 step to #${engine.stepIndex}`);
  } else if (/\breset\b/.test(lower)) {
    engine.control("reset");
    toolCalls.push({
      tool: "control_simulation",
      arguments: { action: "reset" },
      status: "success",
    });
    actions.push("reset the buffer and semaphores");
  }

  // Speed adjustments
  const speedMatch = lower.match(/(\d+(?:\.\d+)?)\s*x/);
  const explicitSpeed = speedMatch ? parseFloat(speedMatch[1]) : undefined;
  if (/slow\s*(?:down)?\s*producers?/.test(lower)) {
    const spd = explicitSpeed ?? 0.5;
    engine.applyConfig({ producer_speed: spd });
    toolCalls.push({
      tool: "set_speeds",
      arguments: { producer_speed: spd },
      status: "success",
    });
    actions.push(`set producer speed to ${spd}x`);
  } else if (/speed\s*up\s*producers?/.test(lower)) {
    const spd = explicitSpeed ?? 2.0;
    engine.applyConfig({ producer_speed: spd });
    toolCalls.push({
      tool: "set_speeds",
      arguments: { producer_speed: spd },
      status: "success",
    });
    actions.push(`set producer speed to ${spd}x`);
  }
  if (/slow\s*(?:down)?\s*consumers?/.test(lower)) {
    const spd = explicitSpeed ?? 0.5;
    engine.applyConfig({ consumer_speed: spd });
    toolCalls.push({
      tool: "set_speeds",
      arguments: { consumer_speed: spd },
      status: "success",
    });
    actions.push(`set consumer speed to ${spd}x`);
  } else if (/speed\s*up\s*consumers?/.test(lower)) {
    const spd = explicitSpeed ?? 2.0;
    engine.applyConfig({ consumer_speed: spd });
    toolCalls.push({
      tool: "set_speeds",
      arguments: { consumer_speed: spd },
      status: "success",
    });
    actions.push(`set consumer speed to ${spd}x`);
  }

  // Actor additions / removals
  const addProd = lower.match(/add\s+(\d+)\s+producers?/);
  const addCons = lower.match(/add\s+(\d+)\s+consumers?/);
  const remProd = lower.match(/(?:remove|delete)\s+(\d+)\s+producers?/);
  const remCons = lower.match(/(?:remove|delete)\s+(\d+)\s+consumers?/);

  const prodCount = engine.processes.filter((p) => p.role === "producer").length;
  const consCount = engine.processes.filter((p) => p.role === "consumer").length;

  if (addProd) {
    const delta = parseInt(addProd[1], 10);
    const res = engine.applyConfig({ producer_count: prodCount + delta });
    toolCalls.push({
      tool: "update_actors",
      arguments: { producers_delta: delta },
      status: res.ok ? "success" : "error",
    });
    actions.push(res.ok ? `added ${delta} producer(s)` : res.error || "could not add producer");
  }
  if (addCons) {
    const delta = parseInt(addCons[1], 10);
    const res = engine.applyConfig({ consumer_count: consCount + delta });
    toolCalls.push({
      tool: "update_actors",
      arguments: { consumers_delta: delta },
      status: res.ok ? "success" : "error",
    });
    actions.push(res.ok ? `added ${delta} consumer(s)` : res.error || "could not add consumer");
  }
  if (remProd) {
    const delta = parseInt(remProd[1], 10);
    const res = engine.applyConfig({ producer_count: Math.max(1, prodCount - delta) });
    toolCalls.push({
      tool: "update_actors",
      arguments: { producers_delta: -delta },
      status: res.ok ? "success" : "error",
    });
    actions.push(res.ok ? `removed ${delta} producer(s)` : res.error || "could not remove producer");
  }
  if (remCons) {
    const delta = parseInt(remCons[1], 10);
    const res = engine.applyConfig({ consumer_count: Math.max(1, consCount - delta) });
    toolCalls.push({
      tool: "update_actors",
      arguments: { consumers_delta: -delta },
      status: res.ok ? "success" : "error",
    });
    actions.push(res.ok ? `removed ${delta} consumer(s)` : res.error || "could not remove consumer");
  }

  // Buffer capacity change
  const bufMatch = lower.match(/buffer(?:\s+capacity|\s+size)?\s+(?:to\s+)?(\d+)/);
  if (bufMatch) {
    const cap = parseInt(bufMatch[1], 10);
    const res = engine.applyConfig({ buffer_capacity: cap });
    toolCalls.push({
      tool: "update_buffer_capacity",
      arguments: { capacity: cap },
      status: res.ok ? "success" : "error",
    });
    actions.push(res.ok ? `resized buffer capacity to ${cap}` : res.error || "could not resize buffer");
  }

  const frame: SimulationStateFrame = engine.toFrame();
  const blockedProcs = frame.processes.filter((p) => p.state === "blocked");
  const runningProcs = frame.processes.filter((p) => p.state === "running");

  let reply = "";
  if (actions.length > 0) {
    reply = `Done! I ${actions.join(", ")}. Currently at Step #${frame.step_index}: buffer occupancy is ${frame.buffer.occupancy}/${frame.buffer.capacity} (empty=${frame.semaphores.empty.value}, full=${frame.semaphores.full.value}, mutex=${frame.semaphores.mutex.value}).`;
  } else if (/deadlock|mutex|semaphore/.test(lower) && !/current|state|explain|why/.test(lower)) {
    reply =
      "In the Producer-Consumer pattern, deadlock is prevented by canonical lock ordering: producers always call wait(empty) before wait(mutex), and consumers call wait(full) before wait(mutex). Right now mutex=" +
      `${frame.semaphores.mutex.value}${frame.semaphores.mutex.holder ? ` (held by ${frame.semaphores.mutex.holder})` : " (unlocked)"}, empty=${frame.semaphores.empty.value}, full=${frame.semaphores.full.value}.`;
  } else {
    const blockedText =
      blockedProcs.length > 0
        ? `Blocked actors: ${blockedProcs
            .map((p) => `${p.id} waiting on ${p.blocked_on}`)
            .join(", ")}.`
        : "No actors are currently blocked on a semaphore queue.";
    const runningText =
      runningProcs.length > 0
        ? `Active running actor(s): ${runningProcs.map((p) => `${p.id} (${p.current_op})`).join(", ")}.`
        : "No actor is mid-instruction right now (simulation is paused/idle).";
    reply = `At Step #${frame.step_index}, the bounded buffer holds ${frame.buffer.occupancy}/${frame.buffer.capacity} items (head -> ${frame.buffer.out_ptr}, tail -> ${frame.buffer.in_ptr}). Semaphores: mutex=${frame.semaphores.mutex.value}, empty=${frame.semaphores.empty.value}, full=${frame.semaphores.full.value}. ${runningText} ${blockedText}`;
  }

  return {
    id: `msg_${Date.now()}_${Math.random().toString(16).slice(2, 6)}`,
    role: "assistant",
    content: reply,
    tool_calls: toolCalls.length > 0 ? toolCalls : undefined,
    timestamp: new Date().toISOString(),
    model: "local-sim-tutor (Ollama offline fallback)",
  };
}

export function triggerSnapshotDownload(snapshot: SnapshotV1): void {
  const blob = new Blob([JSON.stringify(snapshot, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = snapshot.metadata.file_name || "simulation_case.json";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
