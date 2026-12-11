import { useMemo, useState } from "react";
import {
  Camera,
  ExternalLink,
  FolderSync,
  Image as ImageIcon,
  QrCode,
  RefreshCw,
  ScanBarcode,
  Search,
  Sparkles,
  Square,
} from "lucide-react";
import { resolveMediaUrl } from "../api";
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
  onSelectItem: (item: InventoryItem) => void;
  onStartScan: (folders?: string[]) => void;
  onStopJob: () => void;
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

export function ArmadioView({
  config,
  overview,
  items,
  loading,
  job,
  events,
  onRefresh,
  onOpenUpload,
  onSelectItem,
  onStartScan,
  onStopJob,
}: ArmadioViewProps) {
  const [filter, setFilter] = useState<"all" | ItemStatus>("all");
  const [search, setSearch] = useState("");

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
    const map: Record<string, number> = { all: items.length };
    for (const it of items) {
      map[it.status] = (map[it.status] || 0) + 1;
      if (it.status === "pending") {
        map["new"] = (map["new"] || 0) + 1;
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
  }, [items, filter, search]);

  const newCount = counts["new"] || 0;
  const watcher = overview?.watcher;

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

        <div className="flex items-center gap-2">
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

      {/* Search + Filter Strip */}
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
              ? "Carica le foto direttamente dal telefono o sincronizza una cartella con Syncthing su SYNC_DIR."
              : "Prova a cambiare filtro di stato o a svuotare la ricerca."}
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
                              : "Pronto per analisi AI"}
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
                    ) : item.barcode_info?.found ? (
                      <p
                        className="mt-1 inline-flex max-w-full items-center gap-1 truncate text-[11px]"
                        style={{ color: "var(--ok)" }}
                      >
                        <Search size={12} strokeWidth={1.75} className="shrink-0" />
                        <span className="truncate">Ricerca web verificata</span>
                      </p>
                    ) : null}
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
    </div>
  );
}
