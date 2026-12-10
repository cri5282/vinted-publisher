import { useEffect, useMemo, useState } from "react";
import {
  CheckSquare,
  ExternalLink,
  RotateCw,
  ShieldAlert,
  Square,
  SquareCheck,
} from "lucide-react";
import { SeamProgress } from "../components/SeamProgress";
import type { DryRunItem, JobEvent, JobRecord } from "../types";
import { formatEuro, formatRelativeDate } from "../utils";

interface RipubblicaViewProps {
  job: JobRecord | null;
  events: JobEvent[];
  lastDryRun: DryRunItem[];
  lastDryRunAt: string | null;
  onStartRepublish: (opts: {
    dry_run: boolean;
    limit?: number | null;
    only?: string[] | null;
  }) => void;
  onStopJob: () => void;
}

interface RackItem {
  id: string;
  title?: string;
  price?: number;
  meta?: string;
  state: "work" | "ok" | "err" | "skip";
  message: string;
  new_url?: string;
}

export function RipubblicaView({
  job,
  events,
  lastDryRun,
  lastDryRunAt,
  onStartRepublish,
  onStopJob,
}: RipubblicaViewProps) {
  const [mode, setMode] = useState<"dry" | "real">("dry");
  const [onlyText, setOnlyText] = useState("");
  const [limitText, setLimitText] = useState("");
  const [armed, setArmed] = useState(false);
  const [selectedDryIds, setSelectedDryIds] = useState<Set<string>>(new Set());

  const selectableDry = useMemo(
    () => lastDryRun.filter((d) => !d.skippable && d.status === "scraped (dry-run)"),
    [lastDryRun],
  );

  useEffect(() => {
    setSelectedDryIds(new Set(selectableDry.map((d) => d.id)));
  }, [lastDryRunAt, selectableDry.length]);

  useEffect(() => {
    setArmed(false);
  }, [mode, onlyText, limitText]);

  const isRepublishing = job?.status === "running" && job.kind === "republish";
  const anyRunning = job?.status === "running";

  const live = useMemo(() => {
    if (!job || job.kind !== "republish") return null;
    let total = 0;
    let dryRun = Boolean(job.params.dry_run);
    let countdown = 0;
    const items = new Map<string, RackItem>();
    const logs: string[] = [];

    for (const ev of events) {
      if (ev.type === "log") logs.push(String(ev.payload.message || ""));
      if (ev.type === "delay") countdown = Number(ev.payload.remaining || 0);
      if (ev.type === "republish_total") {
        total = Number(ev.payload.total || 0);
        dryRun = Boolean(ev.payload.dry_run);
        logs.push(`Trovati ${total} annunci.`);
      }
      if (ev.type === "republish_item") {
        const id = String(ev.payload.id || "");
        const prev = items.get(id);
        const parts = [
          ev.payload.catalog_name ? String(ev.payload.catalog_name) : "",
          ev.payload.brand ? String(ev.payload.brand) : "",
          ev.payload.size ? `Taglia ${ev.payload.size}` : "",
          ev.payload.photo_count ? `${ev.payload.photo_count} foto` : "",
        ].filter(Boolean);
        const next: RackItem = {
          id,
          title: ev.payload.title ? String(ev.payload.title) : prev?.title,
          price: typeof ev.payload.price === "number" ? ev.payload.price : prev?.price,
          meta: parts.length ? parts.join(" · ") : prev?.meta,
          state: (ev.payload.state as RackItem["state"]) || prev?.state || "work",
          message: String(ev.payload.message || prev?.message || ""),
          new_url: ev.payload.new_url ? String(ev.payload.new_url) : prev?.new_url,
        };
        items.set(id, next);
        logs.push(`[${id}] ${next.title || ""} — ${next.message}`);
      }
    }

    const list = Array.from(items.values());
    const done = list.filter((i) => i.state !== "work").length;
    const ok = list.filter((i) => i.state === "ok").length;
    const err = list.filter((i) => i.state === "err").length;
    const pct = total > 0 ? Math.round((done / total) * 100) : isRepublishing ? 8 : 0;
    return { total, done, ok, err, dryRun, pct, countdown, list, logs };
  }, [job, events, isRepublishing]);

  const failedIds = useMemo(
    () => (live ? live.list.filter((i) => i.state === "err").map((i) => i.id) : []),
    [live],
  );

  function parseOnlyIds(raw: string): string[] {
    return raw
      .replace(/[\s;]+/g, ",")
      .split(",")
      .map((s) => s.trim())
      .filter((s) => /^\d+$/.test(s));
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (mode === "real" && !armed) {
      setArmed(true);
      return;
    }
    setArmed(false);
    const only = parseOnlyIds(onlyText);
    const limit = /^\d+$/.test(limitText.trim()) ? parseInt(limitText.trim(), 10) : null;
    onStartRepublish({
      dry_run: mode === "dry",
      limit,
      only: only.length ? only : null,
    });
  }

  function toggleDryId(id: string) {
    setSelectedDryIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function loadSelectedDryIntoForm() {
    const ids = Array.from(selectedDryIds);
    if (!ids.length) return;
    setOnlyText(ids.join(", "));
    setLimitText("");
    setMode("real");
    setArmed(true);
  }

  return (
    <div className="space-y-6">
      <header className="space-y-3">
        <div>
          <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
            {live && live.total > 0 ? `${live.done} di ${live.total}` : "Ripubblica il guardaroba"}
          </h1>
          <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
            {live && live.total > 0
              ? live.dryRun
                ? isRepublishing
                  ? "Controllo in corso: nessun annuncio viene modificato."
                  : "Controllo completato: seleziona qui sotto quali annunci ripubblicare."
                : `${live.ok} ripubblicati, ${live.err} con errori${isRepublishing ? ", lavoro in corso" : ""}.`
              : "Ogni annuncio viene ricreato come nuovo, poi il vecchio viene cancellato. Venduti e riservati vengono saltati."}
          </p>
        </div>

        <SeamProgress
          percent={live?.pct ?? 0}
          active={isRepublishing}
          countdown={live?.countdown}
        />
      </header>

      <div className="grid gap-6 lg:grid-cols-[310px_1fr] lg:items-start">
        {/* Controls */}
        <form onSubmit={handleSubmit} className="paper-card p-5 space-y-5 lg:sticky lg:top-6">
          <fieldset className="space-y-2.5">
            <legend className="field-label">Cosa fare</legend>
            <label
              className="flex cursor-pointer items-start gap-3 rounded-lg border p-3"
              style={{
                borderColor: mode === "dry" ? "var(--thread)" : "var(--line)",
                background: mode === "dry" ? "var(--thread-soft)" : "var(--surface)",
              }}
            >
              <input
                type="radio"
                name="repub-mode"
                checked={mode === "dry"}
                onChange={() => setMode("dry")}
                className="mt-1"
                style={{ accentColor: "var(--thread)" }}
              />
              <div>
                <div className="text-sm font-bold">Solo controllo (dry-run)</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Legge gli annunci e crea la lista selezionabile. Non cambia nulla.
                </p>
              </div>
            </label>

            <label
              className="flex cursor-pointer items-start gap-3 rounded-lg border p-3"
              style={{
                borderColor: mode === "real" ? "var(--err)" : "var(--line)",
                background: mode === "real" ? "var(--err-soft)" : "var(--surface)",
              }}
            >
              <input
                type="radio"
                name="repub-mode"
                checked={mode === "real"}
                onChange={() => setMode("real")}
                className="mt-1"
                style={{ accentColor: "var(--err)" }}
              />
              <div>
                <div className="text-sm font-bold">Ripubblica davvero</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Crea il nuovo annuncio, poi cancella il vecchio. Se un passaggio fallisce, il vecchio resta.
                </p>
              </div>
            </label>
          </fieldset>

          <div>
            <label className="field-label" htmlFor="repub-only">
              Solo questi annunci (ID)
            </label>
            <textarea
              id="repub-only"
              rows={3}
              className="field-input resize-y font-mono text-xs"
              placeholder="Vuoto = tutto il guardaroba"
              value={onlyText}
              onChange={(e) => setOnlyText(e.target.value)}
            />
          </div>

          <div>
            <label className="field-label" htmlFor="repub-limit">
              Al massimo (opzionale)
            </label>
            <input
              id="repub-limit"
              type="number"
              min={1}
              className="field-input tabular-nums"
              placeholder="tutti"
              value={limitText}
              onChange={(e) => setLimitText(e.target.value)}
            />
          </div>

          {armed && (
            <div
              className="flex items-start gap-2 rounded-lg p-3 text-xs font-bold"
              style={{ background: "var(--err-soft)", color: "var(--err)" }}
            >
              <ShieldAlert size={16} strokeWidth={1.75} className="mt-0.5 shrink-0" />
              <span>
                I vecchi annunci verranno cancellati solo dopo che il nuovo è online. Conferma per partire.
              </span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              disabled={anyRunning}
              className={`btn flex-1 ${armed ? "btn-danger" : "btn-primary"}`}
            >
              <RotateCw size={15} strokeWidth={1.75} />
              {armed
                ? "Conferma e ripubblica"
                : mode === "dry"
                  ? "Avvia controllo"
                  : "Ripubblica"}
            </button>
            {isRepublishing && (
              <button type="button" className="btn btn-ghost" onClick={onStopJob}>
                <Square size={14} strokeWidth={2} />
                Stop
              </button>
            )}
          </div>

          {!isRepublishing && failedIds.length > 0 && (
            <button
              type="button"
              className="btn btn-ghost btn-sm w-full"
              onClick={() => {
                setOnlyText(failedIds.join(", "));
                setLimitText("");
                setMode("real");
              }}
            >
              Carica solo i {failedIds.length} falliti
            </button>
          )}
        </form>

        {/* Interactive Dry-Run Selector + Hang-Tag Feed */}
        <div className="space-y-6">
          {/* Selectable Dry-Run Checklist */}
          {lastDryRun.length > 0 && !isRepublishing && (
            <section className="paper-card p-5 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h2 className="font-display text-lg font-bold">
                    Annunci letti nell&apos;ultimo controllo ({selectableDry.length} pronti)
                  </h2>
                  <p className="text-xs" style={{ color: "var(--muted)" }}>
                    Aggiornato: {formatRelativeDate(lastDryRunAt)} — seleziona quali vuoi ripubblicare davvero.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className="btn btn-subtle btn-sm"
                    onClick={() =>
                      setSelectedDryIds(
                        selectedDryIds.size === selectableDry.length
                          ? new Set()
                          : new Set(selectableDry.map((d) => d.id)),
                      )
                    }
                  >
                    {selectedDryIds.size === selectableDry.length ? (
                      <>
                        <SquareCheck size={14} strokeWidth={1.75} /> Deseleziona
                      </>
                    ) : (
                      <>
                        <CheckSquare size={14} strokeWidth={1.75} /> Seleziona tutti
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={selectedDryIds.size === 0 || anyRunning}
                    onClick={loadSelectedDryIntoForm}
                  >
                    Prepara {selectedDryIds.size} selezionati
                  </button>
                </div>
              </div>

              <ul className="space-y-2">
                {lastDryRun.map((item) => {
                  const disabled = Boolean(item.skippable || item.status !== "scraped (dry-run)");
                  const checked = selectedDryIds.has(item.id);
                  return (
                    <li
                      key={item.id}
                      className="flex items-start gap-3 rounded-lg border p-3"
                      style={{
                        borderColor: checked && !disabled ? "var(--thread)" : "var(--line)",
                        background: disabled ? "var(--surface)" : "var(--tag)",
                        opacity: disabled ? 0.65 : 1,
                      }}
                    >
                      <input
                        type="checkbox"
                        disabled={disabled}
                        checked={checked && !disabled}
                        onChange={() => toggleDryId(item.id)}
                        className="mt-1 h-4 w-4 shrink-0"
                        style={{ accentColor: "var(--thread)" }}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline justify-between gap-3">
                          <span className="font-display truncate text-sm font-bold">
                            {item.title || `Annuncio ${item.id}`}
                          </span>
                          <span className="tabular-nums shrink-0 text-sm font-bold">
                            {item.price ? formatEuro(item.price) : "—"}
                          </span>
                        </div>
                        <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                          ID {item.id}
                          {item.catalog_name ? ` · ${item.catalog_name}` : ""}
                          {item.brand ? ` · ${item.brand}` : ""}
                          {item.size ? ` · ${item.size}` : ""}
                          {item.photo_count ? ` · ${item.photo_count} foto` : ""}
                        </p>
                        {disabled && (
                          <p className="mt-0.5 text-xs font-bold" style={{ color: "var(--muted)" }}>
                            {item.status}
                          </p>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {/* Live Hang-Tag Rack */}
          {live && live.list.length > 0 ? (
            <section className="space-y-3" aria-live="polite">
              <ul className="space-y-3">
                {live.list.map((t) => (
                  <li key={t.id} className="hang-tag" data-state={t.state}>
                    <div className="flex items-baseline justify-between gap-3">
                      <h3 className="font-display text-base font-bold">
                        {t.title || `Annuncio ${t.id}`}
                      </h3>
                      {t.price !== undefined && t.price > 0 && (
                        <span className="tabular-nums shrink-0 text-sm font-bold">
                          {formatEuro(t.price)}
                        </span>
                      )}
                    </div>
                    <p
                      className="mt-1 text-sm"
                      style={{
                        color:
                          t.state === "ok"
                            ? "var(--ok)"
                            : t.state === "err"
                              ? "var(--err)"
                              : "var(--muted)",
                      }}
                    >
                      {t.message}
                      {t.new_url && (
                        <>
                          {" "}
                          <a
                            href={t.new_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 font-bold underline"
                            style={{ color: "var(--thread)" }}
                          >
                            Apri il nuovo
                            <ExternalLink size={12} strokeWidth={1.75} />
                          </a>
                        </>
                      )}
                    </p>
                    {t.meta && (
                      <p className="mt-1.5 text-xs" style={{ color: "var(--muted)" }}>
                        {t.meta}
                      </p>
                    )}
                  </li>
                ))}
              </ul>

              {live.logs.length > 0 && (
                <details className="paper-panel p-3.5 text-sm">
                  <summary className="cursor-pointer font-bold" style={{ color: "var(--muted)" }}>
                    Log dettagliato ({live.logs.length} righe)
                  </summary>
                  <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap font-mono text-xs">
                    {live.logs.join("\n")}
                  </pre>
                </details>
              )}
            </section>
          ) : lastDryRun.length === 0 ? (
            <div className="paper-panel p-8 text-center">
              <p className="font-display text-base font-bold">Nessuna ripubblicazione avviata</p>
              <p className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                Avvia prima <strong>Solo controllo</strong> per leggere i tuoi annunci da Vinted (sul display virtuale Xvfb di Oracle) e scegliere quali ripubblicare.
              </p>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
