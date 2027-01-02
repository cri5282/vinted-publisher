import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  Download,
  ExternalLink,
  Eye,
  Loader2,
  Puzzle,
} from "lucide-react";
import { resolveMediaUrl } from "../api";
import { PhotoLightbox, type LightboxPhoto } from "../components/PhotoLightbox";
import type { InventoryItem, ServerConfig } from "../types";
import {
  formatEuro,
  getInstalledExtensionVersion,
  isExtensionUpToDate,
  MIN_EXTENSION_VERSION,
  missingVintedFields,
  orderedItemPhotos,
  recommendedVintedFields,
} from "../utils";

interface PubblicaViewProps {
  config: ServerConfig;
  items: InventoryItem[];
  onSelectItem: (item: InventoryItem) => void;
  onMarkPublished: (folder: string) => Promise<void>;
}

export function PubblicaView({
  config,
  items,
  onSelectItem,
  onMarkPublished,
}: PubblicaViewProps) {
  const approvedItems = useMemo(
    () => items.filter((it) => it.status === "approved"),
    [items],
  );
  const draftItems = useMemo(
    () => items.filter((it) => it.status === "draft" && it.draft_screenshot_url),
    [items],
  );

  const [lightboxPhoto, setLightboxPhoto] = useState<LightboxPhoto | null>(null);
  const [extVersion, setExtVersion] = useState<string>(() => getInstalledExtensionVersion());
  const [installGuideOpen, setInstallGuideOpen] = useState(false);
  const [markingFolder, setMarkingFolder] = useState<string | null>(null);

  const extUpToDate = isExtensionUpToDate(extVersion);

  useEffect(() => {
    const check = () => setExtVersion(getInstalledExtensionVersion());
    check();
    const timer = window.setTimeout(check, 600);
    return () => window.clearTimeout(timer);
  }, []);

  async function handleMark(folder: string) {
    setMarkingFolder(folder);
    try {
      await onMarkPublished(folder);
    } finally {
      setMarkingFolder(null);
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Pubblica su Vinted
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Compila foto e campi direttamente nel tuo Chrome / Edge già loggato su Vinted, senza mai passare dall&apos;IP di Oracle.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[320px_1fr] lg:items-start">
        {/* PC Browser Extension Panel */}
        <div className="space-y-4 lg:sticky lg:top-6">
          <section className="paper-card p-5 space-y-3.5">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <Puzzle size={17} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                <h2 className="font-display text-base font-bold">Compila dal tuo PC</h2>
              </div>
              <span
                className="rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide"
                style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
              >
                Locale
              </span>
            </div>

            <p className="text-xs leading-relaxed" style={{ color: "var(--muted)" }}>
              Premi <strong>Compila su Vinted</strong> su un capo approvato: l&apos;estensione carica foto e campi nel tuo browser e ti lascia il clic finale su <strong>Carica</strong>, poi aggiorna lo stato a <em>Pubblicato</em>.
            </p>

            {extUpToDate ? (
              <div
                className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
                style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
              >
                <CheckCircle2 size={14} strokeWidth={2} />
                Estensione Chrome attiva (v{extVersion})
              </div>
            ) : (
              <div className="space-y-2.5">
                {extVersion && (
                  <div
                    className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
                    style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
                  >
                    <AlertCircle size={14} strokeWidth={2} />
                    Rilevata v{extVersion}: aggiorna alla v{MIN_EXTENSION_VERSION}
                  </div>
                )}
                <a
                  href={`${import.meta.env.BASE_URL}vinted-extension.zip`}
                  download="vinted-guardaroba-extension.zip"
                  className="btn btn-primary btn-sm w-full"
                >
                  <Download size={14} strokeWidth={1.75} />
                  {extVersion
                    ? `Aggiorna estensione (.zip · v${MIN_EXTENSION_VERSION})`
                    : `Scarica estensione Chrome (.zip · v${MIN_EXTENSION_VERSION})`}
                </a>
                <button
                  type="button"
                  onClick={() => setInstallGuideOpen((v) => !v)}
                  className="flex w-full items-center justify-between text-xs font-bold hover:opacity-80"
                  style={{ color: "var(--muted)" }}
                >
                  <span>Come installarla o aggiornarla in 3 passi</span>
                  <ChevronDown
                    size={14}
                    strokeWidth={2}
                    className={installGuideOpen ? "rotate-180 transition-transform" : "transition-transform"}
                  />
                </button>
                {installGuideOpen && (
                  <ol
                    className="list-decimal space-y-1 rounded-lg border pl-6 pr-3 py-2.5 text-xs"
                    style={{
                      borderColor: "var(--line)",
                      background: "var(--surface)",
                      color: "var(--muted)",
                    }}
                  >
                    <li>Estrai lo <code>.zip</code> in una cartella stabile (es. Documenti).</li>
                    <li>
                      Apri <code>chrome://extensions</code> e attiva <strong>Modalità sviluppatore</strong>.
                    </li>
                    <li>
                      Carica la cartella estratta (oppure premi <strong>Ricarica</strong> se stai aggiornando).
                    </li>
                  </ol>
                )}
              </div>
            )}

            <a
              href="https://www.vinted.it/items/new"
              target="_blank"
              rel="noopener noreferrer"
              className="btn btn-ghost btn-sm w-full"
            >
              Apri Vendi su Vinted
              <ExternalLink size={13} strokeWidth={1.75} />
            </a>
          </section>
        </div>

        {/* Approved Queue + Legacy Draft Screenshots */}
        <div className="space-y-6">
          <section className="space-y-3">
            <h2 className="font-display text-lg font-bold">
              Coda approvati ({approvedItems.length})
            </h2>

            {approvedItems.length === 0 ? (
              <div className="paper-panel p-8 text-center">
                <p className="font-display text-base font-bold">Nessun capo approvato in coda</p>
                <p className="mt-1 text-sm" style={{ color: "var(--muted)" }}>
                  Apri un capo analizzato nell&apos;Armadio, rivedi foto e dettagli e premi Approva.
                </p>
              </div>
            ) : (
              <ul className="space-y-2.5">
                {approvedItems.map((item) => {
                  const cover = orderedItemPhotos(item)[0];
                  const ld = item.listing_data;
                  const marking = markingFolder === item.folder;
                  return (
                    <li
                      key={item.folder}
                      className="paper-card flex flex-wrap items-center gap-3.5 p-3 transition-colors sm:flex-nowrap"
                    >
                      <div
                        className="h-16 w-14 shrink-0 overflow-hidden rounded-md border"
                        style={{ borderColor: "var(--line)", background: "var(--surface)" }}
                      >
                        {cover && (
                          <img
                            src={resolveMediaUrl(config, cover.thumb_url)}
                            alt={ld?.title || item.folder}
                            className="h-full w-full object-cover"
                          />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline justify-between gap-3">
                          <h3 className="font-display truncate text-base font-bold">
                            {ld?.title || item.folder}
                          </h3>
                          <span className="tabular-nums shrink-0 text-sm font-bold">
                            {formatEuro(ld?.price)}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-xs" style={{ color: "var(--muted)" }}>
                          {[
                            (ld?.category_path || []).join(" › "),
                            ld?.brand,
                            ld?.size,
                            ld?.condition,
                            ld?.color,
                            `${item.photo_count} foto`,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </p>
                        {(() => {
                          const missing = missingVintedFields(ld, item.photo_count);
                          const rec = recommendedVintedFields(ld);
                          if (!missing.length && !rec.length) return null;
                          return (
                            <p
                              className="mt-1 text-xs font-bold"
                              style={{ color: missing.length ? "var(--err)" : "var(--warn, #d9a441)" }}
                            >
                              {missing.length
                                ? `Obbligatori mancanti: ${missing.join(", ")} — clicca Modifica`
                                : `Potrebbero servire per questa categoria: ${rec.join(", ")}`}
                            </p>
                          );
                        })()}
                      </div>
                      <div className="flex w-full shrink-0 flex-wrap items-center gap-1.5 sm:w-auto sm:justify-end">
                        <a
                          href={`https://www.vinted.it/items/new#vp_folder=${encodeURIComponent(item.folder)}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="btn btn-primary btn-sm"
                          title="Apre Vinted e compila automaticamente foto e campi con l'estensione Chrome"
                        >
                          <Puzzle size={13} strokeWidth={1.75} />
                          Compila su Vinted
                        </a>
                        <button
                          type="button"
                          className="btn btn-subtle btn-sm"
                          onClick={() => onSelectItem(item)}
                        >
                          Modifica
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          disabled={marking}
                          onClick={() => handleMark(item.folder)}
                          title="Segna manualmente come pubblicato se hai già caricato l'annuncio"
                        >
                          {marking ? (
                            <Loader2 size={13} className="animate-spin" />
                          ) : (
                            <Check size={13} strokeWidth={2} />
                          )}
                          Segna pubblicato
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Legacy Draft Screenshots Gallery */}
          {draftItems.length > 0 && (
            <section className="space-y-3">
              <h2 className="font-display text-lg font-bold">
                Screenshot bozze salvati ({draftItems.length})
              </h2>
              <div className="grid gap-3 sm:grid-cols-2">
                {draftItems.map((item) => (
                  <div key={item.folder} className="paper-card flex items-center justify-between gap-3 p-3.5">
                    <div className="min-w-0">
                      <p className="font-display truncate text-sm font-bold">
                        {item.listing_data?.title || item.folder}
                      </p>
                      <p className="text-xs" style={{ color: "var(--muted)" }}>
                        Pronto per controllo visivo
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm shrink-0"
                      onClick={() =>
                        setLightboxPhoto({
                          url: item.draft_screenshot_url!,
                          filename: `bozza-${item.folder}.png`,
                          caption: item.listing_data?.title || item.folder,
                        })
                      }
                    >
                      <Eye size={14} strokeWidth={1.75} />
                      Apri
                    </button>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>

      <PhotoLightbox
        config={config}
        photos={lightboxPhoto ? [lightboxPhoto] : []}
        index={lightboxPhoto ? 0 : null}
        onIndexChange={(idx) => {
          if (idx === null) setLightboxPhoto(null);
        }}
      />
    </div>
  );
}
