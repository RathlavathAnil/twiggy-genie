import { useEffect, useState } from "react";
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
    <section className="open-section">
      <div className="section-head">
        <div className="section-heading">
          <span className="section-num">02</span>
          <h2 className="section-title">Cart &amp; Confirmation</h2>
        </div>
        <button
          type="button"
          className="btn-text"
          disabled={!hasToken || busy}
          onClick={() => void onRefreshCart()}
        >
          Sync
        </button>
      </div>

      {!hasToken ? (
        <p className="muted" style={{ margin: 0 }}>
          No active session. Mint an Eval Token above to load your cart.
        </p>
      ) : items.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          Cart is empty. Add a dish from the chat to preview and confirm an order.
        </p>
      ) : (
        <>
          {rest && (
            <div className="cart-rest-head">
              <div>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>
                  {stripUntrustedTags(rest.name)}{" "}
                  <span className="muted mono">({rest.id})</span>
                </div>
                <div className="muted">
                  {rest.cuisine} · {rest.city} · {rest.open_hours}
                </div>
              </div>
              <span className={`eyebrow ${rest.is_open ? "ok" : "danger"}`}>
                {rest.is_open ? "Open" : "Closed"}
              </span>
            </div>
          )}

          {rest?.prompt_injection_detected && (
            <div className="notice security">
              Restaurant description contained instruction-like text and was sanitized.
            </div>
          )}

          <div>
            {items.map((item) => (
              <div key={item.dish_id} className="cart-item">
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 13.5, fontWeight: 600 }}>
                    {stripUntrustedTags(item.name)}
                  </div>
                  <div className="muted mono tabular">
                    {item.dish_id} · ₹{item.unit_price} each
                  </div>
                </div>
                <div className="qty-control">
                  <button
                    type="button"
                    className="btn-step"
                    disabled={busy}
                    onClick={() => void onUpdateQty(item.dish_id, item.quantity - 1)}
                    aria-label="Decrease quantity"
                  >
                    −
                  </button>
                  <span
                    className="mono tabular"
                    style={{ minWidth: 20, textAlign: "center", fontSize: 12.5 }}
                  >
                    {item.quantity}
                  </span>
                  <button
                    type="button"
                    className="btn-step"
                    disabled={busy}
                    onClick={() => void onUpdateQty(item.dish_id, item.quantity + 1)}
                    aria-label="Increase quantity"
                  >
                    +
                  </button>
                  <button
                    type="button"
                    className="btn-step danger"
                    disabled={busy}
                    onClick={() => void onRemoveItem(item.dish_id)}
                    aria-label="Remove item"
                  >
                    ×
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="totals-block">
            <div className="total-row">
              <span>Subtotal</span>
              <span className="mono tabular">₹{cart?.subtotal ?? 0}</span>
            </div>
            <div className="total-row">
              <span>Delivery fee</span>
              <span className="mono tabular">₹{cart?.delivery_fee ?? 0}</span>
            </div>
            <div className="total-row grand">
              <span>Total</span>
              <span className="mono tabular">₹{total}</span>
            </div>
            {cart?.eta && (
              <div className="total-row" style={{ fontSize: 12, marginTop: 2 }}>
                <span>
                  ETA · Prep {cart.eta.prep_minutes}m + Travel {cart.eta.travel_minutes}m (
                  {cart.eta.distance_km} km)
                </span>
                <strong className="mono tabular">{cart.eta.eta_minutes} min</strong>
              </div>
            )}
          </div>

          {budget != null && (
            <div className="budget-meter">
              <div style={{ display: "flex", justifyContent: "space-between" }}>
                <span className="eyebrow">Budget check</span>
                <span
                  className="mono tabular"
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
            <div className="notice warn">
              Order exceeds ₹{cart.high_value_threshold}. Explicit confirmation is required
              before placing.
            </div>
          )}

          <div className="stack-sm">
            <label className="field-label" htmlFor="delivery-address-input">
              Delivery Address
            </label>
            <input
              id="delivery-address-input"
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
              {preview ? "Refresh Preview Order" : "Preview Order"}
            </button>
          </div>
        </>
      )}

      {preview && (
        <div
          className={`confirm-block ${expired ? "expired" : previewStale ? "stale" : ""}`}
        >
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
            <span className="eyebrow ink">Step 02 · Confirm Order</span>
            <span
              className={`eyebrow mono tabular ${
                expired ? "danger" : secondsLeft < 45 ? "warn" : "accent"
              }`}
            >
              {expired ? "Expired" : `Expires ${formatCountdown(secondsLeft)}`}
            </span>
          </div>

          <div className="muted mono" style={{ wordBreak: "break-all" }}>
            confirmation_id: <strong>{preview.confirmation_id}</strong>
          </div>
          <div className="muted mono tabular">
            cart_hash: {preview.cart_hash.slice(0, 16)}… · Total ₹{preview.total}
          </div>

          {previewStale && (
            <div className="notice warn">
              Cart changed since preview. Click <strong>Refresh Preview Order</strong> for a
              new confirmation ID.
            </div>
          )}

          {expired && (
            <div className="notice danger">
              This confirmation expired. Refresh the preview to continue.
            </div>
          )}

          {preview.requires_high_value_confirmation && (
            <label
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                fontSize: 12.5,
                color: "var(--warn)",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={confirmHighValue}
                onChange={(e) => setConfirmHighValue(e.target.checked)}
                style={{ marginTop: 2 }}
              />
              <span>
                I confirm placing this high-value order totaling{" "}
                <strong className="tabular">₹{preview.total}</strong>.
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
            Confirm Order (place_order)
          </button>
        </div>
      )}
    </section>
  );
}
