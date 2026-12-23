import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Clock,
  Minus,
  Plus,
  RefreshCw,
  ShieldCheck,
  ShoppingBag,
  Store,
  Trash2,
} from "lucide-react";
import {
  stripUntrustedTags,
  type CartSummary,
  type OrderPreview,
  type UserProfile,
} from "../types";

interface CartPanelProps {
  hasToken: boolean;
  profile: UserProfile | null;
  cart: CartSummary | null;
  preview: OrderPreview | null;
  previewStale: boolean;
  busy: boolean;
  onRefreshCart: () => Promise<void>;
  onUpdateQty: (dishId: string, quantity: number) => Promise<void>;
  onRemoveItem: (dishId: string) => Promise<void>;
  onPreviewOrder: (address: string) => Promise<void>;
  onConfirmOrder: (confirmationId: string, confirmHighValue: boolean) => Promise<void>;
}

function formatCountdown(secondsLeft: number): string {
  const s = Math.max(0, Math.floor(secondsLeft));
  const mm = String(Math.floor(s / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

export function CartPanel({
  hasToken,
  profile,
  cart,
  preview,
  previewStale,
  busy,
  onRefreshCart,
  onUpdateQty,
  onRemoveItem,
  onPreviewOrder,
  onConfirmOrder,
}: CartPanelProps) {
  const [address, setAddress] = useState("12th Main, Indiranagar");
  const [confirmHighValue, setConfirmHighValue] = useState(false);
  const [nowMs, setNowMs] = useState(Date.now());

  useEffect(() => {
    setConfirmHighValue(false);
  }, [preview?.confirmation_id]);

  useEffect(() => {
    if (!preview) return;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [preview]);

  const secondsLeft = preview
    ? Math.max(0, (new Date(preview.expires_at).getTime() - nowMs) / 1000)
    : 0;
  const expired = Boolean(preview && secondsLeft <= 0);

  const items = cart?.items ?? [];
  const total = cart?.total ?? 0;
  const budget = profile?.budget ?? null;
  const budgetPct = budget && budget > 0 ? Math.min(100, Math.round((total / budget) * 100)) : 0;
  const overBudget = budget != null && total > budget;
  const rest = cart?.restaurant ?? null;

  return (
    <section className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <ShoppingBag size={16} color="#e85d04" />
          Cart & Two-Step Confirmation
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={!hasToken || busy}
          onClick={() => void onRefreshCart()}
        >
          <RefreshCw size={12} /> Sync
        </button>
      </div>

      <div className="panel-body">
        {!hasToken ? (
          <p className="muted" style={{ margin: 0 }}>
            No active session token. Mint one above to inspect your isolated cart.
          </p>
        ) : items.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            Your cart is empty. Add a safe dish from the assistant chat to preview and place
            an order.
          </p>
        ) : (
          <>
            {rest && (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  marginBottom: 10,
                  flexWrap: "wrap",
                }}
              >
                <div>
                  <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                    {stripUntrustedTags(rest.name)}{" "}
                    <span className="muted mono">({rest.id})</span>
                  </div>
                  <div className="muted">
                    {rest.cuisine} · {rest.city} · Hours: {rest.open_hours}
                  </div>
                </div>
                <span className={`badge ${rest.is_open ? "badge-ok" : "badge-danger"}`}>
                  <Store size={11} /> {rest.is_open ? "OPEN" : "CLOSED"}
                </span>
              </div>
            )}

            {rest?.prompt_injection_detected && (
              <div className="callout callout-purple" style={{ marginBottom: 10 }}>
                <ShieldCheck size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>Restaurant metadata sanitized against prompt injection.</span>
              </div>
            )}

            <div>
              {items.map((item) => (
                <div key={item.dish_id} className="cart-item">
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 13, fontWeight: 600 }}>
                      {stripUntrustedTags(item.name)}
                    </div>
                    <div className="muted mono">
                      {item.dish_id} · ₹{item.unit_price} each
                    </div>
                  </div>
                  <div className="qty-control">
                    <button
                      type="button"
                      className="btn-icon"
                      disabled={busy}
                      onClick={() => void onUpdateQty(item.dish_id, item.quantity - 1)}
                      aria-label="Decrease quantity"
                    >
                      <Minus size={12} />
                    </button>
                    <span className="mono" style={{ minWidth: 18, textAlign: "center", fontSize: 12.5 }}>
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      className="btn-icon"
                      disabled={busy}
                      onClick={() => void onUpdateQty(item.dish_id, item.quantity + 1)}
                      aria-label="Increase quantity"
                    >
                      <Plus size={12} />
                    </button>
                    <button
                      type="button"
                      className="btn-icon"
                      disabled={busy}
                      onClick={() => void onRemoveItem(item.dish_id)}
                      aria-label="Remove item"
                    >
                      <Trash2 size={12} color="#b91c1c" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div className="totals-box">
              <div className="total-row">
                <span>Subtotal</span>
                <span className="mono">₹{cart?.subtotal ?? 0}</span>
              </div>
              <div className="total-row">
                <span>Delivery fee</span>
                <span className="mono">₹{cart?.delivery_fee ?? 0}</span>
              </div>
              <div className="total-row grand">
                <span>Total</span>
                <span className="mono">₹{total}</span>
              </div>
              {cart?.eta && (
                <div className="total-row" style={{ fontSize: 12 }}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                    <Clock size={12} /> ETA (Prep {cart.eta.prep_minutes}m + Travel{" "}
                    {cart.eta.travel_minutes}m · {cart.eta.distance_km} km)
                  </span>
                  <strong className="mono">{cart.eta.eta_minutes} min</strong>
                </div>
              )}
            </div>

            {budget != null && (
              <div className="budget-meter">
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <span className="muted">Budget check</span>
                  <span
                    className="mono"
                    style={{
                      fontWeight: 600,
                      color: overBudget ? "var(--danger)" : "var(--ok)",
                    }}
                  >
                    ₹{total} / ₹{budget}
                  </span>
                </div>
                <div className="budget-track">
                  <div
                    className="budget-fill"
                    style={{
                      width: `${budgetPct}%`,
                      background: overBudget ? "var(--danger)" : "var(--ok)",
                    }}
                  />
                </div>
              </div>
            )}

            {cart?.requires_high_value_confirmation && (
              <div className="callout callout-warn" style={{ marginTop: 10 }}>
                <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>
                  High-value order (&gt; ₹{cart.high_value_threshold}). Explicit
                  acknowledgment is required before placing.
                </span>
              </div>
            )}

            <div className="stack-sm" style={{ marginTop: 12 }}>
              <input
                className="input"
                type="text"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="Delivery address"
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || overBudget || rest?.is_open === false}
                onClick={() => void onPreviewOrder(address)}
              >
                <ShieldCheck size={15} />
                {preview ? "Refresh Preview Order" : "Preview Order"}
              </button>
            </div>
          </>
        )}

        {preview && (
          <div
            className={`confirm-card ${expired ? "expired" : previewStale ? "stale" : ""}`}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <strong style={{ fontSize: 13 }}>Step 2: Order Confirmation</strong>
              <span
                className={`badge mono ${
                  expired ? "badge-danger" : secondsLeft < 45 ? "badge-warn" : "badge-info"
                }`}
              >
                <Clock size={11} /> {expired ? "EXPIRED" : formatCountdown(secondsLeft)}
              </span>
            </div>

            <div className="muted mono" style={{ wordBreak: "break-all" }}>
              confirmation_id: <strong>{preview.confirmation_id}</strong>
            </div>
            <div className="muted mono">
              cart_hash: {preview.cart_hash.slice(0, 16)}… · Total: ₹{preview.total}
            </div>

            {previewStale && (
              <div className="callout callout-warn">
                <AlertTriangle size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>
                  Cart changed since preview! Click <strong>Refresh Preview Order</strong>{" "}
                  to generate a new confirmation ID.
                </span>
              </div>
            )}

            {expired && (
              <div className="callout callout-danger">
                <Clock size={14} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>This confirmation expired. Preview again to continue.</span>
              </div>
            )}

            {preview.requires_high_value_confirmation && (
              <label
                style={{
                  display: "flex",
                  alignItems: "flex-start",
                  gap: 8,
                  fontSize: 12,
                  color: "var(--warn)",
                  cursor: "pointer",
                }}
              >
                <input
                  type="checkbox"
                  checked={confirmHighValue}
                  onChange={(e) => setConfirmHighValue(e.target.checked)}
                />
                <span>
                  I explicitly confirm placing this high-value order totaling{" "}
                  <strong>₹{preview.total}</strong>.
                </span>
              </label>
            )}

            <button
              type="button"
              className="btn btn-ok"
              disabled={
                busy ||
                expired ||
                previewStale ||
                (preview.requires_high_value_confirmation && !confirmHighValue)
              }
              onClick={() =>
                void onConfirmOrder(preview.confirmation_id, confirmHighValue)
              }
            >
              <ShieldCheck size={15} />
              Confirm Order (place_order)
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
