import { Lock, Unlock } from "lucide-react";
import type {
  BufferState,
  ProcessInfo,
  SemaphoresState,
} from "../types/simulation";

interface SimulationStageProps {
  buffer: BufferState;
  semaphores: SemaphoresState;
  processes: ProcessInfo[];
  producerConnectorLabel: string;
  consumerConnectorLabel: string;
}

function ActorDiagramCard({ proc }: { proc: ProcessInfo }) {
  const tone =
    proc.state === "running"
      ? "green"
      : proc.state === "blocked" || proc.state === "waiting"
      ? "yellow"
      : "";

  return (
    <div className="actor-card" title={proc.last_action}>
      <div className={`actor-card-head ${tone}`}>
        <span className="actor-card-id">{proc.id}</span>
        <span className="actor-card-role">
          {proc.role === "producer" ? "PRODUCER" : "CONSUMER"}
        </span>
      </div>
      <div className="actor-card-body">
        <span className="op-dot" />
        <div style={{ minWidth: 0 }}>
          <div className="op-label">current operation</div>
          <div className="op-code">{proc.current_op || "idle"}</div>
        </div>
      </div>
    </div>
  );
}

export function SimulationStage({
  buffer,
  semaphores,
  processes,
  producerConnectorLabel,
  consumerConnectorLabel,
}: SimulationStageProps) {
  const producers = processes.filter((p) => p.role === "producer");
  const consumers = processes.filter((p) => p.role === "consumer");
  const occupancyPct =
    buffer.capacity > 0 ? Math.round((buffer.occupancy / buffer.capacity) * 100) : 0;

  return (
    <section className="stage-canvas">
      <div className="hand-note hand-note-top">wait → work → signal</div>

      <div className="stage-diagram">
        {/* Column 1: Producers */}
        <div className="actor-column">
          <div className="column-heading">
            <div className="step-circle">01</div>
            <div>
              <h2 className="col-title">Producers</h2>
              <div className="col-subtitle">generate data</div>
            </div>
          </div>
          <div className="actor-cards-stack">
            {producers.map((p) => (
              <ActorDiagramCard key={p.id} proc={p} />
            ))}
          </div>
        </div>

        {/* Left Arrow Connector */}
        <div className="connector-col" aria-hidden="true">
          <span className="connector-label">{producerConnectorLabel}</span>
          <svg width="64" height="16" viewBox="0 0 64 16">
            <line
              x1="2"
              y1="8"
              x2="20"
              y2="8"
              stroke="#141414"
              strokeWidth="1.5"
              strokeDasharray="3 3"
            />
            <line x1="22" y1="8" x2="58" y2="8" stroke="#141414" strokeWidth="1.5" />
            <polygon points="62,8 54,4 54,12" fill="#141414" />
          </svg>
        </div>

        {/* Column 2: Shared Memory Bounded Buffer */}
        <div className="buffer-column">
          <div className="buffer-box">
            <div className="buffer-header">
              <div>
                <div className="eyebrow">Shared Memory</div>
                <h2 className="buffer-title">Bounded Buffer</h2>
              </div>
              <div
                className={`mutex-pill ${
                  semaphores.mutex.value === 0 ? "locked" : ""
                }`}
              >
                {semaphores.mutex.value === 1 ? (
                  <Unlock size={13} />
                ) : (
                  <Lock size={13} />
                )}
                <span>mutex = {semaphores.mutex.value}</span>
              </div>
            </div>

            <div className="critical-divider">
              <span className="critical-divider-line" />
              <span className="critical-divider-text">critical section</span>
              <span className="critical-divider-line" />
            </div>

            <div
              className="buffer-slots-grid"
              style={{
                gridTemplateColumns: `repeat(${Math.min(
                  Math.max(buffer.slots.length, 1),
                  8
                )}, minmax(0, 1fr))`,
              }}
            >
              {buffer.slots.map((slot) => {
                const isOccupied = slot.item !== null;
                const itemNum = slot.item
                  ? slot.item.id.replace("ITEM-", "#")
                  : "";
                return (
                  <div
                    key={slot.index}
                    className={`buffer-slot ${isOccupied ? "occupied" : ""}`}
                  >
                    <span className="slot-index">[{slot.index}]</span>
                    {isOccupied && slot.item ? (
                      <div className={`item-sticky color-${slot.index % 6}`}>
                        <span className="item-label">ITEM</span>
                        <span className="item-num">{itemNum}</span>
                        <span className="item-author">
                          by {slot.item.produced_by}
                        </span>
                      </div>
                    ) : (
                      <span className="slot-empty-text">EMPTY</span>
                    )}
                  </div>
                );
              })}
            </div>

            <div className="buffer-footer-bar">
              <span>head → {buffer.out_ptr}</span>
              <div className="occupancy-track">
                <div
                  className="occupancy-fill"
                  style={{ width: `${occupancyPct}%` }}
                />
              </div>
              <span>tail → {buffer.in_ptr}</span>
            </div>
          </div>

          <div className="hand-note buffer-capacity-note">
            capacity = {buffer.capacity} / occupancy = {buffer.occupancy}
          </div>
        </div>

        {/* Right Arrow Connector */}
        <div className="connector-col" aria-hidden="true">
          <span className="connector-label">{consumerConnectorLabel}</span>
          <svg width="64" height="16" viewBox="0 0 64 16">
            <polygon points="2,8 10,4 10,12" fill="#141414" />
            <line x1="6" y1="8" x2="62" y2="8" stroke="#141414" strokeWidth="1.5" />
          </svg>
        </div>

        {/* Column 3: Consumers */}
        <div className="actor-column">
          <div className="column-heading">
            <div className="step-circle">03</div>
            <div>
              <h2 className="col-title">Consumers</h2>
              <div className="col-subtitle">process data</div>
            </div>
          </div>
          <div className="actor-cards-stack">
            {consumers.map((c) => (
              <ActorDiagramCard key={c.id} proc={c} />
            ))}
          </div>
        </div>
      </div>

      <div className="hand-note hand-note-bottom">bounded buffer / FIFO</div>
    </section>
  );
}
