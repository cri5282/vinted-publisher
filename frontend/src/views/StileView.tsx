import { useMemo } from "react";
import { RefreshCw, Square } from "lucide-react";
import { SeamProgress } from "../components/SeamProgress";
import type { JobEvent, JobRecord, StyleResponse } from "../types";
import { formatRelativeDate } from "../utils";

interface StileViewProps {
  styleData: StyleResponse | null;
  job: JobRecord | null;
  events: JobEvent[];
  onStartFetchStyle: () => void;
  onStopJob: () => void;
}

export function StileView({
  styleData,
  job,
  events,
  onStartFetchStyle,
  onStopJob,
}: StileViewProps) {
  const isFetching = job?.status === "running" && job.kind === "fetch-style";
  const anyRunning = job?.status === "running";

  const live = useMemo(() => {
    if (!job || job.kind !== "fetch-style") return null;
    let total = 0;
    let done = 0;
    for (const ev of events) {
      if (ev.type === "style_total") total = Number(ev.payload.total || 0);
      if (ev.type === "style_item") done = Number(ev.payload.index || done + 1);
    }
    const pct = total > 0 ? Math.round((done / total) * 100) : isFetching ? 12 : 0;
    return { total, done, pct };
  }, [job, events, isFetching]);

  const listings = styleData?.listings || [];

  return (
    <div className="space-y-6">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
            Stile AI
          </h1>
          <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
            Gemini usa le tue inserzioni reali su Vinted per replicare tono, lunghezza e fascia di prezzo.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            className="btn btn-primary"
            disabled={anyRunning}
            onClick={onStartFetchStyle}
          >
            <RefreshCw size={15} strokeWidth={1.75} className={isFetching ? "animate-spin" : ""} />
            Aggiorna stile da Vinted
          </button>
          {isFetching && (
            <button type="button" className="btn btn-ghost" onClick={onStopJob}>
              <Square size={14} strokeWidth={2} />
              Stop
            </button>
          )}
        </div>
      </header>

      {isFetching && live && (
        <section className="paper-card p-5 space-y-2.5">
          <div className="flex items-center justify-between text-sm font-bold">
            <span>Scarico inserzioni di riferimento da Vinted</span>
            {live.total > 0 && (
              <span className="tabular-nums" style={{ color: "var(--muted)" }}>
                {live.done} / {live.total}
              </span>
            )}
          </div>
          <SeamProgress percent={live.pct} active={true} />
        </section>
      )}

      {/* Summary bar */}
      <section className="paper-card flex flex-wrap items-center justify-between gap-4 p-5">
        <div>
          <span className="field-label mb-1">Inserzioni in cache</span>
          <p className="font-display text-2xl font-extrabold tabular-nums">
            {listings.length}{" "}
            <span className="text-sm font-normal" style={{ color: "var(--muted)" }}>
              / max {styleData?.sample_size ?? 15}
            </span>
          </p>
        </div>
        <div className="text-left sm:text-right">
          <span className="field-label mb-1">Ultimo aggiornamento</span>
          <p className="text-sm font-bold tabular-nums">
            {formatRelativeDate(styleData?.fetched_at)}
          </p>
        </div>
      </section>

      {/* Reference Examples */}
      {listings.length === 0 ? (
        <div className="paper-panel p-8 text-center">
          <p className="font-display text-base font-bold">Nessun riferimento di stile salvato</p>
          <p className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
            Premi <strong>Aggiorna stile da Vinted</strong> per scaricare gli ultimi annunci del tuo profilo.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {listings.map((ex, idx) => (
            <details key={`${ex.title}-${idx}`} className="paper-card p-4">
              <summary className="flex cursor-pointer list-none items-baseline justify-between gap-4">
                <div className="min-w-0">
                  <span className="font-display text-base font-bold">
                    {ex.title || `Inserzione #${idx + 1}`}
                  </span>
                  <span className="ml-2.5 text-xs" style={{ color: "var(--muted)" }}>
                    {[ex.brand, ex.size, ex.category].filter(Boolean).join(" · ")}
                  </span>
                </div>
                <span className="tabular-nums shrink-0 text-sm font-bold">{ex.price || "—"}</span>
              </summary>
              {ex.description && (
                <p
                  className="mt-3 whitespace-pre-wrap border-t pt-3 text-sm"
                  style={{ borderColor: "var(--line)", color: "var(--muted)" }}
                >
                  {ex.description}
                </p>
              )}
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
