import type { OrderRecord, OrderStatus } from "../types";

const LIFECYCLE: Array<{
  num: string;
  status: OrderStatus;
  tsKey: keyof OrderRecord["timestamps"];
  label: string;
}> = [
  { num: "01", status: "PLACED", tsKey: "placed_at", label: "Placed" },
  { num: "02", status: "ACCEPTED", tsKey: "accepted_at", label: "Accepted" },
  { num: "03", status: "PREPARING", tsKey: "preparing_at", label: "Preparing" },
  {
    num: "04",
    status: "OUT_FOR_DELIVERY",
    tsKey: "out_for_delivery_at",
    label: "Out for Delivery",
  },
  { num: "05", status: "DELIVERED", tsKey: "delivered_at", label: "Delivered" },
];

function fmtTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

interface OrderTrackerProps {
  orders: OrderRecord[];
  busy: boolean;
  onRefresh: () => Promise<void>;
  onAdvance: (orderId: string, nextStatus: OrderStatus) => Promise<void>;
  onCancel: (orderId: string) => Promise<void>;
}

export function OrderTracker({
  orders,
  busy,
  onRefresh,
  onAdvance,
  onCancel,
}: OrderTrackerProps) {
  return (
    <section className="open-section">
      <div className="section-head">
        <div className="section-heading">
          <span className="section-num">03</span>
          <h2 className="section-title">Orders</h2>
        </div>
        <button
          type="button"
          className="btn-text"
          disabled={busy || orders.length === 0}
          onClick={() => void onRefresh()}
        >
          Poll
        </button>
      </div>

      {orders.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          No orders in this session yet. Placed orders track from{" "}
          <span className="mono">PLACED</span> to <span className="mono">DELIVERED</span>.
        </p>
      ) : (
        <div className="order-list">
          {orders.map((order) => {
            const isCancelled = order.status === "CANCELLED";
            const currentIdx = LIFECYCLE.findIndex((s) => s.status === order.status);
            const nextStatus = order.allowed_next_statuses.find(
              (s) => s !== "CANCELLED"
            );
            const canCancel = order.allowed_next_statuses.includes("CANCELLED");

            return (
              <div key={order.order_id} className="order-row">
                <div
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "baseline",
                    gap: 10,
                  }}
                >
                  <div>
                    <div className="mono" style={{ fontSize: 12.5, fontWeight: 700 }}>
                      {order.order_id}
                    </div>
                    <div className="muted tabular">
                      ₹{order.total} · ETA {order.eta_minutes} min · {order.restaurant_id}
                    </div>
                  </div>
                  <span
                    className={`eyebrow ${
                      isCancelled
                        ? "danger"
                        : order.status === "DELIVERED"
                        ? "ok"
                        : "accent"
                    }`}
                  >
                    {order.status}
                  </span>
                </div>

                <div className="stepper">
                  {LIFECYCLE.map((step, idx) => {
                    const ts = order.timestamps[step.tsKey];
                    const done = !isCancelled && idx < currentIdx;
                    const current = !isCancelled && idx === currentIdx;
                    return (
                      <div
                        key={step.status}
                        className={`step-row ${
                          done || (current && step.status === "DELIVERED")
                            ? "done"
                            : current
                            ? "current"
                            : ""
                        }`}
                      >
                        <span className="step-left">
                          <span className="step-num">{step.num}</span>
                          {step.label}
                        </span>
                        <span className="mono tabular" style={{ fontSize: 11 }}>
                          {fmtTime(ts)}
                        </span>
                      </div>
                    );
                  })}
                  {isCancelled && (
                    <div
                      className="step-row"
                      style={{ color: "var(--danger)", fontWeight: 600 }}
                    >
                      <span className="step-left">
                        <span className="step-num">××</span>
                        Cancelled
                      </span>
                      <span className="mono tabular" style={{ fontSize: 11 }}>
                        {fmtTime(order.timestamps.cancelled_at)}
                      </span>
                    </div>
                  )}
                </div>

                {(nextStatus || canCancel) && (
                  <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                    {nextStatus && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={busy}
                        onClick={() => void onAdvance(order.order_id, nextStatus)}
                      >
                        Advance to {nextStatus}
                      </button>
                    )}
                    {canCancel && (
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={busy}
                        onClick={() => void onCancel(order.order_id)}
                      >
                        Cancel Order
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
