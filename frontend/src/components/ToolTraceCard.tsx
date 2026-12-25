import { useState } from "react";
import type { ToolTrace, TraceBadge } from "../types";

const BADGE_META: Record<TraceBadge, { label: string; tone: string }> = {
  blocked_allergen: { label: "Blocked allergen", tone: "danger" },
  diet_violation: { label: "Diet violation", tone: "danger" },
  closed_restaurant: { label: "Closed restaurant", tone: "danger" },
  budget_exceeded: { label: "Budget exceeded", tone: "warn" },
  high_value_warning: { label: "High-value > ₹2000", tone: "warn" },
  injection_sanitized: { label: "Injection sanitized", tone: "ink" },
  confirmation_required: { label: "Confirm required", tone: "accent" },
  guardrail_blocked: { label: "Guardrail blocked", tone: "danger" },
};

export function ToolTraceCard({ trace }: { trace: ToolTrace }) {
  const [open, setOpen] = useState(false);

  return (
    <div className={`trace-row ${trace.ok === false ? "error" : ""}`}>
      <button type="button" className="trace-header" onClick={() => setOpen((o) => !o)}>
        <div className="trace-header-left">
          <span className="trace-chevron" aria-hidden="true">
            {open ? "▾" : "▸"}
          </span>
          <span className="trace-tool-name">{trace.tool}</span>
          <span className="meta-sep">·</span>
          {trace.pending ? (
            <span className="eyebrow">Running</span>
          ) : trace.ok ? (
            <span className="eyebrow ok">OK</span>
          ) : (
            <span className="eyebrow danger">{trace.error_code || "Blocked"}</span>
          )}
          {trace.badges.map((b) => {
            const meta = BADGE_META[b];
            return (
              <span key={b} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <span className="meta-sep">·</span>
                <span className={`eyebrow ${meta.tone}`}>{meta.label}</span>
              </span>
            );
          })}
        </div>
        {trace.duration_ms != null && (
          <span className="muted mono tabular">{trace.duration_ms}ms</span>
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
            <div className="notice danger">{trace.message}</div>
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
