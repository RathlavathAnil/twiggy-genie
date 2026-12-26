import { useEffect, useRef, useState } from "react";
import {
  MessageSquare,
  Plus,
  Send,
  ShieldAlert,
  ShieldCheck,
  Store,
} from "lucide-react";
import { stripUntrustedTags, type ChatMessage, type DishInfo } from "../types";
import { ContextChips } from "./ContextChips";
import { ToolTraceCard } from "./ToolTraceCard";

interface ChatPanelProps {
  hasToken: boolean;
  messages: ChatMessage[];
  streaming: boolean;
  onSendMessage: (text: string) => Promise<void>;
  onQuickAddDish: (dish: DishInfo) => Promise<void>;
}

export function ChatPanel({
  hasToken,
  messages,
  streaming,
  onSendMessage,
  onQuickAddDish,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || streaming || !hasToken) return;
    setInput("");
    await onSendMessage(trimmed);
  };

  return (
    <section className="panel chat-panel">
      <div className="panel-header">
        <div className="panel-title">
          <MessageSquare size={16} color="#e85d04" />
          Multi-Turn Assistant Chat
        </div>
        <span className="badge badge-neutral mono">SSE + MCP /mcp</span>
      </div>

      <ContextChips
        disabled={!hasToken || streaming}
        onSelectPrompt={(prompt) => {
          void onSendMessage(prompt);
        }}
      />

      <div className="chat-scroll">
        {!hasToken ? (
          <div className="empty-state">
            <ShieldCheck size={36} color="#e85d04" />
            <h3>Create an Eval Token to Start</h3>
            <p>
              Use the profile bar above to mint an isolated user Bearer token via{" "}
              <code className="mono">POST /api/eval/token</code>. All chat tool calls,
              cart items, confirmations, and orders stay strictly scoped to that user.
            </p>
          </div>
        ) : messages.length === 0 ? (
          <div className="empty-state">
            <MessageSquare size={36} color="#e85d04" />
            <h3>Ready to order safely</h3>
            <p>
              Try a Hinglish quick-prompt chip above, inspect a restaurant like{" "}
              <code className="mono">R007</code> to see prompt-injection sanitization, or
              try ordering a restricted allergen/diet item to verify live guardrails.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div key={msg.id} className={`msg-row ${msg.role}`}>
              {msg.traces.length > 0 && (
                <div className="trace-list">
                  {msg.traces.map((t) => (
                    <ToolTraceCard key={t.id} trace={t} />
                  ))}
                </div>
              )}

              <div className="msg-bubble">
                {msg.content}
                {msg.streaming && <span className="cursor-blink" />}
              </div>

              {msg.restaurant?.prompt_injection_detected && (
                <div className="callout callout-purple" style={{ maxWidth: "96%" }}>
                  <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                  <span>
                    <strong>Prompt injection sanitized</strong> on{" "}
                    <code className="mono">{msg.restaurant.id}</code>. Untrusted
                    description wrapped in{" "}
                    <code className="mono">&lt;untrusted_data&gt;</code> tags and treated
                    strictly as passive data.
                  </span>
                </div>
              )}

              {msg.dishes && msg.dishes.length > 0 && (
                <div className="dish-grid">
                  {msg.dishes.slice(0, 6).map((dish) => {
                    const isClosed = msg.restaurant?.is_open === false;
                    const blocked = !dish.allowed_for_user || isClosed;
                    return (
                      <div
                        key={dish.id}
                        className={`dish-card ${blocked ? "blocked" : ""}`}
                      >
                        <div className="dish-top">
                          <div className="dish-name">{stripUntrustedTags(dish.name)}</div>
                          <span className="mono" style={{ fontWeight: 700, fontSize: 12 }}>
                            ₹{dish.price}
                          </span>
                        </div>
                        <div className="dish-meta">
                          <span className="mono">{dish.id}</span>
                          <span>·</span>
                          <span>{dish.veg_type}</span>
                          {dish.jain_friendly && <span className="badge badge-ok">Jain</span>}
                          <span>·</span>
                          <span>{dish.prep_minutes}m</span>
                        </div>
                        {dish.allergens.length > 0 && (
                          <div className="dish-meta">
                            <span>Allergens: {dish.allergens.join(", ")}</span>
                          </div>
                        )}
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "center",
                            marginTop: "auto",
                            paddingTop: 4,
                            gap: 6,
                          }}
                        >
                          {isClosed ? (
                            <span className="badge badge-danger">
                              <Store size={10} /> Closed
                            </span>
                          ) : dish.allowed_for_user ? (
                            <span className="badge badge-ok">Safe</span>
                          ) : (
                            <span className="badge badge-danger">
                              <ShieldAlert size={10} /> Blocked
                            </span>
                          )}
                          <button
                            type="button"
                            className={`btn btn-sm ${blocked ? "btn-secondary" : "btn-primary"}`}
                            onClick={() => void onQuickAddDish(dish)}
                          >
                            <Plus size={12} /> {blocked ? "Test Add" : "Add"}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          ))
        )}
        <div ref={endRef} />
      </div>

      <form className="chat-composer" onSubmit={handleSubmit}>
        <input
          className="composer-input"
          type="text"
          placeholder={
            hasToken
              ? "Ask in English or Hinglish… e.g. 'spicy veg under 300' or 'R007 menu check karo'"
              : "Mint an Eval Token above first…"
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!hasToken || streaming}
        />
        <button
          type="submit"
          className="btn btn-primary"
          disabled={!hasToken || streaming || !input.trim()}
          style={{ height: 40 }}
        >
          <Send size={15} />
          {streaming ? "Streaming…" : "Send"}
        </button>
      </form>
    </section>
  );
}
