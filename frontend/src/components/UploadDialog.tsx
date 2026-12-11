import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Camera, Loader2, Sparkles, Trash2, Upload, X } from "lucide-react";
import { api, ApiError } from "../api";
import type { InventoryItem, ServerConfig } from "../types";

interface UploadDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  config: ServerConfig;
  onUploaded: (item: InventoryItem, autoAnalyze: boolean) => void;
}

interface PreviewFile {
  file: File;
  url: string;
}

export function UploadDialog({ open, onOpenChange, config, onUploaded }: UploadDialogProps) {
  const [folder, setFolder] = useState("");
  const [previews, setPreviews] = useState<PreviewFile[]>([]);
  const [autoAnalyze, setAutoAnalyze] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) {
      previews.forEach((p) => URL.revokeObjectURL(p.url));
      setPreviews([]);
      setFolder("");
      setError(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  function addFiles(list: FileList | File[]) {
    const incoming = Array.from(list).filter((f) => f.size > 0);
    if (!incoming.length) return;
    setError(null);
    setPreviews((prev) => [
      ...prev,
      ...incoming.slice(0, Math.max(0, 10 - prev.length)).map((file) => ({
        file,
        url: URL.createObjectURL(file),
      })),
    ]);
  }

  function removeAt(idx: number) {
    setPreviews((prev) => {
      const target = prev[idx];
      if (target) URL.revokeObjectURL(target.url);
      return prev.filter((_, i) => i !== idx);
    });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!previews.length) {
      setError("Seleziona almeno una foto del capo.");
      return;
    }
    setUploading(true);
    setError(null);
    try {
      const res = await api.uploadPhotos(
        config,
        previews.map((p) => p.file),
        folder || undefined,
      );
      onUploaded(res.item, autoAnalyze);
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Errore durante il caricamento.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Dialog.Content
          className="fixed left-1/2 top-1/2 z-50 max-h-[90dvh] w-[min(94vw,560px)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto paper-card p-6 shadow-xl"
          style={{ background: "var(--tag)" }}
        >
          <div className="flex items-start justify-between gap-4">
            <div>
              <Dialog.Title className="font-display text-2xl font-extrabold">
                Aggiungi un nuovo capo
              </Dialog.Title>
              <Dialog.Description className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                Carica fino a 10 foto dal telefono o dal PC (JPG, PNG, WebP, HEIC iPhone).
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

          <form onSubmit={handleSubmit} className="mt-5 space-y-4">
            <div>
              <label className="field-label" htmlFor="upload-folder">
                Nome prodotto, codice a barre o QR/link (opzionale)
              </label>
              <input
                id="upload-folder"
                type="text"
                className="field-input"
                placeholder="es. Nike Air Force 1 07, 8001234567890 o https://..."
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
              />
              <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                Il server usa questo riferimento per cercare specifiche e prezzo di listino sul web.
              </p>
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                if (e.dataTransfer.files) addFiles(e.dataTransfer.files);
              }}
              onClick={() => inputRef.current?.click()}
              className="flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-7 text-center transition-colors"
              style={{
                borderColor: dragging ? "var(--thread)" : "var(--line-strong)",
                background: dragging ? "var(--thread-soft)" : "var(--surface)",
              }}
            >
              <input
                ref={inputRef}
                type="file"
                accept="image/*,.heic,.heif"
                multiple
                className="hidden"
                onChange={(e) => {
                  if (e.target.files) addFiles(e.target.files);
                  e.target.value = "";
                }}
              />
              <div
                className="mb-2.5 flex h-11 w-11 items-center justify-center rounded-full"
                style={{ background: "var(--tag)", border: "1px solid var(--line)" }}
              >
                <Camera size={20} strokeWidth={1.5} style={{ color: "var(--thread)" }} />
              </div>
              <p className="text-sm font-bold">Tocca per scegliere foto o trascinale qui</p>
              <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                Le foto HEIC vengono convertite automaticamente in JPEG sul server Oracle.
              </p>
            </div>

            {previews.length > 0 && (
              <div className="grid grid-cols-4 gap-2.5 sm:grid-cols-5">
                {previews.map((p, idx) => (
                  <div
                    key={`${p.file.name}-${idx}`}
                    className="group relative aspect-[4/5] overflow-hidden rounded-lg border"
                    style={{ borderColor: "var(--line)", background: "var(--surface)" }}
                  >
                    <img
                      src={p.url}
                      alt={p.file.name}
                      className="h-full w-full object-cover"
                    />
                    {idx === 0 && (
                      <span
                        className="absolute left-1.5 top-1.5 rounded px-1.5 py-0.5 text-[10px] font-bold"
                        style={{ background: "var(--ink)", color: "var(--paper)" }}
                      >
                        1
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        removeAt(idx);
                      }}
                      aria-label="Rimuovi foto"
                      className="absolute right-1 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-black/65 text-white"
                    >
                      <Trash2 size={12} strokeWidth={1.75} />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <label className="flex cursor-pointer items-center gap-2.5 text-sm">
              <input
                type="checkbox"
                checked={autoAnalyze}
                onChange={(e) => setAutoAnalyze(e.target.checked)}
                style={{ accentColor: "var(--thread)" }}
              />
              <span className="inline-flex items-center gap-1.5">
                <Sparkles size={15} strokeWidth={1.6} style={{ color: "var(--thread)" }} />
                Avvia subito l&apos;analisi Gemini AI dopo il caricamento
              </span>
            </label>

            {error && (
              <p className="text-sm font-bold" style={{ color: "var(--err)" }}>
                {error}
              </p>
            )}

            <div className="flex items-center justify-end gap-2 pt-2">
              <Dialog.Close asChild>
                <button type="button" className="btn btn-subtle btn-sm">
                  Annulla
                </button>
              </Dialog.Close>
              <button
                type="submit"
                className="btn btn-primary btn-sm"
                disabled={uploading || previews.length === 0}
              >
                {uploading ? (
                  <Loader2 size={15} className="animate-spin" />
                ) : (
                  <Upload size={15} strokeWidth={1.75} />
                )}
                Carica {previews.length > 0 ? `(${previews.length})` : ""}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
