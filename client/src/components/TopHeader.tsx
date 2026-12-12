import { useState } from "react";
import { Download, RotateCcw, Save } from "lucide-react";
import type { PresetConfig } from "../types/simulation";

interface TopHeaderProps {
  fileName: string;
  stepIndex: number;
  presets: PresetConfig[];
  onSelectPreset: (preset: PresetConfig) => void;
  onOpenSave: () => void;
  onOpenLoad: () => void;
  onReset: () => void;
}

export function TopHeader({
  fileName,
  stepIndex,
  presets,
  onSelectPreset,
  onOpenSave,
  onOpenLoad,
  onReset,
}: TopHeaderProps) {
  const [presetMenuOpen, setPresetMenuOpen] = useState(false);
  const formattedStep = `STEP #${String(stepIndex).padStart(3, "0")}`;

  return (
    <header className="top-header">
      <div className="header-left">
        <div className="os-badge">OS</div>
        <div className="header-title-group">
          <span className="header-eyebrow">Operating Systems II</span>
          <h1 className="header-title">Producer–Consumer Lab</h1>
        </div>

        <div className="header-divider" />

        <div style={{ position: "relative" }}>
          <button
            type="button"
            className="file-pill"
            onClick={() => setPresetMenuOpen((v) => !v)}
            title="Switch built-in scenario preset"
          >
            <span>{fileName}</span>
          </button>

          {presetMenuOpen && (
            <div className="popover-menu header-dropdown">
              <div
                className="eyebrow"
                style={{ padding: "4px 10px 6px", borderBottom: "1px solid #e5e7eb" }}
              >
                Scenario Presets
              </div>
              {presets.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  className="preset-option"
                  onClick={() => {
                    setPresetMenuOpen(false);
                    onSelectPreset(preset);
                  }}
                >
                  <strong style={{ fontSize: 12 }}>{preset.name}</strong>
                  <span style={{ fontSize: 11, color: "#6b7280" }}>
                    {preset.producer_count}P / {preset.consumer_count}C · Cap{" "}
                    {preset.buffer_capacity}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="step-badge">{formattedStep}</div>
      </div>

      <div className="header-actions">
        <button type="button" className="btn" onClick={onOpenSave}>
          <Save size={14} />
          <span>Save case</span>
        </button>
        <button type="button" className="btn" onClick={onOpenLoad}>
          <Download size={14} />
          <span>Load case</span>
        </button>
        <button type="button" className="btn btn-dark" onClick={onReset}>
          <RotateCcw size={14} />
          <span>Reset</span>
        </button>
      </div>
    </header>
  );
}
