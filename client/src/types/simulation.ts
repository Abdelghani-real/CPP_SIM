export type ProcessRole = "producer" | "consumer";

export type ProcessState =
  | "running"
  | "waiting"
  | "blocked"
  | "idle"
  | "completed";

export type UiColor = "green" | "yellow" | "gray";

export type SemaphoreName = "mutex" | "empty" | "full";

export type ActorPhase =
  | "WAIT_EMPTY"
  | "WAIT_FULL"
  | "WAIT_MUTEX"
  | "PRODUCE_CRITICAL"
  | "CONSUME_CRITICAL"
  | "SIGNAL_MUTEX"
  | "SIGNAL_FULL"
  | "SIGNAL_EMPTY"
  | "IDLE";

export type SimulationStatus = "running" | "paused" | "idle";

export interface BufferItem {
  id: string;
  produced_by: string;
  created_step: number;
}

export interface BufferSlot {
  index: number;
  item: BufferItem | null;
}

export interface BufferState {
  capacity: number;
  occupancy: number;
  in_ptr: number;
  out_ptr: number;
  slots: BufferSlot[];
}

export interface SemaphoreInfo {
  value: number;
  holder: string | null;
  wait_queue: string[];
}

export interface SemaphoresState {
  mutex: SemaphoreInfo;
  empty: SemaphoreInfo;
  full: SemaphoreInfo;
}

export interface ProcessInfo {
  id: string;
  name?: string;
  role: ProcessRole;
  state: ProcessState;
  ui_color: UiColor;
  phase: ActorPhase;
  blocked_on: SemaphoreName | null;
  speed: number;
  tick_accumulator?: number;
  items_processed: number;
  last_action: string;
  current_op?: string;
}

export interface EventLogEntry {
  step: number;
  actor: string;
  event: string;
  detail: string;
}

export interface MetricsState {
  total_produced: number;
  total_consumed: number;
  mutex_acquisitions: number;
  block_events: number;
}

export interface SimulationStateFrame {
  type: "state_frame";
  timestamp: string;
  status: SimulationStatus;
  step_index: number;
  global_speed: number;
  next_item_seq?: number;
  scenario_file_name?: string;
  producer_connector_label?: string;
  consumer_connector_label?: string;
  buffer: BufferState;
  semaphores: SemaphoresState;
  processes: ProcessInfo[];
  event_log: EventLogEntry[];
  metrics: MetricsState;
}

export interface PresetConfig {
  id: number;
  slug: string;
  name: string;
  file_name: string;
  description: string;
  producer_count: number;
  consumer_count: number;
  buffer_capacity: number;
  default_producer_speed: number;
  default_consumer_speed: number;
  is_default: boolean;
}

export interface SnapshotV1 {
  schema_version: "1.0";
  metadata: {
    scenario_id: string;
    preset_id: number | null;
    scenario_name: string;
    file_name: string;
    description: string | null;
    saved_at: string;
  };
  simulation: {
    status: SimulationStatus;
    step_index: number;
    global_speed: number;
    next_item_seq: number;
    buffer: {
      capacity: number;
      in_ptr: number;
      out_ptr: number;
      slots: BufferSlot[];
    };
    semaphores: SemaphoresState;
    processes: Array<{
      id: string;
      role: ProcessRole;
      state: ProcessState;
      ui_color: UiColor;
      phase: ActorPhase;
      blocked_on: SemaphoreName | null;
      speed: number;
      tick_accumulator: number;
      items_processed: number;
    }>;
    metrics: MetricsState;
  };
}

export interface ToolCallRecord {
  tool: string;
  arguments: Record<string, unknown>;
  status: "success" | "error";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_calls?: ToolCallRecord[];
  timestamp: string;
  model?: string;
}

export interface SimConfigPatch {
  producer_count?: number;
  consumer_count?: number;
  buffer_capacity?: number;
  global_speed?: number;
  producer_speed?: number;
  consumer_speed?: number;
  actor_speeds?: Record<string, number>;
}
