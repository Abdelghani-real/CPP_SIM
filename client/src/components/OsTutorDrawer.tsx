import { useState } from "react";
import { Bot, Send, X } from "lucide-react";
import type { ChatMessage } from "../types/simulation";

interface OsTutorDrawerProps {
  messages: ChatMessage[];
  loading: boolean;
  onSend: (text: string) => void;
}

const QUICK_PROMPTS = [
  "Explain current state",
  "Slow down producers to 0.5x",
  "Add 1 consumer",
  "Pause simulation",
];

export function OsTutorDrawer({
  messages,
  loading,
  onSend,
}: OsTutorDrawerProps) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || loading) return;
    onSend(input);
    setInput("");
  };

  return (
    <>
      {open && (
        <section className="tutor-drawer" aria-label="OS Tutor AI Chatbot">
          <div className="tutor-drawer-head">
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Bot size={18} />
              <div>
                <div style={{ fontWeight: 800, fontSize: 13 }}>OS Tutor</div>
                <div style={{ fontFamily: "var(--font-mono)", fontSize: 10 }}>
                  qwen2.5:3b-instruct
                </div>
              </div>
            </div>
            <button
              type="button"
              className="icon-btn"
              style={{ width: 28, height: 28, borderColor: "#141414" }}
              onClick={() => setOpen(false)}
              aria-label="Close OS Tutor"
            >
              <X size={14} />
            </button>
          </div>

          <div className="tutor-quick-chips">
            {QUICK_PROMPTS.map((q) => (
              <button
                key={q}
                type="button"
                className="chip-btn"
                onClick={() => onSend(q)}
              >
                {q}
              </button>
            ))}
          </div>

          <div className="tutor-messages">
            {messages.map((msg) => (
              <div key={msg.id} className={`chat-bubble ${msg.role}`}>
                {msg.tool_calls && msg.tool_calls.length > 0 && (
                  <div className="tool-badges">
                    {msg.tool_calls.map((tc, idx) => (
                      <span
                        key={idx}
                        className="tool-badge"
                        style={
                          tc.status === "error"
                            ? {
                                background: "#fee2e2",
                                borderColor: "#dc2626",
                                color: "#991b1b",
                              }
                            : undefined
                        }
                      >
                        Tool: {tc.tool}
                        {tc.status === "error" ? " (rejected)" : ""}
                      </span>
                    ))}
                  </div>
                )}
                <div>{msg.content}</div>
              </div>
            ))}
            {loading && (
              <div className="chat-bubble assistant">Thinking...</div>
            )}
          </div>

          <form className="tutor-input-row" onSubmit={handleSubmit}>
            <input
              type="text"
              className="tutor-input"
              placeholder="Ask OS question or command..."
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
            <button type="submit" className="btn btn-dark" disabled={loading}>
              <Send size={13} />
            </button>
          </form>
        </section>
      )}

      <button
        type="button"
        className="os-tutor-fab"
        onClick={() => setOpen((v) => !v)}
        aria-label="Toggle OS Tutor Assistant"
      >
        <Bot size={20} />
        <span className="os-tutor-label">
          <span>OS</span>
          <span>TUTOR</span>
        </span>
      </button>
    </>
  );
}
