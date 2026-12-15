import { useEffect, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowRight, Check, CheckCircle2, Loader2, X } from "lucide-react";
import { api, ApiError } from "../api";
import type { ServerConfig, StandardizeItemsResponse } from "../types";

interface StandardizeDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  config: ServerConfig;
  onApplied: (updatedCount: number) => Promise<void>;
  onNotify?: (msg: string, tone?: "ok" | "err") => void;
}

export function StandardizeDialog({
  open,
  onOpenChange,
  config,
  onApplied,
  onNotify,
}: StandardizeDialogProps) {
  const [includeTitle, setIncludeTitle] = useState(true);
  const [includeDescription, setIncludeDescription] = useState(true);
  const [loading, setLoading] = useState(false);
  const [applying, setApplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<StandardizeItemsResponse | null>(null);
  const [selected, setSelected] = useState<string[]>([]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    async function loadPreview() {
      if (!includeTitle && !includeDescription) {
        setPreview({
          dry_run: true,
          checked: preview?.checked ?? 0,
          updated: 0,
          unchanged: preview?.checked ?? 0,
          tokens_used: 0,
          title_pattern: preview?.title_pattern ?? "Marca - Tipo Prodotto",
          changes: [],
        });
        setSelected([]);
        return;
      }
      setLoading(true);
      setError(null);
      try {
        const res = await api.standardizeItems(config, {
          dry_run: true,
          include_title: includeTitle,
          include_description: includeDescription,
        });
        if (cancelled) return;
        setPreview(res);
        setSelected(res.changes.map((c) => c.folder));
      } catch (e) {
        if (cancelled) return;
        setError(e instanceof ApiError ? e.message : "Impossibile calcolare l'anteprima.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    loadPreview();
    return () => {
      cancelled = true;
    };
  }, [open, config, includeTitle, includeDescription]);

  const changes = preview?.changes || [];
  const allSelected = changes.length > 0 && selected.length === changes.length;

  function toggleFolder(folder: string) {
    setSelected((prev) =>
      prev.includes(folder) ? prev.filter((f) => f !== folder) : [...prev, folder],
    );
  }

  function toggleAll() {
    if (allSelected) {
      setSelected([]);
    } else {
      setSelected(changes.map((c) => c.folder));
    }
  }

  async function handleApply() {
    if (selected.length === 0) return;
    setApplying(true);
    setError(null);
    try {
      const res = await api.standardizeItems(config, {
        dry_run: false,
        folders: selected,
        include_title: includeTitle,
        include_description: includeDescription,
      });
      await onApplied(res.updated);
      onOpenChange(false);
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : "Errore durante l'omologazione.";
      setError(msg);
      onNotify?.(msg, "err");
    } finally {
      setApplying(false);
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Dialog.Content
          className="fixed left-1/2 top-1/2 z-50 flex max-h-[86dvh] w-[min(94vw,640px)] -translate-x-1/2 -translate-y-1/2 flex-col paper-card p-5 sm:p-6 shadow-xl"
          style={{ background: "var(--tag)" }}
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <Dialog.Title className="font-display text-2xl font-extrabold">
                Omologa articoli in Armadio
              </Dialog.Title>
              <Dialog.Description className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                Allinea gli articoli non ancora pubblicati su Vinted al pattern{" "}
                <strong style={{ color: "var(--ink)" }}>
                  {preview?.title_pattern || "Marca - Tipo Prodotto"}
                </strong>{" "}
                (0 token).
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="Chiudi"
                className="rounded-full p-1.5 hover:opacity-75"
                style={{ color: "var(--muted)" }}
              >
                <X size={20} strokeWidth={1.5} />
              </button>
            </Dialog.Close>
          </div>

          {/* Options */}
          <div
            className="mt-4 flex flex-wrap items-center gap-4 rounded-lg border px-3.5 py-2.5 text-sm"
            style={{ borderColor: "var(--line)", background: "var(--surface)" }}
          >
            <label className="inline-flex cursor-pointer items-center gap-2 font-bold">
              <input
                type="checkbox"
                checked={includeTitle}
                onChange={(e) => setIncludeTitle(e.target.checked)}
                className="h-4 w-4 accent-[var(--thread)]"
              />
              Titoli (Marca - Tipo Prodotto)
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2 font-bold">
              <input
                type="checkbox"
                checked={includeDescription}
                onChange={(e) => setIncludeDescription(e.target.checked)}
                className="h-4 w-4 accent-[var(--thread)]"
              />
              Descrizioni (struttura lineare + chiusura)
            </label>
          </div>

          {error && (
            <div
              className="mt-3 rounded-lg border px-3.5 py-2.5 text-sm"
              style={{
                borderColor: "var(--err)",
                background: "var(--err-soft)",
                color: "var(--err)",
              }}
            >
              {error}
            </div>
          )}

          {/* Body / Preview list */}
          <div className="mt-4 min-h-0 flex-1 overflow-y-auto">
            {loading ? (
              <div
                className="flex items-center justify-center gap-2 py-10 text-sm"
                style={{ color: "var(--muted)" }}
              >
                <Loader2 size={16} className="animate-spin" />
                Controllo articoli in Armadio...
              </div>
            ) : changes.length === 0 ? (
              <div
                className="flex flex-col items-center justify-center gap-2 rounded-xl border px-5 py-8 text-center"
                style={{ borderColor: "var(--line)", background: "var(--surface)" }}
              >
                <CheckCircle2 size={24} strokeWidth={1.75} style={{ color: "var(--ok)" }} />
                <p className="font-display text-base font-bold">
                  Tutti gli articoli sono già omologati
                </p>
                <p className="text-xs" style={{ color: "var(--muted)" }}>
                  {preview
                    ? `Controllati ${preview.checked} articoli non pubblicati: nessuna modifica necessaria.`
                    : "Nessuna modifica necessaria."}
                </p>
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between text-xs" style={{ color: "var(--muted)" }}>
                  <span>
                    <strong className="tabular-nums" style={{ color: "var(--ink)" }}>
                      {changes.length}
                    </strong>{" "}
                    su{" "}
                    <span className="tabular-nums">{preview?.checked ?? changes.length}</span>{" "}
                    articoli da aggiornare
                  </span>
                  <button
                    type="button"
                    onClick={toggleAll}
                    className="font-bold underline hover:opacity-80"
                    style={{ color: "var(--thread)" }}
                  >
                    {allSelected ? "Deseleziona tutti" : "Seleziona tutti"}
                  </button>
                </div>

                <ul className="space-y-2">
                  {changes.map((ch) => {
                    const checked = selected.includes(ch.folder);
                    return (
                      <li key={ch.folder}>
                        <label
                          className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors"
                          style={{
                            borderColor: checked ? "var(--thread)" : "var(--line)",
                            background: checked ? "var(--thread-soft)" : "var(--surface)",
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleFolder(ch.folder)}
                            className="mt-0.5 h-4 w-4 shrink-0 accent-[var(--thread)]"
                          />
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {ch.title_changed && (
                                <span
                                  className="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide"
                                  style={{ background: "var(--paper)", color: "var(--thread)" }}
                                >
                                  Titolo
                                </span>
                              )}
                              {ch.description_changed && (
                                <span
                                  className="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide"
                                  style={{ background: "var(--paper)", color: "var(--ok)" }}
                                >
                                  Descrizione
                                </span>
                              )}
                              <span
                                className="truncate font-mono text-[11px]"
                                style={{ color: "var(--muted)" }}
                              >
                                {ch.folder}
                              </span>
                            </div>

                            {ch.title_changed ? (
                              <div className="space-y-0.5 text-sm">
                                <div
                                  className="line-through opacity-70"
                                  style={{ color: "var(--muted)" }}
                                >
                                  {ch.old_title || "(senza titolo)"}
                                </div>
                                <div className="flex items-start gap-1.5 font-bold">
                                  <ArrowRight
                                    size={14}
                                    strokeWidth={2}
                                    className="mt-1 shrink-0"
                                    style={{ color: "var(--thread)" }}
                                  />
                                  <span>{ch.new_title}</span>
                                </div>
                              </div>
                            ) : (
                              <div className="text-sm font-bold">{ch.new_title || ch.old_title}</div>
                            )}
                          </div>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}
          </div>

          {/* Footer */}
          <div
            className="mt-5 flex flex-wrap items-center justify-end gap-2 border-t pt-4"
            style={{ borderColor: "var(--line)" }}
          >
            <Dialog.Close asChild>
              <button type="button" className="btn btn-subtle btn-sm" disabled={applying}>
                Chiudi
              </button>
            </Dialog.Close>
            {changes.length > 0 && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={applying || loading || selected.length === 0}
                onClick={handleApply}
              >
                {applying ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Check size={14} strokeWidth={2} />
                )}
                Omologa {selected.length} {selected.length === 1 ? "articolo" : "articoli"} (0 token)
              </button>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
