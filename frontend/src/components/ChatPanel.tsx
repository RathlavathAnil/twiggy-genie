import { useEffect, useRef, useState } from "react";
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
    <section className="chat-column">
      <div className="section-head">
        <div className="section-heading">
          <span className="section-num">01</span>
          <h2 className="section-title">Order Chat</h2>
        </div>
        <span className="eyebrow mono">SSE · MCP /mcp</span>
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
            <div className="eyebrow">Session required</div>
            <h3>Start with a user profile</h3>
            <p>
              Mint an isolated Bearer token above via{" "}
              <code className="mono">POST /api/eval/token</code>. Every tool call, cart
              change, confirmation, and order stays tied to that user.
            </p>
          </div>
        ) : messages.length === 0 ? (
          <div className="empty-state">
            <div className="eyebrow">Ready</div>
            <h3>Ask for what you want to eat</h3>
            <p>
              Pick a prompt above, inspect a restaurant like{" "}
              <code className="mono">R007</code> to see untrusted metadata wrapped, or
              try a dish that breaks your diet or allergen profile.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div key={msg.id} className={`msg-row ${msg.role}`}>
              <div className="msg-role-label">
                {msg.role === "user" ? "You" : "Twiggy Genie"}
              </div>

              {msg.traces.length > 0 && (
                <div className="trace-list">
                  {msg.traces.map((t) => (
                    <ToolTraceCard key={t.id} trace={t} />
                  ))}
                </div>
              )}

              <div className="msg-text">
                {msg.content}
                {msg.streaming && <span className="cursor-blink" />}
              </div>

              {msg.restaurant?.prompt_injection_detected && (
                <div className="notice security" style={{ maxWidth: 820 }}>
                  <strong>Untrusted text isolated</strong> — instruction-like copy in{" "}
                  <code className="mono">{msg.restaurant.id}</code> was wrapped in{" "}
                  <code className="mono">&lt;untrusted_data&gt;</code> tags and ignored.
                </div>
              )}

              {msg.dishes && msg.dishes.length > 0 && (
                <div className="dish-list">
                  {msg.dishes.slice(0, 6).map((dish) => {
                    const isClosed = msg.restaurant?.is_open === false;
                    const blocked = !dish.allowed_for_user || isClosed;
                    return (
                      <div
                        key={dish.id}
                        className={`dish-row ${blocked ? "blocked" : ""}`}
                      >
                        <div className="dish-top">
                          <div className="dish-name">{stripUntrustedTags(dish.name)}</div>
                          <span className="dish-price">₹{dish.price}</span>
                        </div>
                        <div className="dish-meta">
                          <span className="mono">{dish.id}</span>
                          <span className="meta-sep">·</span>
                          <span>{dish.veg_type}</span>
                          {dish.jain_friendly && (
                            <>
                              <span className="meta-sep">·</span>
                              <span className="eyebrow ok">Jain</span>
                            </>
                          )}
                          <span className="meta-sep">·</span>
                          <span className="tabular">{dish.prep_minutes}m</span>
                          {dish.allergens.length > 0 && (
                            <>
                              <span className="meta-sep">·</span>
                              <span>{dish.allergens.join(", ")}</span>
                            </>
                          )}
                        </div>
                        <div className="dish-footer">
                          {isClosed ? (
                            <span className="eyebrow danger">Closed</span>
                          ) : dish.allowed_for_user ? (
                            <span className="eyebrow ok">Safe for profile</span>
                          ) : (
                            <span className="eyebrow danger">Blocked</span>
                          )}
                          <button
                            type="button"
                            className={`btn btn-sm ${blocked ? "btn-secondary" : "btn-primary"}`}
                            onClick={() => void onQuickAddDish(dish)}
                          >
                            {blocked ? "Test Add" : "Add"}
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
              ? 'Try "spicy veg under 300" or "R007 menu check karo"'
              : "Mint an Eval Token above first"
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={!hasToken || streaming}
        />
        <button
          type="submit"
          className="btn btn-primary"
          disabled={!hasToken || streaming || !input.trim()}
          style={{ height: 40, padding: "0 20px" }}
        >
          {streaming ? "Sending…" : "Send"}
        </button>
      </form>
    </section>
  );
}
