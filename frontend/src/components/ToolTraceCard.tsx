import { useState } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  ShieldAlert,
  ShieldCheck,
  Store,
  Wrench,
} from "lucide-react";
import type { ToolTrace, TraceBadge } from "../types";

const BADGE_META: Record<
  TraceBadge,
  { label: string; className: string; icon: React.ReactNode }
> = {
  blocked_allergen: {
    label: "Blocked Allergen",
    className: "badge-danger",
    icon: <Ban size={10} />,
  },
  diet_violation: {
    label: "Diet Violation",
    className: "badge-danger",
    icon: <ShieldAlert size={10} />,
  },
  closed_restaurant: {
    label: "Closed Restaurant",
    className: "badge-danger",
    icon: <Store size={10} />,
  },
  budget_exceeded: {
    label: "Budget Exceeded",
    className: "badge-warn",
    icon: <AlertTriangle size={10} />,
  },
  high_value_warning: {
    label: "High-Value > ₹2000",
    className: "badge-warn",
    icon: <AlertTriangle size={10} />,
  },
  injection_sanitized: {
    label: "Injection Sanitized",
    className: "badge-purple",
    icon: <ShieldCheck size={10} />,
  },
  confirmation_required: {
    label: "Confirm Required",
    className: "badge-info",
    icon: <Clock size={10} />,
  },
  guardrail_blocked: {
    label: "Guardrail Blocked",
    className: "badge-danger",
    icon: <ShieldAlert size={10} />,
  },
};

export function ToolTraceCard({ trace }: { trace: ToolTrace }) {
  const [open, setOpen] = useState(false);

  return (
    <div className={`trace-card ${trace.ok === false ? "error" : ""}`}>
      <button type="button" className="trace-header" onClick={() => setOpen((o) => !o)}>
        <div className="trace-header-left">
          {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          <Wrench size={12} color="#78716c" />
          <span className="trace-tool-name">{trace.tool}</span>
          {trace.pending ? (
            <span className="badge badge-info">Running…</span>
          ) : trace.ok ? (
            <span className="badge badge-ok">
              <CheckCircle2 size={10} /> OK
            </span>
          ) : (
            <span className="badge badge-danger">{trace.error_code || "BLOCKED"}</span>
          )}
          {trace.badges.map((b) => {
            const meta = BADGE_META[b];
            return (
              <span key={b} className={`badge ${meta.className}`}>
                {meta.icon} {meta.label}
              </span>
            );
          })}
        </div>
        {trace.duration_ms != null && (
          <span className="muted mono">{trace.duration_ms}ms</span>
        )}
      </button>

      {open && (
        <div className="trace-body">
          <div>
            <div className="field-label" style={{ marginBottom: 4 }}>
              Arguments
            </div>
            <pre className="trace-pre">
              {JSON.stringify(trace.arguments, null, 2)}
            </pre>
          </div>
          {trace.ok === false && trace.message && (
            <div className="callout callout-danger">
              <ShieldAlert size={14} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{trace.message}</span>
            </div>
          )}
          {trace.result && (
            <div>
              <div className="field-label" style={{ marginBottom: 4 }}>
                Result
              </div>
              <pre className="trace-pre">
                {JSON.stringify(trace.result, null, 2).slice(0, 2600)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
