import type {
  ActorPhase,
  BufferSlot,
  EventLogEntry,
  MetricsState,
  PresetConfig,
  ProcessInfo,
  ProcessRole,
  ProcessState,
  SemaphoreInfo,
  SemaphoreName,
  SemaphoresState,
  SimConfigPatch,
  SimulationStateFrame,
  SimulationStatus,
  SnapshotV1,
  UiColor,
} from "../types/simulation";
import { DEFAULT_PRESETS } from "./presets";

function stateToUiColor(state: ProcessState): UiColor {
  if (state === "running") return "green";
  if (state === "waiting" || state === "blocked") return "yellow";
  return "gray";
}

function getOperationLabel(
  actor: Pick<ProcessInfo, "role" | "phase" | "state">,
  inPtr: number,
  outPtr: number
): string {
  switch (actor.phase) {
    case "WAIT_EMPTY":
      return actor.state === "blocked" ? "wait(empty) [blocked]" : "wait(empty)";
    case "WAIT_FULL":
      return actor.state === "blocked" ? "wait(full) [blocked]" : "wait(full)";
    case "WAIT_MUTEX":
      return actor.state === "blocked" ? "wait(mutex) [blocked]" : "wait(mutex)";
    case "PRODUCE_CRITICAL":
      return `write(buf[${inPtr}])`;
    case "CONSUME_CRITICAL":
      return `read(buf[${outPtr}])`;
    case "SIGNAL_MUTEX":
      return "signal(mutex)";
    case "SIGNAL_FULL":
      return "signal(full)";
    case "SIGNAL_EMPTY":
      return "signal(empty)";
    case "IDLE":
    default:
      return actor.role === "producer" ? "make_item()" : "process_item()";
  }
}

export class LocalSimulationEngine {
  public status: SimulationStatus = "paused";
  public stepIndex = 0;
  public globalSpeed = 1.0;
  public nextItemSeq = 12;
  public activeFileName = "Default_Bounded_Buffer.json";
  public activePresetId: number | null = 1;

  public capacity = 6;
  public inPtr = 0;
  public outPtr = 0;
  public slots: BufferSlot[] = [];

  public semaphores: SemaphoresState = {
    mutex: { value: 1, holder: null, wait_queue: [] },
    empty: { value: 6, holder: null, wait_queue: [] },
    full: { value: 0, holder: null, wait_queue: [] },
  };

  public processes: ProcessInfo[] = [];
  public eventLog: EventLogEntry[] = [];
  public metrics: MetricsState = {
    total_produced: 0,
    total_consumed: 0,
    mutex_acquisitions: 0,
    block_events: 0,
  };

  private lastProducerOp = "wait(empty)";
  private lastConsumerOp = "signal(empty)";

  constructor(initialPreset: PresetConfig = DEFAULT_PRESETS[0]) {
    this.loadPreset(initialPreset);
    // Seed a rich initial state on first launch matching the notebook preview (3 items in 6-slot buffer)
    this.seedInitialPreviewState();
  }

  private seedInitialPreviewState(): void {
    this.capacity = 6;
    this.slots = [
      { index: 0, item: { id: "ITEM-12", produced_by: "P2", created_step: 35 } },
      { index: 1, item: { id: "ITEM-13", produced_by: "P1", created_step: 38 } },
      { index: 2, item: { id: "ITEM-14", produced_by: "P1", created_step: 41 } },
      { index: 3, item: null },
      { index: 4, item: null },
      { index: 5, item: null },
    ];
    this.inPtr = 3;
    this.outPtr = 0;
    this.nextItemSeq = 15;
    this.stepIndex = 42;
    this.status = "paused";
    this.semaphores = {
      mutex: { value: 1, holder: null, wait_queue: [] },
      empty: { value: 3, holder: null, wait_queue: [] },
      full: { value: 3, holder: null, wait_queue: [] },
    };
    this.processes = [
      {
        id: "P1",
        name: "Producer 1",
        role: "producer",
        state: "idle",
        ui_color: "gray",
        phase: "IDLE",
        blocked_on: null,
        speed: 1.0,
        tick_accumulator: 0,
        items_processed: 8,
        last_action: "Produced ITEM-14; ready for next cycle",
        current_op: "make_item()",
      },
      {
        id: "P2",
        name: "Producer 2",
        role: "producer",
        state: "idle",
        ui_color: "gray",
        phase: "IDLE",
        blocked_on: null,
        speed: 1.0,
        tick_accumulator: 0,
        items_processed: 6,
        last_action: "Produced ITEM-12; ready for next cycle",
        current_op: "make_item()",
      },
      {
        id: "C1",
        name: "Consumer 1",
        role: "consumer",
        state: "idle",
        ui_color: "gray",
        phase: "IDLE",
        blocked_on: null,
        speed: 1.0,
        tick_accumulator: 0,
        items_processed: 5,
        last_action: "Ready to wait on full slots",
        current_op: "process_item()",
      },
      {
        id: "C2",
        name: "Consumer 2",
        role: "consumer",
        state: "running",
        ui_color: "green",
        phase: "CONSUME_CRITICAL",
        blocked_on: null,
        speed: 1.0,
        tick_accumulator: 0,
        items_processed: 6,
        last_action: "Reading buffer slot 0",
        current_op: "read(buf[0])",
      },
    ];
    // C2 is inside critical section reading buf[0] or preparing next read; keep mutex=1 cleanly as shown in screenshot
    // Wait: let's keep invariants consistent when stepping! If C2 is at WAIT_FULL or IDLE on step 42, stepping works seamlessly.
    // Let's set C2 phase to WAIT_FULL with state running and current_op "read(buf[0])" or handle CONSUME_CRITICAL cleanly:
    this.processes[3].phase = "WAIT_FULL";
    this.processes[3].state = "running";
    this.processes[3].ui_color = "green";
    this.processes[3].current_op = "read(buf[0])";

    this.metrics = {
      total_produced: 14,
      total_consumed: 11,
      mutex_acquisitions: 25,
      block_events: 2,
    };
    this.eventLog = [
      {
        step: 42,
        actor: "C2",
        event: "READY_CONSUME",
        detail: "C2 scheduled to read ITEM-12 from buf[0] (mutex = 1, empty = 3, full = 3).",
      },
    ];
    this.lastProducerOp = "wait(empty)";
    this.lastConsumerOp = "signal(empty)";
  }

  public loadPreset(preset: PresetConfig): void {
    this.activePresetId = preset.id;
    this.activeFileName = preset.file_name;
    this.capacity = preset.buffer_capacity;
    this.globalSpeed = 1.0;
    this.resetInternal(
      preset.producer_count,
      preset.consumer_count,
      preset.default_producer_speed,
      preset.default_consumer_speed
    );
  }

  public reset(): void {
    const producers = this.processes.filter((p) => p.role === "producer");
    const consumers = this.processes.filter((p) => p.role === "consumer");
    const prodSpeed = producers[0]?.speed ?? 1.0;
    const consSpeed = consumers[0]?.speed ?? 1.0;
    this.resetInternal(producers.length || 2, consumers.length || 2, prodSpeed, consSpeed);
  }

  private resetInternal(
    producerCount: number,
    consumerCount: number,
    producerSpeed: number,
    consumerSpeed: number
  ): void {
    this.status = "paused";
    this.stepIndex = 0;
    this.nextItemSeq = 1;
    this.inPtr = 0;
    this.outPtr = 0;
    this.slots = Array.from({ length: this.capacity }, (_, i) => ({
      index: i,
      item: null,
    }));
    this.semaphores = {
      mutex: { value: 1, holder: null, wait_queue: [] },
      empty: { value: this.capacity, holder: null, wait_queue: [] },
      full: { value: 0, holder: null, wait_queue: [] },
    };
    this.processes = [];
    for (let i = 1; i <= producerCount; i++) {
      this.processes.push(this.createActor(`P${i}`, "producer", producerSpeed));
    }
    for (let i = 1; i <= consumerCount; i++) {
      this.processes.push(this.createActor(`C${i}`, "consumer", consumerSpeed));
    }
    this.metrics = {
      total_produced: 0,
      total_consumed: 0,
      mutex_acquisitions: 0,
      block_events: 0,
    };
    this.eventLog = [
      {
        step: 0,
        actor: "SYSTEM",
        event: "RESET",
        detail: `Initialized ${producerCount} producers, ${consumerCount} consumers, capacity ${this.capacity}.`,
      },
    ];
    this.lastProducerOp = "wait(empty)";
    this.lastConsumerOp = "wait(full)";
  }

  private createActor(id: string, role: ProcessRole, speed: number): ProcessInfo {
    const num = id.slice(1);
    return {
      id,
      name: `${role === "producer" ? "Producer" : "Consumer"} ${num}`,
      role,
      state: "idle",
      ui_color: "gray",
      phase: "IDLE",
      blocked_on: null,
      speed,
      tick_accumulator: 0,
      items_processed: 0,
      last_action: "Ready for next cycle",
      current_op: role === "producer" ? "make_item()" : "process_item()",
    };
  }

  public control(action: "play" | "pause" | "step" | "reset"): void {
    if (action === "play") {
      this.status = "running";
    } else if (action === "pause") {
      this.status = "paused";
    } else if (action === "step") {
      this.status = "paused";
      this.stepTick();
    } else if (action === "reset") {
      this.reset();
    }
  }

  public getOccupancy(): number {
    return this.slots.filter((s) => s.item !== null).length;
  }

  public applyConfig(patch: SimConfigPatch): { ok: boolean; error?: string } {
    if (patch.buffer_capacity !== undefined) {
      const newCap = Math.max(1, Math.min(20, Math.round(patch.buffer_capacity)));
      const occ = this.getOccupancy();
      if (newCap < occ) {
        return {
          ok: false,
          error: `Buffer capacity (${newCap}) cannot be reduced below current occupancy (${occ} items).`,
        };
      }
      const delta = newCap - this.capacity;
      if (delta !== 0) {
        if (delta > 0) {
          for (let i = this.capacity; i < newCap; i++) {
            this.slots.push({ index: i, item: null });
          }
          // Wake waiting producers if empty increases while producers blocked
          this.semaphores.empty.value += delta;
          while (
            this.semaphores.empty.value > 0 &&
            this.semaphores.empty.wait_queue.length > 0
          ) {
            this.semaphores.empty.value -= 1;
            const wokeId = this.semaphores.empty.wait_queue.shift()!;
            const woke = this.processes.find((p) => p.id === wokeId);
            if (woke) {
              woke.blocked_on = null;
              woke.phase = this.nextPhase(woke.role, woke.phase);
              woke.state = "waiting";
              woke.ui_color = stateToUiColor(woke.state);
              woke.last_action = "Woken from empty queue after buffer resize";
              woke.current_op = getOperationLabel(woke, this.inPtr, this.outPtr);
            }
          }
        } else {
          // Shrink by compacting occupied items into [0..occ-1] safely
          if (this.semaphores.empty.value + delta < 0) {
            return {
              ok: false,
              error: `Cannot shrink buffer to ${newCap}: ${occ} items occupy slots or are mid-flight.`,
            };
          }
          const activeItems = this.slots.map((s) => s.item).filter((x) => x !== null);
          this.slots = Array.from({ length: newCap }, (_, i) => ({
            index: i,
            item: activeItems[i] ?? null,
          }));
          this.outPtr = 0;
          this.inPtr = activeItems.length % newCap;
          this.semaphores.empty.value += delta;
        }
        this.capacity = newCap;
      }
    }

    if (patch.producer_count !== undefined) {
      const target = Math.max(1, Math.min(12, Math.round(patch.producer_count)));
      const res = this.resizeRole("producer", target);
      if (!res.ok) return res;
    }

    if (patch.consumer_count !== undefined) {
      const target = Math.max(1, Math.min(12, Math.round(patch.consumer_count)));
      const res = this.resizeRole("consumer", target);
      if (!res.ok) return res;
    }

    if (patch.global_speed !== undefined) {
      this.globalSpeed = Math.max(0.25, Math.min(4.0, patch.global_speed));
    }

    if (patch.producer_speed !== undefined) {
      const spd = Math.max(0.25, Math.min(4.0, patch.producer_speed));
      for (const p of this.processes) {
        if (p.role === "producer") p.speed = spd;
      }
    }

    if (patch.consumer_speed !== undefined) {
      const spd = Math.max(0.25, Math.min(4.0, patch.consumer_speed));
      for (const p of this.processes) {
        if (p.role === "consumer") p.speed = spd;
      }
    }

    if (patch.actor_speeds) {
      for (const [id, rawSpeed] of Object.entries(patch.actor_speeds)) {
        const actor = this.processes.find((p) => p.id === id);
        if (!actor) {
          return { ok: false, error: `Actor '${id}' not found.` };
        }
        actor.speed = Math.max(0.25, Math.min(4.0, rawSpeed));
      }
    }

    return { ok: true };
  }

  private resizeRole(role: ProcessRole, targetCount: number): { ok: boolean; error?: string } {
    const existing = this.processes.filter((p) => p.role === role);
    if (targetCount > existing.length) {
      const prefix = role === "producer" ? "P" : "C";
      const usedNums = new Set(existing.map((p) => Number(p.id.slice(1))));
      const defaultSpd = existing[0]?.speed ?? 1.0;
      let n = 1;
      for (let added = existing.length; added < targetCount; added++) {
        while (usedNums.has(n)) n++;
        usedNums.add(n);
        this.processes.push(this.createActor(`${prefix}${n}`, role, defaultSpd));
      }
      return { ok: true };
    }

    if (targetCount < existing.length) {
      let toRemove = existing.length - targetCount;
      // Prefer idle -> waiting -> blocked -> running (never remove mutex holder)
      const priorityOrder: ProcessState[] = ["idle", "completed", "waiting", "blocked", "running"];
      for (const st of priorityOrder) {
        if (toRemove <= 0) break;
        const candidates = this.processes
          .filter(
            (p) =>
              p.role === role &&
              p.state === st &&
              this.semaphores.mutex.holder !== p.id
          )
          .reverse();
        for (const cand of candidates) {
          if (toRemove <= 0) break;
          this.removeActorById(cand.id);
          toRemove--;
        }
      }
      if (toRemove > 0) {
        return {
          ok: false,
          error: `Cannot remove ${role} while it holds the critical section mutex.`,
        };
      }
    }
    return { ok: true };
  }

  private removeActorById(actorId: string): void {
    this.processes = this.processes.filter((p) => p.id !== actorId);
    for (const semKey of ["mutex", "empty", "full"] as SemaphoreName[]) {
      this.semaphores[semKey].wait_queue = this.semaphores[semKey].wait_queue.filter(
        (id) => id !== actorId
      );
    }
  }

  public stepTick(): void {
    this.stepIndex += 1;
    let anyActed = false;

    for (const actor of this.processes) {
      if (actor.state === "blocked") {
        actor.current_op = getOperationLabel(actor, this.inPtr, this.outPtr);
        continue;
      }

      actor.tick_accumulator = (actor.tick_accumulator ?? 0) + actor.speed * this.globalSpeed;
      if (actor.tick_accumulator >= 1.0) {
        actor.tick_accumulator -= 1.0;
        this.advanceActorPhase(actor);
        anyActed = true;
      }
    }

    // Ensure at least one eligible non-blocked actor advances on a manual step if all accumulators were < 1
    if (!anyActed) {
      const eligible = this.processes.find((p) => p.state !== "blocked");
      if (eligible) {
        eligible.tick_accumulator = 0;
        this.advanceActorPhase(eligible);
      }
    }
  }

  private nextPhase(role: ProcessRole, current: ActorPhase): ActorPhase {
    if (role === "producer") {
      const cycle: Record<ActorPhase, ActorPhase> = {
        IDLE: "WAIT_EMPTY",
        WAIT_EMPTY: "WAIT_MUTEX",
        WAIT_MUTEX: "PRODUCE_CRITICAL",
        PRODUCE_CRITICAL: "SIGNAL_MUTEX",
        SIGNAL_MUTEX: "SIGNAL_FULL",
        SIGNAL_FULL: "IDLE",
        WAIT_FULL: "WAIT_EMPTY",
        CONSUME_CRITICAL: "IDLE",
        SIGNAL_EMPTY: "IDLE",
      };
      return cycle[current] ?? "WAIT_EMPTY";
    } else {
      const cycle: Record<ActorPhase, ActorPhase> = {
        IDLE: "WAIT_FULL",
        WAIT_FULL: "WAIT_MUTEX",
        WAIT_MUTEX: "CONSUME_CRITICAL",
        CONSUME_CRITICAL: "SIGNAL_MUTEX",
        SIGNAL_MUTEX: "SIGNAL_EMPTY",
        SIGNAL_EMPTY: "IDLE",
        WAIT_EMPTY: "WAIT_FULL",
        PRODUCE_CRITICAL: "IDLE",
        SIGNAL_FULL: "IDLE",
      };
      return cycle[current] ?? "WAIT_FULL";
    }
  }

  private advanceActorPhase(actor: ProcessInfo): void {
    switch (actor.phase) {
      case "IDLE": {
        actor.phase = this.nextPhase(actor.role, "IDLE");
        actor.state = "running";
        actor.ui_color = "green";
        actor.last_action =
          actor.role === "producer"
            ? "Prepared new item; entering wait(empty)"
            : "Ready to request full slot; entering wait(full)";
        break;
      }
      case "WAIT_EMPTY": {
        this.waitSemaphore("empty", this.semaphores.empty, actor);
        this.lastProducerOp = "wait(empty)";
        break;
      }
      case "WAIT_FULL": {
        this.waitSemaphore("full", this.semaphores.full, actor);
        this.lastConsumerOp = "wait(full)";
        break;
      }
      case "WAIT_MUTEX": {
        this.waitSemaphore("mutex", this.semaphores.mutex, actor);
        if (actor.state === "running") {
          this.metrics.mutex_acquisitions += 1;
        }
        break;
      }
      case "PRODUCE_CRITICAL": {
        const itemId = `ITEM-${this.nextItemSeq}`;
        this.nextItemSeq += 1;
        const slotIdx = this.inPtr;
        this.slots[slotIdx] = {
          index: slotIdx,
          item: {
            id: itemId,
            produced_by: actor.id,
            created_step: this.stepIndex,
          },
        };
        this.inPtr = (this.inPtr + 1) % this.capacity;
        actor.items_processed += 1;
        this.metrics.total_produced += 1;
        actor.phase = "SIGNAL_MUTEX";
        actor.state = "running";
        actor.ui_color = "green";
        actor.last_action = `Wrote ${itemId} into buf[${slotIdx}]`;
        this.pushEvent(actor.id, "PRODUCE_CRITICAL", `${actor.id} wrote ${itemId} at slot [${slotIdx}].`);
        break;
      }
      case "CONSUME_CRITICAL": {
        const slotIdx = this.outPtr;
        const consumedItem = this.slots[slotIdx]?.item;
        const itemId = consumedItem ? consumedItem.id : `ITEM-${this.nextItemSeq}`;
        this.slots[slotIdx] = { index: slotIdx, item: null };
        this.outPtr = (this.outPtr + 1) % this.capacity;
        actor.items_processed += 1;
        this.metrics.total_consumed += 1;
        actor.phase = "SIGNAL_MUTEX";
        actor.state = "running";
        actor.ui_color = "green";
        actor.last_action = `Read ${itemId} from buf[${slotIdx}]`;
        this.pushEvent(actor.id, "CONSUME_CRITICAL", `${actor.id} consumed ${itemId} from slot [${slotIdx}].`);
        break;
      }
      case "SIGNAL_MUTEX": {
        this.signalSemaphore("mutex", this.semaphores.mutex, actor);
        break;
      }
      case "SIGNAL_FULL": {
        this.signalSemaphore("full", this.semaphores.full, actor);
        this.lastProducerOp = "signal(full)";
        break;
      }
      case "SIGNAL_EMPTY": {
        this.signalSemaphore("empty", this.semaphores.empty, actor);
        this.lastConsumerOp = "signal(empty)";
        break;
      }
    }

    actor.ui_color = stateToUiColor(actor.state);
    actor.current_op = getOperationLabel(actor, this.inPtr, this.outPtr);
  }

  private waitSemaphore(semName: SemaphoreName, sem: SemaphoreInfo, actor: ProcessInfo): void {
    if (sem.value > 0) {
      sem.value -= 1;
      if (semName === "mutex") {
        sem.holder = actor.id;
      }
      actor.blocked_on = null;
      actor.phase = this.nextPhase(actor.role, actor.phase);
      actor.state = "running";
      actor.ui_color = "green";
      actor.last_action = `Acquired ${semName} (${sem.value + 1} -> ${sem.value})`;
      this.pushEvent(
        actor.id,
        `WAIT_${semName.toUpperCase()}`,
        `${actor.id} acquired ${semName} (${sem.value + 1} -> ${sem.value}).`
      );
    } else {
      sem.wait_queue.push(actor.id);
      actor.blocked_on = semName;
      actor.state = "blocked";
      actor.ui_color = "yellow";
      this.metrics.block_events += 1;
      actor.last_action = `wait(${semName}) -> blocked (${semName} == 0)`;
      this.pushEvent(
        actor.id,
        "BLOCKED",
        `${actor.id} called wait(${semName}) -> blocked (${semName} == 0).`
      );
    }
  }

  private signalSemaphore(semName: SemaphoreName, sem: SemaphoreInfo, actor: ProcessInfo): void {
    if (semName === "mutex") {
      sem.holder = null;
    }

    if (sem.wait_queue.length > 0) {
      const nextActorId = sem.wait_queue.shift()!;
      const nextActor = this.processes.find((p) => p.id === nextActorId);
      if (nextActor) {
        nextActor.blocked_on = null;
        if (semName === "mutex") {
          sem.holder = nextActor.id;
          this.metrics.mutex_acquisitions += 1;
        }
        nextActor.phase = this.nextPhase(nextActor.role, nextActor.phase);
        nextActor.state = "waiting";
        nextActor.ui_color = "yellow";
        nextActor.last_action = `Woken from ${semName} queue; ready for next tick`;
        nextActor.current_op = getOperationLabel(nextActor, this.inPtr, this.outPtr);
        this.pushEvent(
          actor.id,
          `SIGNAL_${semName.toUpperCase()}`,
          `${actor.id} signaled ${semName}, woke ${nextActor.id} from FIFO queue.`
        );
      }
    } else {
      sem.value += 1;
      this.pushEvent(
        actor.id,
        `SIGNAL_${semName.toUpperCase()}`,
        `${actor.id} signaled ${semName} (${sem.value - 1} -> ${sem.value}).`
      );
    }

    const nextActorPhase = this.nextPhase(actor.role, actor.phase);
    actor.phase = nextActorPhase;
    if (nextActorPhase === "IDLE") {
      actor.state = "idle";
      actor.ui_color = "gray";
      actor.last_action = "Completed cycle; resting in IDLE";
    } else {
      actor.state = "running";
      actor.ui_color = "green";
      actor.last_action = `Released ${semName}; proceeding to ${nextActorPhase}`;
    }
  }

  private pushEvent(actor: string, event: string, detail: string): void {
    this.eventLog.unshift({
      step: this.stepIndex,
      actor,
      event,
      detail,
    });
    if (this.eventLog.length > 25) {
      this.eventLog.length = 25;
    }
  }

  public getConnectorLabels(): { producerLabel: string; consumerLabel: string } {
    return {
      producerLabel: this.lastProducerOp,
      consumerLabel: this.lastConsumerOp,
    };
  }

  public toFrame(): SimulationStateFrame {
    return {
      type: "state_frame",
      timestamp: new Date().toISOString(),
      status: this.status,
      step_index: this.stepIndex,
      global_speed: this.globalSpeed,
      next_item_seq: this.nextItemSeq,
      scenario_file_name: this.activeFileName,
      buffer: {
        capacity: this.capacity,
        occupancy: this.getOccupancy(),
        in_ptr: this.inPtr,
        out_ptr: this.outPtr,
        slots: this.slots.map((s) => ({
          index: s.index,
          item: s.item ? { ...s.item } : null,
        })),
      },
      semaphores: {
        mutex: { ...this.semaphores.mutex, wait_queue: [...this.semaphores.mutex.wait_queue] },
        empty: { ...this.semaphores.empty, wait_queue: [...this.semaphores.empty.wait_queue] },
        full: { ...this.semaphores.full, wait_queue: [...this.semaphores.full.wait_queue] },
      },
      processes: this.processes.map((p) => ({
        ...p,
        current_op: p.current_op ?? getOperationLabel(p, this.inPtr, this.outPtr),
      })),
      event_log: [...this.eventLog],
      metrics: { ...this.metrics },
    };
  }

  public exportSnapshot(
    scenarioName: string,
    fileName?: string,
    description?: string
  ): SnapshotV1 {
    const cleanFileName = (fileName?.trim() || `${scenarioName.trim().replace(/\s+/g, "_")}.json`).replace(
      /(\.json)?$/i,
      ".json"
    );
    const idSuffix = Math.random().toString(16).slice(2, 10);
    return {
      schema_version: "1.0",
      metadata: {
        scenario_id: `scn_${idSuffix}`,
        preset_id: this.activePresetId,
        scenario_name: scenarioName.trim() || "Saved Scenario",
        file_name: cleanFileName,
        description: description?.trim() || null,
        saved_at: new Date().toISOString(),
      },
      simulation: {
        status: "paused",
        step_index: this.stepIndex,
        global_speed: this.globalSpeed,
        next_item_seq: this.nextItemSeq,
        buffer: {
          capacity: this.capacity,
          in_ptr: this.inPtr,
          out_ptr: this.outPtr,
          slots: this.slots.map((s) => ({
            index: s.index,
            item: s.item ? { ...s.item } : null,
          })),
        },
        semaphores: {
          mutex: { ...this.semaphores.mutex, wait_queue: [...this.semaphores.mutex.wait_queue] },
          empty: { ...this.semaphores.empty, wait_queue: [...this.semaphores.empty.wait_queue] },
          full: { ...this.semaphores.full, wait_queue: [...this.semaphores.full.wait_queue] },
        },
        processes: this.processes.map((p) => ({
          id: p.id,
          role: p.role,
          state: p.state,
          ui_color: p.ui_color,
          phase: p.phase,
          blocked_on: p.blocked_on,
          speed: p.speed,
          tick_accumulator: p.tick_accumulator ?? 0,
          items_processed: p.items_processed,
        })),
        metrics: { ...this.metrics },
      },
    };
  }

  public importSnapshot(snapshot: SnapshotV1, autoResume = false): { ok: boolean; error?: string } {
    if (!snapshot || snapshot.schema_version !== "1.0" || !snapshot.simulation) {
      return { ok: false, error: "Unsupported or invalid snapshot schema (expected v1.0)." };
    }
    const sim = snapshot.simulation;
    if (!sim.buffer || sim.buffer.capacity < 1 || sim.buffer.capacity > 20) {
      return { ok: false, error: "Invalid buffer capacity in snapshot (must be 1..20)." };
    }

    const processIds = new Set(sim.processes.map((p) => p.id));
    for (const semKey of ["mutex", "empty", "full"] as SemaphoreName[]) {
      for (const qId of sim.semaphores[semKey].wait_queue) {
        if (!processIds.has(qId)) {
          return {
            ok: false,
            error: `Snapshot invariant error: unknown process '${qId}' in ${semKey}.wait_queue.`,
          };
        }
      }
    }

    this.status = autoResume ? "running" : "paused";
    this.stepIndex = sim.step_index;
    this.globalSpeed = sim.global_speed;
    this.nextItemSeq = sim.next_item_seq;
    this.activeFileName = snapshot.metadata?.file_name || "Restored_Scenario.json";
    this.activePresetId = snapshot.metadata?.preset_id ?? null;

    this.capacity = sim.buffer.capacity;
    this.inPtr = sim.buffer.in_ptr;
    this.outPtr = sim.buffer.out_ptr;
    this.slots = sim.buffer.slots.map((s) => ({
      index: s.index,
      item: s.item ? { ...s.item } : null,
    }));
    this.semaphores = {
      mutex: { ...sim.semaphores.mutex, wait_queue: [...sim.semaphores.mutex.wait_queue] },
      empty: { ...sim.semaphores.empty, wait_queue: [...sim.semaphores.empty.wait_queue] },
      full: { ...sim.semaphores.full, wait_queue: [...sim.semaphores.full.wait_queue] },
    };
    this.processes = sim.processes.map((p) => ({
      ...p,
      name: `${p.role === "producer" ? "Producer" : "Consumer"} ${p.id.slice(1)}`,
      last_action: `Restored at step #${sim.step_index}`,
      current_op: getOperationLabel(p, this.inPtr, this.outPtr),
    }));
    this.metrics = { ...sim.metrics };
    this.pushEvent(
      "SYSTEM",
      "IMPORT_SNAPSHOT",
      `Restored "${snapshot.metadata?.scenario_name || this.activeFileName}" at step #${this.stepIndex}.`
    );
    return { ok: true };
  }
}
