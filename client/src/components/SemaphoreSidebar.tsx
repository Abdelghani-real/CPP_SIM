import { useState } from "react";
import { ChevronLeft, ChevronRight, Lock, Unlock } from "lucide-react";
import type { ProcessInfo, SemaphoresState, SimulationStatus } from "../types/simulation";

interface SemaphoreSidebarProps {
  status: SimulationStatus;
  semaphores: SemaphoresState;
  processes: ProcessInfo[];
  onChangeActorSpeed: (actorId: string, speed: number) => void;
}

const SPEED_STEPS = [0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4];

export function SemaphoreSidebar({
  status,
  semaphores,
  processes,
  onChangeActorSpeed,
}: SemaphoreSidebarProps) {
  const [collapsed, setCollapsed] = useState(false);

  const cycleActorSpeed = (actor: ProcessInfo) => {
    const idx = SPEED_STEPS.findIndex((s) => Math.abs(s - actor.speed) < 0.05);
    const next = SPEED_STEPS[(idx + 1) % SPEED_STEPS.length];
    onChangeActorSpeed(actor.id, next);
  };

  const getBadgeTone = (p: ProcessInfo): "green" | "yellow" | "slate" => {
    if (p.state === "running") return "green";
    if (p.state === "blocked" || p.state === "waiting") return "yellow";
    return "slate";
  };

  const getStateLabel = (p: ProcessInfo): string => {
    if (p.state === "running") return "RUNNING";
    if (p.state === "blocked") return "BLOCKED";
    if (p.state === "waiting") return "WAITING";
    return "READY";
  };

  return (
    <aside className={`sidebar-wrapper ${collapsed ? "collapsed" : ""}`}>
      <button
        type="button"
        className="sidebar-collapse-tab"
        onClick={() => setCollapsed((v) => !v)}
        aria-label={collapsed ? "Expand Semaphore Monitor" : "Collapse Semaphore Monitor"}
        title={collapsed ? "Expand Semaphore Monitor" : "Collapse Semaphore Monitor"}
      >
        {collapsed ? <ChevronRight size={14} /> : <ChevronLeft size={14} />}
      </button>

      <div className="sidebar-card">
        <div className="sidebar-section">
          <div className="sidebar-section-header">
            <div>
              <div className="eyebrow">Live State</div>
              <h2 className="section-heading">Semaphore Monitor</h2>
            </div>
            <div className="live-pill">
              <span className="live-dot" />
              <span>{status === "running" ? "LIVE" : "LIVE"}</span>
            </div>
          </div>

          <div className="sem-card">
            <div className="sem-card-top">
              <span>mutex</span>
              {semaphores.mutex.value === 1 ? <Unlock size={13} /> : <Lock size={13} />}
            </div>
            <div className="sem-value">{semaphores.mutex.value}</div>
            <div className="sem-sub">
              {semaphores.mutex.holder
                ? `LOCKED BY ${semaphores.mutex.holder}`
                : "UNLOCKED"}
            </div>
            {semaphores.mutex.wait_queue.length > 0 && (
              <div className="sem-queue-badge">
                Wait Q: [{semaphores.mutex.wait_queue.join(", ")}]
              </div>
            )}
          </div>

          <div className="sem-grid-2">
            <div className="sem-card">
              <div className="sem-card-top">
                <span>empty</span>
              </div>
              <div className="sem-value">{semaphores.empty.value}</div>
              <div className="sem-sub">Available Slots</div>
              {semaphores.empty.wait_queue.length > 0 && (
                <div className="sem-queue-badge">
                  Q: [{semaphores.empty.wait_queue.join(", ")}]
                </div>
              )}
            </div>

            <div className="sem-card">
              <div className="sem-card-top">
                <span>full</span>
              </div>
              <div className="sem-value">{semaphores.full.value}</div>
              <div className="sem-sub">Occupied Slots</div>
              {semaphores.full.wait_queue.length > 0 && (
                <div className="sem-queue-badge">
                  Q: [{semaphores.full.wait_queue.join(", ")}]
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Hand-drawn wavy horizontal separator */}
        <svg
          className="wavy-divider"
          viewBox="0 0 288 12"
          preserveAspectRatio="none"
          aria-hidden="true"
        >
          <path
            d="M0 6 Q 36 2, 72 6 T 144 6 T 216 6 T 288 6"
            fill="none"
            stroke="#9ca3af"
            strokeWidth="1.2"
          />
        </svg>

        <div className="sidebar-section" style={{ paddingBottom: 10 }}>
          <div className="processes-header">
            <span className="eyebrow">Scheduler Queue</span>
            <span className="eyebrow">{processes.length} Threads</span>
          </div>
          <h2 className="section-heading">Live processes</h2>
        </div>

        <div className="process-list">
          {processes.map((proc) => {
            const tone = getBadgeTone(proc);
            const displayName =
              proc.name ||
              `${proc.role === "producer" ? "Producer" : "Consumer"} ${proc.id.slice(1)}`;
            return (
              <div
                key={proc.id}
                className={`process-row state-${proc.state}`}
                title={proc.last_action}
              >
                <div className={`proc-id-box ${tone}`}>{proc.id}</div>
                <div className="proc-meta">
                  <div className="proc-name-line">
                    <span className="proc-name">{displayName}</span>
                    <span className={`proc-state-pill ${tone}`}>
                      {getStateLabel(proc)}
                    </span>
                  </div>
                  <div className="proc-op">{proc.current_op || "make_item()"}</div>
                </div>
                <button
                  type="button"
                  className="proc-speed-btn"
                  onClick={() => cycleActorSpeed(proc)}
                  title="Click to cycle per-actor speed (0.25x - 4x)"
                >
                  {proc.speed}×
                </button>
              </div>
            );
          })}
        </div>

        <div className="sidebar-legend">
          <span className="legend-item">
            <span className="legend-swatch green" /> Running
          </span>
          <span className="legend-item">
            <span className="legend-swatch yellow" /> Blocked
          </span>
          <span className="legend-item">
            <span className="legend-swatch ready" /> Ready
          </span>
        </div>
      </div>
    </aside>
  );
}
