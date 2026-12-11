import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  ExternalLink,
  ImagePlus,
  Loader2,
  QrCode,
  RotateCcw,
  Save,
  ScanBarcode,
  Search,
  SkipForward,
  Sparkles,
  Star,
  Trash2,
  X,
  ZoomIn,
} from "lucide-react";
import { api, ApiError, downloadMediaFile, resolveMediaUrl } from "../api";
import type { InventoryItem, ListingData, ServerConfig, TemplatesConfig } from "../types";
import {
  formatEuro,
  isHttpUrl,
  orderedItemPhotos,
  VINTED_CONDITIONS,
  VINTED_GENDERS,
} from "../utils";
import { PhotoLightbox, type LightboxPhoto } from "./PhotoLightbox";
import { StatusBadge } from "./StatusBadge";

function lookupKindLabel(kind: string): string {
  if (kind === "NO_LABEL") return "Senza etichetta";
  if (kind === "QR_URL") return "Link QR verificato";
  if (kind === "QR_CODE") return "Codice QR verificato";
  if (kind === "PRODUCT_NAME") return "Ricerca web verificata";
  return `${kind} verificato`;
}

interface ItemEditorDrawerProps {
  item: InventoryItem | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  config: ServerConfig;
  templates: TemplatesConfig | null;
  busy: boolean;
  onUpdated: (item: InventoryItem) => void;
  onAnalyzeSingle: (folder: string, productType?: string | null) => void;
  onResearchBarcode: (folder: string, barcode: string, productType?: string | null) => void;
  onNotify: (msg: string, tone?: "ok" | "err") => void;
}

const EMPTY_LISTING: ListingData = {
  title: "",
  description: "",
  category_path: [],
  brand: "",
  size: "",
  condition: "Ottime condizioni",
  color: "",
  material: "",
  gender: "",
  price: 0,
  photo_order: [],
  product_type: "",
};

export function ItemEditorDrawer({
  item,
  open,
  onOpenChange,
  config,
  templates,
  busy,
  onUpdated,
  onAnalyzeSingle,
  onResearchBarcode,
  onNotify,
}: ItemEditorDrawerProps) {
  const [form, setForm] = useState<ListingData>(EMPTY_LISTING);
  const [categoryText, setCategoryText] = useState("");
  const [priceText, setPriceText] = useState("");
  const [barcodeInput, setBarcodeInput] = useState("");
  const [order, setOrder] = useState<number[]>([]);
  const [dragIdx, setDragIdx] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploadingMore, setUploadingMore] = useState(false);
  const [showScreenshot, setShowScreenshot] = useState(false);
  const [lightbox, setLightbox] = useState<{ photos: LightboxPhoto[]; index: number } | null>(null);
  const [downloadingFile, setDownloadingFile] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const addPhotosRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!item) return;
    const ld = item.listing_data ?? EMPTY_LISTING;
    setForm(ld);
    setCategoryText((ld.category_path || []).join(" > "));
    setPriceText(ld.price ? String(ld.price) : "");
    setBarcodeInput(
      item.barcode_info?.query ||
        item.barcode_info?.barcode ||
        item.detected_query ||
        item.detected_barcode ||
        "",
    );
    const ordered = orderedItemPhotos(item);
    setOrder(ordered.map((p) => p.index));
    setError(null);
    setShowScreenshot(false);
    setLightbox(null);
  }, [item]);

  async function handleDownloadPhoto(url: string, filename: string) {
    if (downloadingFile) return;
    setDownloadingFile(filename);
    try {
      await downloadMediaFile(config, url, filename);
      onNotify(`Download avviato: ${filename}`);
    } catch (e) {
      onNotify(e instanceof Error ? e.message : "Impossibile scaricare la foto.", "err");
    } finally {
      setDownloadingFile(null);
    }
  }

  if (!item) return null;

  const photosByIdx = new Map(item.photos.map((p) => [p.index, p]));
  const orderedPhotos = order
    .map((idx) => photosByIdx.get(idx))
    .filter((p): p is NonNullable<typeof p> => Boolean(p));

  function movePhoto(pos: number, delta: number) {
    const next = pos + delta;
    if (next < 0 || next >= order.length) return;
    setOrder((prev) => {
      const copy = [...prev];
      const [moved] = copy.splice(pos, 1);
      copy.splice(next, 0, moved);
      return copy;
    });
  }

  function makeCover(pos: number) {
    if (pos <= 0) return;
    setOrder((prev) => {
      const copy = [...prev];
      const [moved] = copy.splice(pos, 1);
      copy.unshift(moved);
      return copy;
    });
  }

  function handleDrop(targetPos: number) {
    if (dragIdx === null || dragIdx === targetPos) return;
    setOrder((prev) => {
      const copy = [...prev];
      const [moved] = copy.splice(dragIdx, 1);
      copy.splice(targetPos, 0, moved);
      return copy;
    });
    setDragIdx(null);
  }

  function buildPayload(): ListingData {
    const parsedPrice = parseFloat(priceText.replace(",", ".")) || 0;
    const catPath = categoryText
      .split(/[>,/]/)
      .map((s) => s.trim())
      .filter(Boolean);
    return {
      ...form,
      price: Math.max(0, Math.round(parsedPrice * 100) / 100),
      category_path: catPath,
      photo_order: order,
    };
  }

  async function saveWithStatus(nextStatus?: string, closeAfter = false) {
    if (!item) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.patchItem(config, item.folder, {
        status: nextStatus,
        listing_data: buildPayload(),
      });
      onUpdated(updated);
      onNotify(
        nextStatus === "approved"
          ? "Inserzione approvata e pronta per la pubblicazione."
          : nextStatus === "skipped"
            ? "Capo segnato come saltato."
            : "Modifiche salvate.",
      );
      if (closeAfter) onOpenChange(false);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Errore durante il salvataggio.");
    } finally {
      setSaving(false);
    }
  }

  async function handleReset() {
    if (!item) return;
    setSaving(true);
    setError(null);
    try {
      const res = await api.resetItem(config, item.folder);
      onUpdated(res.item);
      onNotify("Stato resettato: il capo torna tra i nuovi.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Errore durante il reset.");
    } finally {
      setSaving(false);
    }
  }

  async function handleAddMorePhotos(files: FileList | null) {
    if (!item || !files || !files.length) return;
    setUploadingMore(true);
    setError(null);
    try {
      const res = await api.addPhotos(config, item.folder, Array.from(files));
      onUpdated(res.item);
      onNotify(`Aggiunte ${res.uploaded} foto.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Errore upload foto.");
    } finally {
      setUploadingMore(false);
    }
  }

  async function handleDeletePhoto(filename: string) {
    if (!item) return;
    try {
      const res = await api.deletePhoto(config, item.folder, filename);
      onUpdated(res.item);
      onNotify("Foto rimossa.");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Impossibile rimuovere la foto.");
    }
  }

  const parsedBreadcrumbs = categoryText
    .split(/[>,/]/)
    .map((s) => s.trim())
    .filter(Boolean);

  return (
    <>
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Dialog.Content
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-2xl flex-col shadow-2xl"
          style={{
            background: "var(--paper)",
            borderLeft: "1px solid var(--line)",
          }}
        >
          {/* Sticky Header */}
          <div
            className="flex items-center justify-between gap-3 px-5 py-4"
            style={{ background: "var(--tag)", borderBottom: "1px solid var(--line)" }}
          >
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <Dialog.Title className="font-display truncate text-xl font-extrabold">
                  {form.title || item.folder}
                </Dialog.Title>
                <StatusBadge status={item.status} />
              </div>
              <Dialog.Description className="mt-0.5 flex items-center gap-3 text-xs" style={{ color: "var(--muted)" }}>
                <span className="truncate font-mono">{item.folder}</span>
                {isHttpUrl(item.listing_id) && (
                  <a
                    href={item.listing_id!}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-bold underline"
                    style={{ color: "var(--thread)" }}
                  >
                    Apri su Vinted
                    <ExternalLink size={12} strokeWidth={1.75} />
                  </a>
                )}
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="Chiudi editor"
                className="rounded-full p-2 hover:opacity-75"
                style={{ color: "var(--muted)" }}
              >
                <X size={20} strokeWidth={1.5} />
              </button>
            </Dialog.Close>
          </div>

          {/* Scrollable Body */}
          <div className="flex-1 overflow-y-auto px-5 py-5 space-y-6">
            {/* Photo Gallery with Reordering */}
            <section>
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <div>
                  <h3 className="font-display text-sm font-bold uppercase tracking-wider" style={{ color: "var(--muted)" }}>
                    Foto ({orderedPhotos.length})
                  </h3>
                  <p className="text-xs" style={{ color: "var(--muted)" }}>
                    Clicca su una foto per ingrandirla o scaricarla. Trascina o usa le frecce per ordinare.
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={uploadingMore}
                  onClick={() => addPhotosRef.current?.click()}
                >
                  {uploadingMore ? <Loader2 size={14} className="animate-spin" /> : <ImagePlus size={14} strokeWidth={1.75} />}
                  Aggiungi
                </button>
                <input
                  ref={addPhotosRef}
                  type="file"
                  accept="image/*,.heic,.heif"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    handleAddMorePhotos(e.target.files);
                    e.target.value = "";
                  }}
                />
              </div>

              {orderedPhotos.length === 0 ? (
                <div
                  className="rounded-lg border border-dashed p-6 text-center text-sm"
                  style={{ borderColor: "var(--line-strong)", color: "var(--muted)" }}
                >
                  Nessuna foto trovata nella cartella del server.
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                  {orderedPhotos.map((photo, pos) => (
                    <div
                      key={photo.filename}
                      draggable
                      onDragStart={() => setDragIdx(pos)}
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={() => handleDrop(pos)}
                      className="group relative overflow-hidden rounded-lg border"
                      style={{
                        borderColor: pos === 0 ? "var(--thread)" : "var(--line)",
                        background: "var(--tag)",
                      }}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setLightbox({
                            photos: orderedPhotos.map((p) => ({
                              url: p.url,
                              thumb_url: p.thumb_url,
                              filename: p.filename,
                            })),
                            index: pos,
                          })
                        }
                        aria-label={`Apri anteprima ${photo.filename}`}
                        className="relative block aspect-[4/5] w-full cursor-zoom-in overflow-hidden text-left"
                        style={{ background: "var(--surface)" }}
                      >
                        <img
                          src={resolveMediaUrl(config, photo.thumb_url)}
                          alt={photo.filename}
                          className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
                          loading="lazy"
                        />
                        <span
                          className="pointer-events-none absolute bottom-2 right-2 flex h-7 w-7 items-center justify-center rounded-full bg-black/60 text-white opacity-80 transition-opacity group-hover:opacity-100"
                          aria-hidden="true"
                        >
                          <ZoomIn size={14} strokeWidth={1.9} />
                        </span>
                      </button>

                      {pos === 0 && (
                        <span
                          className="pointer-events-none absolute left-2 top-2 rounded-full px-2 py-0.5 text-[11px] font-bold"
                          style={{ background: "var(--thread)", color: "var(--paper)" }}
                        >
                          Copertina
                        </span>
                      )}

                      <div
                        className="flex items-center justify-between gap-1 px-2 py-1.5"
                        style={{ borderTop: "1px solid var(--line)" }}
                      >
                        <div className="flex items-center gap-0.5">
                          <button
                            type="button"
                            disabled={pos === 0}
                            onClick={() => movePhoto(pos, -1)}
                            aria-label="Sposta a sinistra"
                            className="rounded p-1 disabled:opacity-30"
                            style={{ color: "var(--ink)" }}
                          >
                            <ArrowLeft size={14} strokeWidth={1.75} />
                          </button>
                          <button
                            type="button"
                            disabled={pos === orderedPhotos.length - 1}
                            onClick={() => movePhoto(pos, 1)}
                            aria-label="Sposta a destra"
                            className="rounded p-1 disabled:opacity-30"
                            style={{ color: "var(--ink)" }}
                          >
                            <ArrowRight size={14} strokeWidth={1.75} />
                          </button>
                          {pos > 0 && (
                            <button
                              type="button"
                              onClick={() => makeCover(pos)}
                              title="Imposta come copertina"
                              aria-label="Imposta come copertina"
                              className="rounded p-1"
                              style={{ color: "var(--thread)" }}
                            >
                              <Star size={14} strokeWidth={1.75} />
                            </button>
                          )}
                        </div>
                        <div className="flex items-center gap-0.5">
                          <button
                            type="button"
                            disabled={downloadingFile === photo.filename}
                            onClick={() => handleDownloadPhoto(photo.url, photo.filename)}
                            title="Scarica foto originale"
                            aria-label={`Scarica ${photo.filename}`}
                            className="rounded p-1 disabled:opacity-40"
                            style={{ color: "var(--ink)" }}
                          >
                            {downloadingFile === photo.filename ? (
                              <Loader2 size={14} className="animate-spin" />
                            ) : (
                              <Download size={14} strokeWidth={1.75} />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDeletePhoto(photo.filename)}
                            title="Sposta nel cestino"
                            aria-label="Sposta nel cestino"
                            className="rounded p-1"
                            style={{ color: "var(--err)" }}
                          >
                            <Trash2 size={14} strokeWidth={1.75} />
                          </button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {/* Barcode / QR / Product Deep Research Dossier */}
            <section className="paper-card p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  {(item.barcode_info?.kind || item.detected_query_kind) === "QR_URL" ||
                  (item.barcode_info?.kind || item.detected_query_kind) === "QR_CODE" ? (
                    <QrCode size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                  ) : (item.barcode_info?.kind || item.detected_query_kind) === "PRODUCT_NAME" ? (
                    <Search size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                  ) : (
                    <ScanBarcode size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                  )}
                  <h3 className="font-display text-sm font-bold">Ricerca prodotto (Barcode, QR o Nome)</h3>
                </div>
                {item.barcode_info?.found ? (
                  <span
                    className="rounded-full px-2.5 py-0.5 text-[11px] font-bold"
                    style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
                  >
                    {lookupKindLabel(item.barcode_info.kind)}
                  </span>
                ) : item.label_status === "none" || item.barcode_info?.kind === "NO_LABEL" ? (
                  <span
                    className="rounded-full px-2.5 py-0.5 text-[11px] font-bold"
                    style={{ background: "var(--warn-soft, var(--tag))", color: "var(--warn, var(--muted))" }}
                  >
                    Senza etichetta · da foto
                  </span>
                ) : null}
              </div>

              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  type="text"
                  className="field-input flex-1 py-2 text-sm"
                  placeholder="Barcode (EAN/ISBN), link/testo QR o nome prodotto (es. Sony WH-1000XM5)"
                  value={barcodeInput}
                  onChange={(e) => setBarcodeInput(e.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-ghost btn-sm shrink-0"
                  disabled={busy || !barcodeInput.trim()}
                  onClick={() => {
                    onResearchBarcode(item.folder, barcodeInput.trim(), form.product_type || null);
                    onOpenChange(false);
                  }}
                >
                  <Search size={14} strokeWidth={1.75} />
                  Cerca e rigenera
                </button>
              </div>

              {item.barcode_info?.found ? (
                <div
                  className="rounded-lg border p-3.5 space-y-2 text-sm"
                  style={{ borderColor: "var(--line)", background: "var(--surface)" }}
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <div className="font-display font-bold">
                      {item.barcode_info.product_name || item.barcode_info.barcode}
                    </div>
                    {item.barcode_info.retail_price_eur !== null &&
                      item.barcode_info.retail_price_eur > 0 && (
                        <span
                          className="tabular-nums rounded-full px-2.5 py-0.5 text-xs font-bold"
                          style={{ background: "var(--thread-soft)", color: "var(--thread)" }}
                        >
                          Listino nuovo: {formatEuro(item.barcode_info.retail_price_eur)}
                        </span>
                      )}
                  </div>
                  {(item.barcode_info.brand || item.barcode_info.model) && (
                    <p className="text-xs" style={{ color: "var(--muted)" }}>
                      {[item.barcode_info.brand, item.barcode_info.model, item.barcode_info.category_hint]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  )}
                  {item.barcode_info.specs.length > 0 && (
                    <ul className="list-disc space-y-0.5 pl-4 text-xs" style={{ color: "var(--ink)" }}>
                      {item.barcode_info.specs.slice(0, 6).map((sp, i) => (
                        <li key={i}>{sp}</li>
                      ))}
                    </ul>
                  )}
                  {item.barcode_info.sources.length > 0 && (
                    <div className="flex flex-wrap items-center gap-2 pt-1 text-xs">
                      {item.barcode_info.sources.slice(0, 4).map((s, i) => (
                        <a
                          key={i}
                          href={s.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 font-bold underline"
                          style={{ color: "var(--thread)" }}
                        >
                          {s.title}
                          <ExternalLink size={11} strokeWidth={1.75} />
                        </a>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-xs" style={{ color: "var(--muted)" }}>
                  {item.barcode_info?.kind === "NO_LABEL"
                    ? "Articolo senza etichetta/barcode: identificato in 1 sola chiamata Gemini dalle foto + ricerca web. Se vuoi rifinirlo, inserisci qui sopra nome prodotto o codice."
                    : item.barcode_info
                      ? `Nessun riscontro certo per "${item.barcode_info.query || item.barcode_info.barcode}": inserzione basata sulle foto.`
                      : "Se l'ultima foto ha un barcode/QR (o una foto scura per chiudere un articolo senza etichetta), viene elaborato in automatico."}
                </p>
              )}
            </section>

            {/* Draft Screenshot Preview if present */}
            {item.draft_screenshot_url && (
              <section className="paper-card p-4">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="font-display text-sm font-bold">Screenshot bozza Vinted</h3>
                    <p className="text-xs" style={{ color: "var(--muted)" }}>
                      Catturato prima del click finale di pubblicazione.
                    </p>
                  </div>
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => setShowScreenshot((s) => !s)}
                  >
                    {showScreenshot ? "Nascondi" : "Mostra screenshot"}
                  </button>
                </div>
                {showScreenshot && (
                  <button
                    type="button"
                    onClick={() =>
                      setLightbox({
                        photos: [
                          {
                            url: item.draft_screenshot_url!,
                            filename: `bozza-${item.folder}.png`,
                            caption: `Screenshot bozza · ${item.folder}`,
                          },
                        ],
                        index: 0,
                      })
                    }
                    className="mt-3 block w-full cursor-zoom-in overflow-hidden rounded-lg border text-left"
                    style={{ borderColor: "var(--line)" }}
                  >
                    <img
                      src={resolveMediaUrl(config, item.draft_screenshot_url)}
                      alt={`Screenshot bozza ${item.folder}`}
                      className="w-full"
                    />
                  </button>
                )}
              </section>
            )}

            {/* Listing Form Fields */}
            <section className="paper-card p-5 space-y-4">
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label className="field-label" htmlFor="ed-title">
                    Titolo inserzione
                  </label>
                  <input
                    id="ed-title"
                    type="text"
                    className="field-input"
                    value={form.title}
                    onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
                    placeholder="es. Maglione lana merino blu navy"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-price">
                    Prezzo (€)
                  </label>
                  <input
                    id="ed-price"
                    type="text"
                    inputMode="decimal"
                    className="field-input tabular-nums"
                    value={priceText}
                    onChange={(e) => setPriceText(e.target.value)}
                    placeholder="25.00"
                  />
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label className="field-label" htmlFor="ed-desc">
                    Descrizione
                  </label>
                  <span className="text-xs tabular-nums" style={{ color: "var(--muted)" }}>
                    {form.description.length} caratteri
                  </span>
                </div>
                <textarea
                  id="ed-desc"
                  rows={5}
                  className="field-input resize-y"
                  value={form.description}
                  onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
                  placeholder="Dettagli del capo, vestibilità, eventuali difetti..."
                />
              </div>

              <div>
                <label className="field-label" htmlFor="ed-cat">
                  Categoria Vinted (separata da &gt;)
                </label>
                <input
                  id="ed-cat"
                  type="text"
                  className="field-input"
                  value={categoryText}
                  onChange={(e) => setCategoryText(e.target.value)}
                  placeholder="Donna > Maglieria > Maglioni"
                />
                {parsedBreadcrumbs.length > 0 && (
                  <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
                    {parsedBreadcrumbs.map((c, idx) => (
                      <span
                        key={`${c}-${idx}`}
                        className="rounded-md px-2 py-0.5"
                        style={{ background: "var(--surface)", border: "1px solid var(--line)", color: "var(--ink)" }}
                      >
                        {c}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                {templates && templates.product_types.length > 0 && (
                  <div className="sm:col-span-2">
                    <label className="field-label" htmlFor="ed-ptype">
                      Pattern tipo di prodotto (per rigenerazione AI)
                    </label>
                    <select
                      id="ed-ptype"
                      className="field-input"
                      value={form.product_type || ""}
                      onChange={(e) => setForm((f) => ({ ...f, product_type: e.target.value }))}
                    >
                      <option value="">Automatico (rilevato da AI)</option>
                      {templates.product_types.map((pt) => (
                        <option key={pt.id} value={pt.id}>
                          {pt.label}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
                <div>
                  <label className="field-label" htmlFor="ed-brand">
                    Brand / Editore
                  </label>
                  <input
                    id="ed-brand"
                    type="text"
                    className="field-input"
                    value={form.brand}
                    onChange={(e) => setForm((f) => ({ ...f, brand: e.target.value }))}
                    placeholder="es. Nike, Zara, Mondadori, Sony"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-size">
                    Taglia / Formato
                  </label>
                  <input
                    id="ed-size"
                    type="text"
                    className="field-input"
                    value={form.size}
                    onChange={(e) => setForm((f) => ({ ...f, size: e.target.value }))}
                    placeholder="es. M, 42, EU 38, 100ml"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-condition">
                    Condizione
                  </label>
                  <select
                    id="ed-condition"
                    className="field-input"
                    value={form.condition}
                    onChange={(e) => setForm((f) => ({ ...f, condition: e.target.value }))}
                  >
                    <option value="">— Seleziona —</option>
                    {VINTED_CONDITIONS.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-gender">
                    Genere
                  </label>
                  <select
                    id="ed-gender"
                    className="field-input"
                    value={form.gender}
                    onChange={(e) => setForm((f) => ({ ...f, gender: e.target.value }))}
                  >
                    <option value="">— Non applicabile / Seleziona —</option>
                    {VINTED_GENDERS.map((g) => (
                      <option key={g} value={g}>
                        {g}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-color">
                    Colore
                  </label>
                  <input
                    id="ed-color"
                    type="text"
                    className="field-input"
                    value={form.color}
                    onChange={(e) => setForm((f) => ({ ...f, color: e.target.value }))}
                    placeholder="es. Blu, Nero, Beige"
                  />
                </div>
                <div>
                  <label className="field-label" htmlFor="ed-material">
                    Materiale
                  </label>
                  <input
                    id="ed-material"
                    type="text"
                    className="field-input"
                    value={form.material}
                    onChange={(e) => setForm((f) => ({ ...f, material: e.target.value }))}
                    placeholder="es. Cotone, Lana, Denim"
                  />
                </div>
              </div>

              {error && (
                <p className="text-sm font-bold" style={{ color: "var(--err)" }}>
                  {error}
                </p>
              )}
            </section>
          </div>

          {/* Sticky Footer Actions */}
          <div
            className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5 pb-safe"
            style={{ background: "var(--tag)", borderTop: "1px solid var(--line)" }}
          >
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                disabled={saving || busy}
                onClick={() => {
                  onAnalyzeSingle(item.folder, form.product_type || null);
                  onOpenChange(false);
                }}
              >
                <Sparkles size={14} strokeWidth={1.75} />
                Rianalizza AI
              </button>
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                disabled={saving}
                onClick={() => saveWithStatus("skipped", true)}
              >
                <SkipForward size={14} strokeWidth={1.75} />
                Salta
              </button>
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                disabled={saving}
                onClick={handleReset}
              >
                <RotateCcw size={14} strokeWidth={1.75} />
                Reset
              </button>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={saving}
                onClick={() => saveWithStatus(undefined, false)}
              >
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} strokeWidth={1.75} />}
                Salva
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={saving}
                onClick={() => saveWithStatus("approved", true)}
              >
                <Check size={15} strokeWidth={2} />
                Approva
              </button>
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
    <PhotoLightbox
      config={config}
      photos={lightbox?.photos ?? []}
      index={lightbox ? lightbox.index : null}
      onIndexChange={(idx) =>
        setLightbox((prev) => (idx === null || !prev ? null : { ...prev, index: idx }))
      }
      onNotify={onNotify}
    />
    </>
  );
}
