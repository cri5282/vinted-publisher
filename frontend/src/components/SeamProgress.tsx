import { Clock } from "lucide-react";

interface SeamProgressProps {
  percent: number;
  active: boolean;
  label?: string;
  countdown?: number | null;
}

export function SeamProgress({ percent, active, label, countdown }: SeamProgressProps) {
  const clamped = Math.max(0, Math.min(100, percent));
  return (
    <div className="space-y-1.5">
      {(label || (countdown && countdown > 0)) && (
        <div className="flex items-center justify-between gap-3 text-sm">
          <span style={{ color: "var(--muted)" }}>{label}</span>
          {countdown && countdown > 0 ? (
            <span
              className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-bold tabular-nums"
              style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
            >
              <Clock size={13} strokeWidth={1.75} />
              Pausa anti-limite: {countdown}s
            </span>
          ) : null}
        </div>
      )}
      <div className="seam-track" aria-hidden="true">
        <div
          className="seam-fill"
          data-active={active ? "true" : "false"}
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}
