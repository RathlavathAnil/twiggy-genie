import { ArrowRight, PackageCheck, RefreshCw, XCircle } from "lucide-react";
import type { OrderRecord, OrderStatus } from "../types";

const LIFECYCLE: Array<{ status: OrderStatus; tsKey: keyof OrderRecord["timestamps"]; label: string }> = [
  { status: "PLACED", tsKey: "placed_at", label: "Placed" },
  { status: "ACCEPTED", tsKey: "accepted_at", label: "Accepted" },
  { status: "PREPARING", tsKey: "preparing_at", label: "Preparing" },
  { status: "OUT_FOR_DELIVERY", tsKey: "out_for_delivery_at", label: "Out for Delivery" },
  { status: "DELIVERED", tsKey: "delivered_at", label: "Delivered" },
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
    <section className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <PackageCheck size={16} color="#e85d04" />
          Live Order Tracker
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={busy || orders.length === 0}
          onClick={() => void onRefresh()}
        >
          <RefreshCw size={12} /> Poll
        </button>
      </div>

      <div className="panel-body">
        {orders.length === 0 ? (
          <p className="muted" style={{ margin: 0 }}>
            No orders placed yet in this session. Confirmed orders will poll live across{" "}
            <span className="mono">PLACED → DELIVERED</span>.
          </p>
        ) : (
          <div className="stack-sm">
            {orders.map((order) => {
              const isCancelled = order.status === "CANCELLED";
              const currentIdx = LIFECYCLE.findIndex((s) => s.status === order.status);
              const nextStatus = order.allowed_next_statuses.find(
                (s) => s !== "CANCELLED"
              );
              const canCancel = order.allowed_next_statuses.includes("CANCELLED");

              return (
                <div key={order.order_id} className="order-card">
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <div>
                      <div className="mono" style={{ fontSize: 12, fontWeight: 700 }}>
                        {order.order_id}
                      </div>
                      <div className="muted">
                        ₹{order.total} · ETA {order.eta_minutes} min · {order.restaurant_id}
                      </div>
                    </div>
                    <span
                      className={`badge ${
                        isCancelled
                          ? "badge-danger"
                          : order.status === "DELIVERED"
                          ? "badge-ok"
                          : "badge-info"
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
                            <span className="step-dot" />
                            {step.label}
                          </span>
                          <span className="mono" style={{ fontSize: 11 }}>
                            {fmtTime(ts)}
                          </span>
                        </div>
                      );
                    })}
                    {isCancelled && (
                      <div className="step-row" style={{ color: "var(--danger)", fontWeight: 600 }}>
                        <span className="step-left">
                          <XCircle size={12} /> Cancelled
                        </span>
                        <span className="mono" style={{ fontSize: 11 }}>
                          {fmtTime(order.timestamps.cancelled_at)}
                        </span>
                      </div>
                    )}
                  </div>

                  {(nextStatus || canCancel) && (
                    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                      {nextStatus && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={busy}
                          onClick={() => void onAdvance(order.order_id, nextStatus)}
                        >
                          <ArrowRight size={12} /> Advance to {nextStatus}
                        </button>
                      )}
                      {canCancel && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={busy}
                          onClick={() => void onCancel(order.order_id)}
                        >
                          <XCircle size={12} /> Cancel Order
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
