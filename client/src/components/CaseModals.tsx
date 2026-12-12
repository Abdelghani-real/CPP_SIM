import { useState } from "react";

interface SaveCaseModalProps {
  open: boolean;
  defaultFileName: string;
  stepIndex: number;
  onClose: () => void;
  onSave: (scenarioName: string, fileName: string, description: string) => void;
}

export function SaveCaseModal({
  open,
  defaultFileName,
  stepIndex,
  onClose,
  onSave,
}: SaveCaseModalProps) {
  const [scenarioName, setScenarioName] = useState("Bounded Buffer Checkpoint");
  const [fileName, setFileName] = useState(
    defaultFileName.replace(/\.json$/i, `_step_${stepIndex}.json`)
  );
  const [description, setDescription] = useState("");

  if (!open) return null;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSave(scenarioName, fileName, description);
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <h3 className="modal-title">Save Simulation Case (.json)</h3>
        <p style={{ fontSize: 12.5, color: "#6b7280", margin: "0 0 14px 0" }}>
          Exports exact Snapshot v1.0 at Step #{stepIndex} (semaphores, wait queues,
          buffer slots, and actor speeds).
        </p>

        <form onSubmit={handleSubmit}>
          <div className="form-field">
            <label className="eyebrow">Scenario Name</label>
            <input
              type="text"
              className="form-input"
              required
              value={scenarioName}
              onChange={(e) => setScenarioName(e.target.value)}
            />
          </div>

          <div className="form-field">
            <label className="eyebrow">File Name</label>
            <input
              type="text"
              className="form-input"
              value={fileName}
              onChange={(e) => setFileName(e.target.value)}
            />
          </div>

          <div className="form-field">
            <label className="eyebrow">Notes (Optional)</label>
            <input
              type="text"
              className="form-input"
              placeholder="e.g., Paused when buffer reached capacity"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>

          <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-dark">
              Download .json
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface LoadCaseModalProps {
  open: boolean;
  onClose: () => void;
  onImport: (file: File, autoResume: boolean) => Promise<boolean>;
}

export function LoadCaseModal({
  open,
  onClose,
  onImport,
}: LoadCaseModalProps) {
  const [autoResume, setAutoResume] = useState(false);

  if (!open) return null;

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const ok = await onImport(file, autoResume);
    if (ok) onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={(e) => e.stopPropagation()}>
        <h3 className="modal-title">Load &amp; Resume Case (.json)</h3>
        <p style={{ fontSize: 12.5, color: "#6b7280", margin: "0 0 14px 0" }}>
          Select a saved Snapshot v1.0 file to restore exact buffer occupancy,
          semaphore queues, and step index.
        </p>

        <div className="form-field">
          <label className="eyebrow">Snapshot JSON File</label>
          <input
            type="file"
            accept=".json,application/json"
            className="form-input"
            onChange={handleFileChange}
          />
        </div>

        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: 12.5,
            marginBottom: 16,
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={autoResume}
            onChange={(e) => setAutoResume(e.target.checked)}
          />
          <span>Automatically start playing after restore</span>
        </label>

        <div style={{ display: "flex", justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
