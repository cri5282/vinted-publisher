import { useMemo, useState } from "react";
import {
  Camera,
  Check,
  ExternalLink,
  FolderSync,
  Image as ImageIcon,
  Layers,
  ListChecks,
  Pause,
  Play,
  QrCode,
  RefreshCw,
  RotateCcw,
  ScanBarcode,
  Search,
  Sparkles,
  Square,
  Tag,
  Trash2,
  X,
  ZoomIn,
} from "lucide-react";
import { resolveMediaUrl } from "../api";
import { PhotoLightbox } from "../components/PhotoLightbox";
import { SeamProgress } from "../components/SeamProgress";
import { StatusBadge } from "../components/StatusBadge";
import type {
  InventoryItem,
  ItemStatus,
  JobEvent,
  JobRecord,
  OverviewResponse,
  ServerConfig,
} from "../types";
import { formatEuro, isHttpUrl, orderedItemPhotos } from "../utils";

interface ArmadioViewProps {
  config: ServerConfig;
  overview: OverviewResponse | null;
  items: InventoryItem[];
  loading: boolean;
  job: JobRecord | null;
  events: JobEvent[];
  onRefresh: () => void;
  onOpenUpload: () => void;
  onOpenStandardize: () => void;
  onSelectItem: (item: InventoryItem) => void;
  onStartScan: (folders?: string[]) => void;
  onStopJob: () => void;
  onProcessInbox: () => Promise<void>;
  onFlushInbox: (name?: string, filenames?: string[]) => Promise<void>;
  onDeleteInboxPhoto: (filename: string) => Promise<void>;
  onToggleWatcher: (enabled: boolean) => Promise<void>;
  onRestoreTrashPhoto: (filename: string) => Promise<void>;
  onDeleteTrashPhoto: (filename: string) => Promise<void>;
  onEmptyTrash: () => Promise<void>;
  onNotify?: (msg: string, tone?: "ok" | "err") => void;
}

const FILTERS: { key: "all" | ItemStatus; label: string }[] = [
  { key: "all", label: "Tutti" },
  { key: "new", label: "Nuovi" },
  { key: "analyzed", label: "Da rivedere" },
  { key: "approved", label: "Approvati" },
  { key: "draft", label: "Bozze" },
  { key: "published", label: "Pubblicati" },
  { key: "skipped", label: "Saltati" },
];

function itemHasLabel(it: InventoryItem): boolean {
  if (it.label_status === "barcode" || it.label_status === "qr") return true;
  if (it.label_status === "none") return false;
  return Boolean(
    it.detected_barcode ||
      it.detected_query_kind === "QR_URL" ||
      it.detected_query_kind === "QR_CODE",
  );
}

export function ArmadioView({
  config,
  overview,
  items,
  loading,
  job,
  events,
  onRefresh,
  onOpenUpload,
  onOpenStandardize,
  onSelectItem,
  onStartScan,
  onStopJob,
  onProcessInbox,
  onFlushInbox,
  onDeleteInboxPhoto,
  onToggleWatcher,
  onRestoreTrashPhoto,
  onDeleteTrashPhoto,
  onEmptyTrash,
  onNotify,
}: ArmadioViewProps) {
  const [filter, setFilter] = useState<"all" | ItemStatus>("all");
  const [labelFilter, setLabelFilter] = useState<"all" | "labeled" | "unlabeled">("all");
  const [search, setSearch] = useState("");
  const [inboxName, setInboxName] = useState("");
  const [selectedInbox, setSelectedInbox] = useState<string[]>([]);
  const [lastInboxAnchor, setLastInboxAnchor] = useState<string | null>(null);
  const [inboxBusy, setInboxBusy] = useState(false);
  const [inboxLightboxIdx, setInboxLightboxIdx] = useState<number | null>(null);
  const [trashOpen, setTrashOpen] = useState(false);
  const [trashBusy, setTrashBusy] = useState(false);
  const [confirmEmpty, setConfirmEmpty] = useState(false);
  const [trashLightboxIdx, setTrashLightboxIdx] = useState<number | null>(null);

  const isScanning = job?.status === "running" && job.kind === "scan";
  const anyRunning = job?.status === "running";

  const scanProgress = useMemo(() => {
    if (!job || job.kind !== "scan") return null;
    let total = 0;
    let done = 0;
    let current = "";
    let lastMsg = "";
    for (const ev of events) {
      if (ev.type === "scan_total") total = Number(ev.payload.total || 0);
      if (ev.type === "scan_item") {
        const st = String(ev.payload.state || "");
        current = String(ev.payload.folder || "");
        lastMsg = String(ev.payload.message || "");
        if (st === "ok" || st === "err") done += 1;
      }
    }
    const pct = total > 0 ? Math.round((done / total) * 100) : isScanning ? 12 : 0;
    return { total, done, current, lastMsg, pct };
  }, [job, events, isScanning]);

  const counts = useMemo(() => {
    const map: Record<string, number> = { all: items.length, labeled: 0, unlabeled: 0 };
    for (const it of items) {
      map[it.status] = (map[it.status] || 0) + 1;
      if (it.status === "pending") {
        map["new"] = (map["new"] || 0) + 1;
      }
      if (itemHasLabel(it)) {
        map.labeled += 1;
      } else {
        map.unlabeled += 1;
      }
    }
    return map;
  }, [items]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return items.filter((it) => {
      if (filter === "new") {
        if (it.status !== "new" && it.status !== "pending") return false;
      } else if (filter !== "all" && it.status !== filter) {
        return false;
      }
      if (labelFilter === "labeled" && !itemHasLabel(it)) return false;
      if (labelFilter === "unlabeled" && itemHasLabel(it)) return false;
      if (!q) return true;
      const title = (it.listing_data?.title || "").toLowerCase();
      const brand = (it.listing_data?.brand || "").toLowerCase();
      const barcode = (it.detected_barcode || it.barcode_info?.barcode || "").toLowerCase();
      const query = (it.detected_query || it.barcode_info?.query || "").toLowerCase();
      return (
        it.folder.toLowerCase().includes(q) ||
        title.includes(q) ||
        brand.includes(q) ||
        barcode.includes(q) ||
        query.includes(q)
      );
    });
  }, [items, filter, labelFilter, search]);

  const newCount = counts["new"] || 0;
  const standardizableCount = useMemo(
    () =>
      items.filter(
        (it) =>
          (it.status === "analyzed" || it.status === "approved" || it.status === "draft") &&
          Boolean(it.listing_data),
      ).length,
    [items],
  );
  const watcher = overview?.watcher;
  const inbox = overview?.inbox;
  const trash = overview?.trash;
  const trashCount = trash?.count || 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
            Armadio
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
            <span>
              <span className="tabular-nums font-bold" style={{ color: "var(--ink)" }}>
                {items.length}
              </span>{" "}
              {items.length === 1 ? "prodotto" : "prodotti"}
            </span>
            {overview?.counts.approved ? (
              <span>
                ·{" "}
                <span className="tabular-nums font-bold" style={{ color: "var(--thread)" }}>
                  {overview.counts.approved}
                </span>{" "}
                pronti da pubblicare
              </span>
            ) : null}
            {watcher?.enabled && (
              <span
                className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-bold"
                style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
                title={`Osserva automaticamente ${watcher.sync_dir}`}
              >
                <FolderSync size={12} strokeWidth={1.75} />
                {watcher.settling_folders.length > 0
                  ? `Sincronizzo ${watcher.settling_folders.length} cartelle...`
                  : "Auto-sync Syncthing"}
              </span>
            )}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-primary btn-sm sm:px-[18px] sm:py-[10px] sm:text-[0.9375rem]" onClick={onOpenUpload}>
            <Camera size={15} strokeWidth={1.75} />
            Carica foto
          </button>
          <button
            type="button"
            className="btn btn-ghost btn-sm sm:px-[18px] sm:py-[10px] sm:text-[0.9375rem]"
            disabled={anyRunning}
            onClick={() => onStartScan()}
          >
            <Sparkles size={15} strokeWidth={1.75} />
            Analizza{newCount > 0 ? ` (${newCount})` : ""}
          </button>
          {standardizableCount > 0 && (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              onClick={onOpenStandardize}
              title="Omologa titoli e descrizioni degli articoli non ancora pubblicati (0 token)"
            >
              <ListChecks size={15} strokeWidth={1.75} />
              Omologa
            </button>
          )}
          {(trashCount > 0 || trashOpen) && (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              style={
                trashOpen
                  ? { borderColor: "var(--err)", color: "var(--err)", background: "var(--err-soft)" }
                  : undefined
              }
              onClick={() => {
                setTrashOpen((v) => !v);
                setConfirmEmpty(false);
              }}
            >
              <Trash2 size={14} strokeWidth={1.75} />
              Cestino
              {trashCount > 0 && <span className="tabular-nums">({trashCount})</span>}
            </button>
          )}
          <button
            type="button"
            className="btn btn-subtle px-2.5 py-2"
            onClick={onRefresh}
            aria-label="Aggiorna elenco"
            title="Aggiorna"
          >
            <RefreshCw size={16} strokeWidth={1.75} className={loading ? "animate-spin" : ""} />
          </button>
        </div>
      </header>

      {/* Active Scan Banner */}
      {isScanning && scanProgress && (
        <section className="paper-card p-4 space-y-3">
          <div className="flex items-center justify-between gap-3">
            <div className="text-sm font-bold">
              Ricerca prodotto &amp; Analisi Gemini in corso
              {scanProgress.total > 0 && (
                <span className="ml-2 tabular-nums" style={{ color: "var(--muted)" }}>
                  {scanProgress.done} / {scanProgress.total}
                </span>
              )}
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onStopJob}>
              <Square size={13} strokeWidth={2} />
              Interrompi
            </button>
          </div>
          <SeamProgress
            percent={scanProgress.pct}
            active={true}
            label={
              scanProgress.lastMsg ||
              (scanProgress.current ? `Analizzo ${scanProgress.current}...` : "Scansione cartella SYNC_DIR...")
            }
          />
        </section>
      )}

      {/* Flat Inbox: Loose Waiting Photos Card */}
      {inbox && inbox.waiting_count > 0 && (() => {
        const availableSet = new Set(inbox.photos.map((p) => p.filename));
        const activeSelected = selectedInbox.filter((fn) => availableSet.has(fn));
        const togglePick = (fn: string, shiftKey = false) => {
          const clickedIdx = inbox.photos.findIndex((x) => x.filename === fn);
          const anchorIdx =
            shiftKey && lastInboxAnchor
              ? inbox.photos.findIndex((x) => x.filename === lastInboxAnchor)
              : -1;

          if (shiftKey && anchorIdx !== -1 && clickedIdx !== -1) {
            const start = Math.min(anchorIdx, clickedIdx);
            const end = Math.max(anchorIdx, clickedIdx);
            const rangeFiles = inbox.photos.slice(start, end + 1).map((x) => x.filename);
            setSelectedInbox((prev) => {
              const shouldSelect = lastInboxAnchor ? prev.includes(lastInboxAnchor) : true;
              if (shouldSelect) {
                const next = new Set(prev);
                for (const rf of rangeFiles) next.add(rf);
                return Array.from(next);
              }
              const toRemove = new Set(rangeFiles);
              return prev.filter((x) => !toRemove.has(x));
            });
            setLastInboxAnchor(fn);
            return;
          }

          setSelectedInbox((prev) =>
            prev.includes(fn) ? prev.filter((x) => x !== fn) : [...prev, fn],
          );
          setLastInboxAnchor(fn);
        };
        return (
          <section className="paper-card p-4 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Layers size={16} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                  <h2 className="font-display text-sm font-bold">
                    {inbox.waiting_count} foto in coda da raggruppare
                  </h2>
                  {inbox.syncing && (
                    <span
                      className="rounded-full px-2 py-0.5 text-[11px] font-bold"
                      style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
                    >
                      Syncthing in corso...
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  <strong>Tocca le foto di un prodotto</strong> (tieni premuto <strong>Shift</strong> per selezionare un intervallo consecutivo) e premi{" "}
                  <strong>Crea articolo</strong> — oppure usa <strong>Rileva codici</strong> per dividere in automatico.
                </p>
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                {watcher && (
                  <button
                    type="button"
                    className="btn btn-subtle btn-sm"
                    disabled={inboxBusy}
                    title={watcher.enabled ? "Metti in pausa l'auto-split mentre smisti foto vecchie" : "Riattiva auto-split automatico"}
                    onClick={async () => {
                      setInboxBusy(true);
                      try {
                        await onToggleWatcher(!watcher.enabled);
                      } finally {
                        setInboxBusy(false);
                      }
                    }}
                  >
                    {watcher.enabled ? <Pause size={13} strokeWidth={1.75} /> : <Play size={13} strokeWidth={1.75} />}
                    {watcher.enabled ? "Pausa auto" : "Riattiva auto"}
                  </button>
                )}
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  disabled={inboxBusy || inbox.syncing}
                  onClick={async () => {
                    setInboxBusy(true);
                    try {
                      await onProcessInbox();
                      setSelectedInbox([]);
                      setLastInboxAnchor(null);
                    } finally {
                      setInboxBusy(false);
                    }
                  }}
                >
                  <ScanBarcode size={14} strokeWidth={1.75} />
                  Rileva codici
                </button>
              </div>
            </div>

            <div className="grid grid-cols-4 gap-2 sm:grid-cols-6 md:grid-cols-8 select-none">
              {inbox.photos.map((p) => {
                const pickIdx = activeSelected.indexOf(p.filename);
                const isPicked = pickIdx !== -1;
                return (
                  <div
                    key={p.filename}
                    role="button"
                    tabIndex={0}
                    onMouseDown={(e) => {
                      if (e.shiftKey) e.preventDefault();
                    }}
                    onClick={(e) => togglePick(p.filename, e.shiftKey)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        togglePick(p.filename, e.shiftKey);
                      }
                    }}
                    className="relative aspect-[4/5] cursor-pointer overflow-hidden rounded-lg border-2 transition-all"
                    style={{
                      borderColor: isPicked ? "var(--thread)" : "var(--line)",
                      background: "var(--surface)",
                    }}
                  >
                    <img
                      src={resolveMediaUrl(config, p.thumb_url)}
                      alt={p.filename}
                      loading="lazy"
                      draggable={false}
                      className="h-full w-full object-cover"
                    />
                    <span
                      className="absolute left-1 top-1 flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-[10px] font-bold"
                      style={{
                        background: isPicked ? "var(--thread)" : "rgba(18, 24, 28, 0.55)",
                        color: "#fff",
                      }}
                    >
                      {isPicked ? <Check size={11} strokeWidth={2.5} /> : p.index + 1}
                    </span>
                    <button
                      type="button"
                      aria-label={`Ingrandisci ${p.filename}`}
                      title="Apri anteprima e download"
                      onClick={(e) => {
                        e.stopPropagation();
                        setInboxLightboxIdx(p.index);
                      }}
                      className="absolute bottom-1 right-1 flex h-6 w-6 items-center justify-center rounded-full bg-black/65 text-white hover:bg-black/85"
                    >
                      <ZoomIn size={12} strokeWidth={2.1} />
                    </button>
                    <button
                      type="button"
                      aria-label={`Sposta ${p.filename} nel cestino`}
                      title="Sposta nel cestino"
                      disabled={inboxBusy}
                      onClick={async (e) => {
                        e.stopPropagation();
                        setInboxBusy(true);
                        try {
                          await onDeleteInboxPhoto(p.filename);
                          setSelectedInbox((prev) => prev.filter((x) => x !== p.filename));
                          if (lastInboxAnchor === p.filename) setLastInboxAnchor(null);
                        } finally {
                          setInboxBusy(false);
                        }
                      }}
                      className="absolute right-1 top-1 flex h-5 w-5 items-center justify-center rounded-full bg-black/65 text-white hover:bg-black/85"
                    >
                      <X size={11} strokeWidth={2.2} />
                    </button>
                  </div>
                );
              })}
            </div>

            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <input
                type="text"
                className="field-input flex-1 py-2 text-xs sm:text-sm"
                placeholder="Opzionale: nome prodotto o codice (se vuoto legge eventuali barcode dalle foto)"
                value={inboxName}
                onChange={(e) => setInboxName(e.target.value)}
              />
              {activeSelected.length > 0 && (
                <button
                  type="button"
                  className="btn btn-subtle btn-sm shrink-0"
                  disabled={inboxBusy}
                  onClick={() => {
                    setSelectedInbox([]);
                    setLastInboxAnchor(null);
                  }}
                >
                  Deseleziona
                </button>
              )}
              <button
                type="button"
                className="btn btn-primary btn-sm shrink-0"
                disabled={inboxBusy || inbox.syncing}
                onClick={async () => {
                  setInboxBusy(true);
                  try {
                    await onFlushInbox(inboxName, activeSelected.length > 0 ? activeSelected : undefined);
                    setInboxName("");
                    setSelectedInbox([]);
                    setLastInboxAnchor(null);
                  } finally {
                    setInboxBusy(false);
                  }
                }}
              >
                <Sparkles size={14} strokeWidth={1.75} />
                {activeSelected.length > 0
                  ? `Crea articolo (${activeSelected.length} foto)`
                  : `Raggruppa tutte (${inbox.waiting_count})`}
              </button>
            </div>
          </section>
        );
      })()}

      {/* Sezione Cestino (SYNC_DIR/.trash) */}
      {trashOpen && (
        <section
          className="paper-card p-4 space-y-3"
          style={confirmEmpty ? { borderColor: "var(--err)" } : undefined}
        >
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <Trash2 size={16} strokeWidth={1.75} style={{ color: "var(--err)" }} />
                <h2 className="font-display text-sm font-bold">
                  Cestino ({trashCount} {trashCount === 1 ? "foto" : "foto"})
                </h2>
              </div>
              <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                Le foto nel cestino restano al sicuro finché non lo svuoti.{" "}
                <strong>Svuotando il cestino vengono eliminate definitivamente anche dal telefono</strong> (via Syncthing).
              </p>
            </div>

            <div className="flex shrink-0 flex-wrap items-center gap-1.5">
              {trashCount > 0 &&
                (!confirmEmpty ? (
                  <button
                    type="button"
                    className="btn btn-sm"
                    disabled={trashBusy}
                    style={{
                      background: "var(--err-soft)",
                      color: "var(--err)",
                      border: "1px solid var(--err)",
                    }}
                    onClick={() => setConfirmEmpty(true)}
                  >
                    <Trash2 size={13} strokeWidth={1.75} />
                    Svuota cestino
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn btn-subtle btn-sm"
                      disabled={trashBusy}
                      onClick={() => setConfirmEmpty(false)}
                    >
                      Annulla
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={trashBusy}
                      style={{ background: "var(--err)", color: "#ffffff" }}
                      onClick={async () => {
                        setTrashBusy(true);
                        try {
                          await onEmptyTrash();
                          setConfirmEmpty(false);
                          setTrashOpen(false);
                        } finally {
                          setTrashBusy(false);
                        }
                      }}
                    >
                      <Trash2 size={13} strokeWidth={1.75} />
                      Conferma elimina ({trashCount})
                    </button>
                  </>
                ))}
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                aria-label="Chiudi cestino"
                onClick={() => {
                  setTrashOpen(false);
                  setConfirmEmpty(false);
                }}
              >
                <X size={14} strokeWidth={1.75} />
              </button>
            </div>
          </div>

          {!trash || trash.photos.length === 0 ? (
            <p className="py-4 text-center text-xs" style={{ color: "var(--muted)" }}>
              Il cestino è vuoto.
            </p>
          ) : (
            <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-5 md:grid-cols-6">
              {trash.photos.map((p) => (
                <div
                  key={p.filename}
                  className="overflow-hidden rounded-lg border"
                  style={{ borderColor: "var(--line)", background: "var(--tag)" }}
                >
                  <button
                    type="button"
                    onClick={() => setTrashLightboxIdx(p.index)}
                    aria-label={`Anteprima ${p.original_name}`}
                    className="relative block aspect-[4/5] w-full cursor-zoom-in overflow-hidden"
                    style={{ background: "var(--surface)" }}
                  >
                    <img
                      src={resolveMediaUrl(config, p.thumb_url)}
                      alt={p.original_name}
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                    <span
                      className="pointer-events-none absolute bottom-1.5 right-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-black/60 text-white"
                      aria-hidden="true"
                    >
                      <ZoomIn size={12} strokeWidth={2} />
                    </span>
                  </button>
                  <div className="space-y-1 p-1.5">
                    <p
                      className="truncate text-[10px]"
                      style={{ color: "var(--muted)" }}
                      title={p.origin_folder ? `Da ${p.origin_folder}` : "Dalla coda"}
                    >
                      {p.origin_folder ? p.origin_folder : "Dalla coda"}
                    </p>
                    <div className="flex items-center justify-between gap-1">
                      <button
                        type="button"
                        disabled={trashBusy}
                        title="Ripristina foto"
                        onClick={async () => {
                          setTrashBusy(true);
                          try {
                            await onRestoreTrashPhoto(p.filename);
                          } finally {
                            setTrashBusy(false);
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-bold hover:opacity-80 disabled:opacity-40"
                        style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
                      >
                        <RotateCcw size={11} strokeWidth={2} />
                        Ripristina
                      </button>
                      <button
                        type="button"
                        disabled={trashBusy}
                        title="Elimina definitivamente (anche dal telefono)"
                        aria-label={`Elimina definitivamente ${p.original_name}`}
                        onClick={async () => {
                          setTrashBusy(true);
                          try {
                            await onDeleteTrashPhoto(p.filename);
                          } finally {
                            setTrashBusy(false);
                          }
                        }}
                        className="rounded p-1 hover:opacity-80 disabled:opacity-40"
                        style={{ color: "var(--err)" }}
                      >
                        <Trash2 size={13} strokeWidth={1.75} />
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Search + Filter Strip */}
      <div className="space-y-2.5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="no-scrollbar flex items-center gap-1.5 overflow-x-auto pb-0.5 lg:flex-wrap lg:overflow-visible">
            {FILTERS.map((f) => {
              const active = filter === f.key;
              const c = counts[f.key] || 0;
              return (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setFilter(f.key)}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-full px-3 py-1.5 text-[0.84rem] font-bold transition-colors"
                  style={{
                    background: active ? "var(--ink)" : "var(--tag)",
                    color: active ? "var(--paper)" : "var(--ink)",
                    border: `1px solid ${active ? "var(--ink)" : "var(--line)"}`,
                  }}
                >
                  <span>{f.label}</span>
                  <span className="tabular-nums text-xs opacity-75">{c}</span>
                </button>
              );
            })}
          </div>

          <div className="relative w-full shrink-0 lg:w-60">
            <Search
              size={15}
              strokeWidth={1.75}
              className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2"
              style={{ color: "var(--muted)" }}
            />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Cerca titolo, brand..."
              className="field-input py-2 pl-9 pr-3 text-sm"
            />
          </div>
        </div>

        {/* Con etichetta vs Senza etichetta quick filter */}
        {items.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="mr-1 font-bold" style={{ color: "var(--muted)" }}>
              Origine:
            </span>
            {(
              [
                { key: "all", label: "Tutti", count: items.length },
                { key: "labeled", label: "Con etichetta (Barcode/QR)", count: counts.labeled || 0 },
                { key: "unlabeled", label: "Senza etichetta", count: counts.unlabeled || 0 },
              ] as const
            ).map((opt) => {
              const active = labelFilter === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  onClick={() => setLabelFilter(opt.key)}
                  className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 font-bold transition-colors"
                  style={{
                    background: active ? "var(--thread-soft)" : "transparent",
                    color: active ? "var(--thread)" : "var(--muted)",
                    border: `1px solid ${active ? "var(--thread)" : "var(--line)"}`,
                  }}
                >
                  <span>{opt.label}</span>
                  <span className="tabular-nums opacity-80">{opt.count}</span>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Editorial 4:5 Portrait Grid */}
      {filtered.length === 0 ? (
        <div
          className="paper-panel flex flex-col items-center justify-center px-6 py-14 text-center"
        >
          <p className="font-display text-lg font-bold">
            {items.length === 0 ? "L'armadio è ancora vuoto" : "Nessun capo corrisponde ai filtri"}
          </p>
          <p className="mt-1 max-w-md text-sm" style={{ color: "var(--muted)" }}>
            {items.length === 0
              ? "Metti le foto nella cartella Syncthing (ultima foto = barcode/QR oppure dito sull'obiettivo) o caricale da qui."
              : "Prova a cambiare filtro di stato/etichetta o a svuotare la ricerca."}
          </p>
          {items.length === 0 && (
            <button type="button" className="btn btn-primary mt-5" onClick={onOpenUpload}>
              <Camera size={16} strokeWidth={1.75} />
              Carica il primo capo
            </button>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3.5 sm:grid-cols-3 lg:grid-cols-4">
          {filtered.map((item) => {
            const ordered = orderedItemPhotos(item);
            const cover = ordered[0];
            const ld = item.listing_data;
            return (
              <article
                key={item.folder}
                onClick={() => onSelectItem(item)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    onSelectItem(item);
                  }
                }}
                className="paper-card group flex cursor-pointer flex-col overflow-hidden text-left transition-transform hover:-translate-y-0.5"
              >
                <div
                  className="relative aspect-[4/5] w-full overflow-hidden"
                  style={{ background: "var(--surface)" }}
                >
                  {cover ? (
                    <img
                      src={resolveMediaUrl(config, cover.thumb_url)}
                      alt={ld?.title || item.folder}
                      loading="lazy"
                      className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
                    />
                  ) : (
                    <div
                      className="flex h-full w-full flex-col items-center justify-center gap-1.5 text-xs"
                      style={{ color: "var(--muted)" }}
                    >
                      <ImageIcon size={24} strokeWidth={1.25} />
                      <span>Nessuna foto</span>
                    </div>
                  )}

                  <div className="absolute left-2.5 top-2.5">
                    <StatusBadge status={item.status} />
                  </div>

                  {item.photo_count > 1 && (
                    <span
                      className="absolute bottom-2 right-2 rounded-full px-2 py-0.5 text-[11px] font-bold tabular-nums"
                      style={{ background: "rgba(20,25,30,0.72)", color: "#EEF1EC" }}
                    >
                      {item.photo_count} foto
                    </span>
                  )}
                </div>

                <div className="flex flex-1 flex-col justify-between gap-2 p-3">
                  <div>
                    <h2 className="font-display line-clamp-2 text-[0.95rem] font-bold leading-snug">
                      {ld?.title || item.folder}
                    </h2>
                    <p className="mt-0.5 truncate text-xs" style={{ color: "var(--muted)" }}>
                      {ld
                        ? [ld.brand, ld.size].filter(Boolean).join(" · ") || item.folder
                        : item.detected_barcode
                          ? "Codice a barre pronto per ricerca"
                          : item.detected_query_kind === "QR_URL" || item.detected_query_kind === "QR_CODE"
                            ? "QR code / link pronto per ricerca"
                            : item.detected_query_kind === "PRODUCT_NAME"
                              ? "Nome prodotto pronto per ricerca"
                              : "Senza etichetta · pronto per AI"}
                    </p>
                    {item.detected_barcode ? (
                      <p
                        className="mt-1 inline-flex max-w-full items-center gap-1 truncate font-mono text-[11px]"
                        style={{ color: item.barcode_info?.found ? "var(--ok)" : "var(--muted)" }}
                      >
                        <ScanBarcode size={12} strokeWidth={1.75} className="shrink-0" />
                        <span className="truncate">{item.detected_barcode}</span>
                      </p>
                    ) : item.detected_query &&
                      (item.detected_query_kind === "QR_URL" || item.detected_query_kind === "QR_CODE") ? (
                      <p
                        className="mt-1 inline-flex max-w-full items-center gap-1 truncate font-mono text-[11px]"
                        style={{ color: item.barcode_info?.found ? "var(--ok)" : "var(--muted)" }}
                      >
                        <QrCode size={12} strokeWidth={1.75} className="shrink-0" />
                        <span className="truncate">{item.detected_query}</span>
                      </p>
                    ) : item.label_status === "name" ? (
                      <p
                        className="mt-1 inline-flex max-w-full items-center gap-1 truncate text-[11px]"
                        style={{ color: item.barcode_info?.found ? "var(--ok)" : "var(--muted)" }}
                      >
                        <Search size={12} strokeWidth={1.75} className="shrink-0" />
                        <span className="truncate">
                          {item.barcode_info?.found ? "Da nome · verificato" : "Da nome cartella"}
                        </span>
                      </p>
                    ) : (
                      <p
                        className="mt-1 inline-flex max-w-full items-center gap-1 truncate text-[11px] font-bold"
                        style={{ color: "var(--warn, #b45309)" }}
                      >
                        <Tag size={11} strokeWidth={1.75} className="shrink-0" />
                        <span className="truncate">Senza etichetta</span>
                      </p>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <span className="tabular-nums text-sm font-bold">
                      {ld?.price ? formatEuro(ld.price) : "—"}
                    </span>
                    {isHttpUrl(item.listing_id) ? (
                      <a
                        href={item.listing_id!}
                        target="_blank"
                        rel="noopener noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="inline-flex items-center gap-1 text-xs font-bold hover:underline"
                        style={{ color: "var(--thread)" }}
                      >
                        Vinted
                        <ExternalLink size={12} strokeWidth={1.75} />
                      </a>
                    ) : item.status === "new" ? (
                      <button
                        type="button"
                        disabled={anyRunning}
                        onClick={(e) => {
                          e.stopPropagation();
                          onStartScan([item.folder]);
                        }}
                        className="inline-flex items-center gap-1 text-xs font-bold hover:underline disabled:opacity-40"
                        style={{ color: "var(--thread)" }}
                      >
                        <Sparkles size={12} strokeWidth={1.75} />
                        Analizza
                      </button>
                    ) : null}
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <PhotoLightbox
        config={config}
        photos={(inbox?.photos ?? []).map((p) => ({
          url: p.url,
          thumb_url: p.thumb_url,
          filename: p.filename,
        }))}
        index={inboxLightboxIdx}
        onIndexChange={setInboxLightboxIdx}
        onNotify={onNotify}
      />

      <PhotoLightbox
        config={config}
        photos={(trash?.photos ?? []).map((p) => ({
          url: p.url,
          thumb_url: p.thumb_url,
          filename: p.original_name || p.filename,
          caption: p.origin_folder ? `Cestino · da ${p.origin_folder}` : `Cestino · ${p.original_name}`,
        }))}
        index={trashLightboxIdx}
        onIndexChange={setTrashLightboxIdx}
        onNotify={onNotify}
      />
    </div>
  );
}
