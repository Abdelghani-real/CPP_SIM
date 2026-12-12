import { useState } from "react";
import { Pause, Play, SkipForward } from "lucide-react";
import type { PresetConfig, SimulationStatus } from "../types/simulation";

interface ControlDockProps {
  status: SimulationStatus;
  globalSpeed: number;
  producerCount: number;
  consumerCount: number;
  bufferCapacity: number;
  presets: PresetConfig[];
  onControl: (action: "play" | "pause" | "step") => void;
  onSpeedChange: (speed: number) => void;
  onSelectPreset: (preset: PresetConfig) => void;
  onChangeProducers: (next: number) => void;
  onChangeConsumers: (next: number) => void;
  onChangeBuffer: (next: number) => void;
}

export function ControlDock({
  status,
  globalSpeed,
  producerCount,
  consumerCount,
  bufferCapacity,
  presets,
  onControl,
  onSpeedChange,
  onSelectPreset,
  onChangeProducers,
  onChangeConsumers,
  onChangeBuffer,
}: ControlDockProps) {
  const [mixOpen, setMixOpen] = useState(false);

  return (
    <div className="bottom-dock">
      <div className="dock-playback">
        <button
          type="button"
          className="icon-btn"
          onClick={() => onControl("pause")}
          title="Pause simulation"
          aria-label="Pause"
          style={
            status === "paused"
              ? { borderColor: "var(--ink)" }
              : undefined
          }
        >
          <Pause size={16} />
        </button>
        <button
          type="button"
          className="icon-btn active"
          onClick={() => onControl("play")}
          title={status === "running" ? "Simulation running" : "Play simulation"}
          aria-label="Play"
          style={
            status === "running"
              ? { background: "var(--green)", borderColor: "var(--ink)", color: "#052e16" }
              : undefined
          }
        >
          <Play size={16} />
        </button>
        <button
          type="button"
          className="icon-btn"
          onClick={() => onControl("step")}
          title="Step forward 1 tick"
          aria-label="Step Forward"
        >
          <SkipForward size={16} />
        </button>
      </div>

      <div className="dock-divider" />

      <div className="speed-control">
        <div className="speed-labels">
          <span className="eyebrow">Global Speed</span>
          <span className="speed-val">{globalSpeed}×</span>
        </div>
        <input
          type="range"
          min={0.25}
          max={4}
          step={0.25}
          value={globalSpeed}
          onChange={(e) => onSpeedChange(parseFloat(e.target.value))}
          className="speed-slider"
          aria-label="Global speed multiplier"
        />
        <div className="mix-wrapper">
          <button
            type="button"
            className="mix-btn"
            onClick={() => setMixOpen((v) => !v)}
            title="Switch scenario preset"
          >
            MIX
          </button>
          {mixOpen && (
            <div className="popover-menu">
              <div
                className="eyebrow"
                style={{ padding: "4px 10px 6px", borderBottom: "1px solid #e5e7eb" }}
              >
                Quick Scenario Mix
              </div>
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className="preset-option"
                  onClick={() => {
                    setMixOpen(false);
                    onSelectPreset(preset);
                  }}
                >
                  <strong style={{ fontSize: 12 }}>{preset.name}</strong>
                  <span style={{ fontSize: 11, color: "#6b7280" }}>
                    {preset.description}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="dock-divider" />

      <div className="stepper-group">
        <div className="stepper-item">
          <span className="stepper-label">Producers</span>
          <div className="stepper-box">
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeProducers(Math.max(1, producerCount - 1))}
              aria-label="Remove producer"
            >
              −
            </button>
            <span className="stepper-count">{producerCount}</span>
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeProducers(Math.min(12, producerCount + 1))}
              aria-label="Add producer"
            >
              +
            </button>
          </div>
        </div>

        <div className="stepper-item">
          <span className="stepper-label">Consumers</span>
          <div className="stepper-box">
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeConsumers(Math.max(1, consumerCount - 1))}
              aria-label="Remove consumer"
            >
              −
            </button>
            <span className="stepper-count">{consumerCount}</span>
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeConsumers(Math.min(12, consumerCount + 1))}
              aria-label="Add consumer"
            >
              +
            </button>
          </div>
        </div>

        <div className="stepper-item">
          <span className="stepper-label">Buffer</span>
          <div className="stepper-box">
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeBuffer(Math.max(1, bufferCapacity - 1))}
              aria-label="Decrease buffer capacity"
            >
              −
            </button>
            <span className="stepper-count">{bufferCapacity}</span>
            <button
              type="button"
              className="stepper-btn"
              onClick={() => onChangeBuffer(Math.min(20, bufferCapacity + 1))}
              aria-label="Increase buffer capacity"
            >
              +
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
