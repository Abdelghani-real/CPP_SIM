import { useState } from "react";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";
import { LoadCaseModal, SaveCaseModal } from "./components/CaseModals";
import { ControlDock } from "./components/ControlDock";
import { OsTutorDrawer } from "./components/OsTutorDrawer";
import { SemaphoreSidebar } from "./components/SemaphoreSidebar";
import { SimulationStage } from "./components/SimulationStage";
import { TopHeader } from "./components/TopHeader";
import { useSimulation } from "./hooks/useSimulation";

export function App() {
  const {
    frame,
    presets,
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
  } = useSimulation();

  const [saveOpen, setSaveOpen] = useState(false);
  const [loadOpen, setLoadOpen] = useState(false);

  const producerCount = frame.processes.filter(
    (p) => p.role === "producer"
  ).length;
  const consumerCount = frame.processes.filter(
    (p) => p.role === "consumer"
  ).length;

  return (
    <div className="lab-shell">
      <TopHeader
        fileName={frame.scenario_file_name || "Default_Bounded_Buffer.json"}
        stepIndex={frame.step_index}
        presets={presets}
        onSelectPreset={loadPreset}
        onOpenSave={() => setSaveOpen(true)}
        onOpenLoad={() => setLoadOpen(true)}
        onReset={() => control("reset")}
      />

      <main className="workspace-body">
        <SemaphoreSidebar
          status={frame.status}
          semaphores={frame.semaphores}
          processes={frame.processes}
          onChangeActorSpeed={(actorId, speed) =>
            updateConfig({ actor_speeds: { [actorId]: speed } })
          }
        />

        <SimulationStage
          buffer={frame.buffer}
          semaphores={frame.semaphores}
          processes={frame.processes}
          producerConnectorLabel={connectorLabels.producerLabel}
          consumerConnectorLabel={connectorLabels.consumerLabel}
        />
      </main>

      <ControlDock
        status={frame.status}
        globalSpeed={frame.global_speed}
        producerCount={producerCount}
        consumerCount={consumerCount}
        bufferCapacity={frame.buffer.capacity}
        presets={presets}
        onControl={control}
        onSpeedChange={(speed) => updateConfig({ global_speed: speed })}
        onSelectPreset={loadPreset}
        onChangeProducers={(count) => updateConfig({ producer_count: count })}
        onChangeConsumers={(count) => updateConfig({ consumer_count: count })}
        onChangeBuffer={(cap) => updateConfig({ buffer_capacity: cap })}
      />

      <OsTutorDrawer
        messages={chatMessages}
        loading={chatLoading}
        onSend={sendChatMessage}
      />

      <SaveCaseModal
        open={saveOpen}
        defaultFileName={
          frame.scenario_file_name || "Default_Bounded_Buffer.json"
        }
        stepIndex={frame.step_index}
        onClose={() => setSaveOpen(false)}
        onSave={exportCase}
      />

      <LoadCaseModal
        open={loadOpen}
        onClose={() => setLoadOpen(false)}
        onImport={importCase}
      />

      {toast && (
        <div className={`toast-banner ${toast.type}`} role="status">
          {toast.type === "error" ? (
            <AlertTriangle size={15} />
          ) : (
            <CheckCircle2 size={15} />
          )}
          <span>{toast.text}</span>
          <button
            type="button"
            onClick={() => setToast(null)}
            style={{
              border: "none",
              background: "transparent",
              cursor: "pointer",
              padding: 0,
              display: "grid",
            }}
            aria-label="Dismiss notification"
          >
            <X size={13} />
          </button>
        </div>
      )}
    </div>
  );
}

export default App;
