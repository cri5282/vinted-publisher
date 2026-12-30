import { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  CheckSquare,
  ChevronDown,
  Download,
  ExternalLink,
  Eye,
  Puzzle,
  Send,
  ShieldAlert,
  Square,
  SquareCheck,
} from "lucide-react";
import { resolveMediaUrl } from "../api";
import { PhotoLightbox, type LightboxPhoto } from "../components/PhotoLightbox";
import { SeamProgress } from "../components/SeamProgress";
import type {
  InventoryItem,
  JobEvent,
  JobRecord,
  OverviewResponse,
  ServerConfig,
} from "../types";
import {
  formatEuro,
  isHttpUrl,
  missingVintedFields,
  orderedItemPhotos,
  recommendedVintedFields,
} from "../utils";

interface PubblicaViewProps {
  config: ServerConfig;
  overview: OverviewResponse | null;
  items: InventoryItem[];
  job: JobRecord | null;
  events: JobEvent[];
  onStartPublish: (folders: string[], draft: boolean) => void;
  onStopJob: () => void;
  onSelectItem: (item: InventoryItem) => void;
}

interface PublishItemState {
  folder: string;
  title: string;
  price?: number;
  state: "work" | "ok" | "err";
  message: string;
  listing_id?: string;
  has_screenshot?: boolean;
}

export function PubblicaView({
  config,
  overview,
  items,
  job,
  events,
  onStartPublish,
  onStopJob,
  onSelectItem,
}: PubblicaViewProps) {
  const approvedItems = useMemo(
    () => items.filter((it) => it.status === "approved"),
    [items],
  );
  const draftItems = useMemo(
    () => items.filter((it) => it.status === "draft" && it.draft_screenshot_url),
    [items],
  );

  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [mode, setMode] = useState<"draft" | "publish">(
    overview?.config.default_mode === "publish" ? "publish" : "draft",
  );
  const [armed, setArmed] = useState(false);
  const [lightboxPhoto, setLightboxPhoto] = useState<LightboxPhoto | null>(null);
  const [extInstalled, setExtInstalled] = useState<boolean>(() =>
    typeof document !== "undefined" && Boolean(document.documentElement.dataset.vpExtension),
  );
  const [installGuideOpen, setInstallGuideOpen] = useState(false);

  useEffect(() => {
    const check = () => {
      setExtInstalled(Boolean(document.documentElement.dataset.vpExtension));
    };
    check();
    const timer = window.setTimeout(check, 600);
    return () => window.clearTimeout(timer);
  }, []);

  useEffect(() => {
    setSelected(new Set(approvedItems.map((i) => i.folder)));
  }, [approvedItems.length]);

  useEffect(() => {
    setArmed(false);
  }, [mode, selected.size]);

  const isPublishing = job?.status === "running" && job.kind === "publish";
  const anyRunning = job?.status === "running";

  const live = useMemo(() => {
    if (!job || job.kind !== "publish") return null;
    let total = 0;
    let countdown = 0;
    const map = new Map<string, PublishItemState>();
    for (const ev of events) {
      if (ev.type === "publish_total") total = Number(ev.payload.total || 0);
      if (ev.type === "delay") countdown = Number(ev.payload.remaining || 0);
      if (ev.type === "publish_item") {
        const folder = String(ev.payload.folder || "");
        map.set(folder, {
          folder,
          title: String(ev.payload.title || folder),
          price: typeof ev.payload.price === "number" ? ev.payload.price : undefined,
          state: (ev.payload.state as "work" | "ok" | "err") || "work",
          message: String(ev.payload.message || ""),
          listing_id: ev.payload.listing_id ? String(ev.payload.listing_id) : undefined,
          has_screenshot: Boolean(ev.payload.has_screenshot),
        });
      }
    }
    const list = Array.from(map.values());
    const done = list.filter((x) => x.state !== "work").length;
    const pct = total > 0 ? Math.round((done / total) * 100) : isPublishing ? 8 : 0;
    return { total, done, pct, countdown, list };
  }, [job, events, isPublishing]);

  function toggleOne(folder: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(folder)) next.delete(folder);
      else next.add(folder);
      return next;
    });
  }

  function handleLaunch() {
    const folders = approvedItems.filter((i) => selected.has(i.folder)).map((i) => i.folder);
    if (!folders.length) return;
    if (mode === "publish" && !armed) {
      setArmed(true);
      return;
    }
    setArmed(false);
    onStartPublish(folders, mode === "draft");
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Pubblica su Vinted
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Compila il modulo direttamente nel tuo Chrome già loggato (consigliato) oppure usa il server Oracle.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-[320px_1fr] lg:items-start">
        {/* Control Panel */}
        <div className="space-y-4 lg:sticky lg:top-6">
          {/* PC Browser Extension Card (Recommended) */}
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
                Consigliato
              </span>
            </div>

            <p className="text-xs leading-relaxed" style={{ color: "var(--muted)" }}>
              Compila foto e campi nel tuo Chrome già loggato su Vinted (zero blocchi IP) e lascia a te il clic finale su <strong>Carica</strong>.
            </p>

            {extInstalled ? (
              <div
                className="flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-bold"
                style={{ background: "var(--ok-soft)", color: "var(--ok)" }}
              >
                <CheckCircle2 size={14} strokeWidth={2} />
                Estensione Chrome attiva
              </div>
            ) : (
              <div className="space-y-2.5">
                <a
                  href={`${import.meta.env.BASE_URL}vinted-extension.zip`}
                  download="vinted-guardaroba-extension.zip"
                  className="btn btn-primary btn-sm w-full"
                >
                  <Download size={14} strokeWidth={1.75} />
                  Scarica estensione Chrome (.zip)
                </a>
                <button
                  type="button"
                  onClick={() => setInstallGuideOpen((v) => !v)}
                  className="flex w-full items-center justify-between text-xs font-bold hover:opacity-80"
                  style={{ color: "var(--muted)" }}
                >
                  <span>Come installarla in 3 passi</span>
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
                      Clicca <strong>Carica estensione non pacchettizzata</strong> e scegli la cartella estratta.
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

          {/* Existing Oracle Playwright Panel */}
          <section className="paper-card p-5 space-y-5">
            <h2 className="font-display text-sm font-bold" style={{ color: "var(--muted)" }}>
              Pubblicazione dal server Oracle
            </h2>
            <fieldset className="space-y-2.5">
              <legend className="field-label">Modalità</legend>

            <label
              className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors"
              style={{
                borderColor: mode === "draft" ? "var(--thread)" : "var(--line)",
                background: mode === "draft" ? "var(--thread-soft)" : "var(--surface)",
              }}
            >
              <input
                type="radio"
                name="pub-mode"
                checked={mode === "draft"}
                onChange={() => setMode("draft")}
                className="mt-1"
                style={{ accentColor: "var(--thread)" }}
              />
              <div>
                <div className="text-sm font-bold">Bozza (screenshot di controllo)</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Compila il modulo su Vinted e salva lo screenshot prima del click finale.
                </p>
              </div>
            </label>

            <label
              className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors"
              style={{
                borderColor: mode === "publish" ? "var(--err)" : "var(--line)",
                background: mode === "publish" ? "var(--err-soft)" : "var(--surface)",
              }}
            >
              <input
                type="radio"
                name="pub-mode"
                checked={mode === "publish"}
                onChange={() => setMode("publish")}
                className="mt-1"
                style={{ accentColor: "var(--err)" }}
              />
              <div>
                <div className="text-sm font-bold">Pubblica subito</div>
                <p className="mt-0.5 text-xs" style={{ color: "var(--muted)" }}>
                  Mette online gli annunci reali sul tuo profilo Vinted.
                </p>
              </div>
            </label>
          </fieldset>

          {armed && (
            <div
              className="flex items-start gap-2.5 rounded-lg p-3 text-xs font-bold"
              style={{ background: "var(--err-soft)", color: "var(--err)" }}
            >
              <ShieldAlert size={16} strokeWidth={1.75} className="mt-0.5 shrink-0" />
              <span>
                Confermi la pubblicazione reale di {selected.size}{" "}
                {selected.size === 1 ? "annuncio" : "annunci"} su Vinted?
              </span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={anyRunning || selected.size === 0}
              onClick={handleLaunch}
              className={`btn flex-1 ${armed ? "btn-danger" : "btn-primary"}`}
            >
              <Send size={15} strokeWidth={1.75} />
              {armed
                ? "Conferma pubblicazione"
                : mode === "draft"
                  ? `Genera bozze (${selected.size})`
                  : `Pubblica (${selected.size})`}
            </button>
            {isPublishing && (
              <button type="button" className="btn btn-ghost" onClick={onStopJob}>
                <Square size={14} strokeWidth={2} />
                Stop
              </button>
            )}
          </div>
          </section>
        </div>

        {/* Queue + Live Progress + Draft Screenshots */}
        <div className="space-y-6">
          {live && (
            <section className="paper-card p-5 space-y-4">
              <div className="flex items-baseline justify-between gap-3">
                <h2 className="font-display text-lg font-bold">
                  {isPublishing ? "Pubblicazione in corso" : "Ultima sessione di pubblicazione"}
                </h2>
                <span className="tabular-nums text-sm font-bold" style={{ color: "var(--muted)" }}>
                  {live.done} di {live.total}
                </span>
              </div>
              <SeamProgress
                percent={live.pct}
                active={isPublishing}
                label={isPublishing ? "Automazione Playwright sul server Oracle" : "Completato"}
                countdown={live.countdown}
              />

              <ul className="space-y-2.5">
                {live.list.map((entry) => (
                  <li key={entry.folder} className="hang-tag" data-state={entry.state}>
                    <div className="flex items-baseline justify-between gap-3">
                      <h3 className="font-display text-base font-bold">{entry.title}</h3>
                      {entry.price !== undefined && (
                        <span className="tabular-nums text-sm font-bold">
                          {formatEuro(entry.price)}
                        </span>
                      )}
                    </div>
                    <p
                      className="mt-1 text-sm"
                      style={{
                        color:
                          entry.state === "ok"
                            ? "var(--ok)"
                            : entry.state === "err"
                              ? "var(--err)"
                              : "var(--muted)",
                      }}
                    >
                      {entry.message}
                      {isHttpUrl(entry.listing_id) && (
                        <>
                          {" · "}
                          <a
                            href={entry.listing_id}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 font-bold underline"
                            style={{ color: "var(--thread)" }}
                          >
                            Apri su Vinted
                            <ExternalLink size={12} strokeWidth={1.75} />
                          </a>
                        </>
                      )}
                    </p>
                    {entry.state === "err" && (
                      <div className="mt-2 flex flex-wrap gap-2">
                        {(() => {
                          const it = items.find((i) => i.folder === entry.folder);
                          return (
                            <>
                              {it?.draft_screenshot_url && (
                                <button
                                  type="button"
                                  className="btn btn-ghost btn-sm"
                                  onClick={() =>
                                    setLightboxPhoto({
                                      url: it.draft_screenshot_url!,
                                      filename: `errore-${entry.folder}.png`,
                                      caption: `Modulo Vinted al momento dell'errore — ${entry.title}`,
                                    })
                                  }
                                >
                                  <Eye size={14} strokeWidth={1.75} />
                                  Vedi modulo
                                </button>
                              )}
                              {it && (
                                <button
                                  type="button"
                                  className="btn btn-subtle btn-sm"
                                  onClick={() => onSelectItem(it)}
                                >
                                  Correggi campi
                                </button>
                              )}
                            </>
                          );
                        })()}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {/* Approved Queue */}
          <section className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-display text-lg font-bold">
                Coda approvati ({approvedItems.length})
              </h2>
              {approvedItems.length > 0 && (
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  onClick={() =>
                    setSelected(
                      selected.size === approvedItems.length
                        ? new Set()
                        : new Set(approvedItems.map((i) => i.folder)),
                    )
                  }
                >
                  {selected.size === approvedItems.length ? (
                    <>
                      <SquareCheck size={14} strokeWidth={1.75} /> Deseleziona tutti
                    </>
                  ) : (
                    <>
                      <CheckSquare size={14} strokeWidth={1.75} /> Seleziona tutti
                    </>
                  )}
                </button>
              )}
            </div>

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
                  const checked = selected.has(item.folder);
                  const cover = orderedItemPhotos(item)[0];
                  const ld = item.listing_data;
                  return (
                    <li
                      key={item.folder}
                      className="paper-card flex items-center gap-3.5 p-3 transition-colors"
                      style={{
                        borderColor: checked ? "var(--thread)" : "var(--line)",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleOne(item.folder)}
                        aria-label={`Seleziona ${ld?.title || item.folder}`}
                        className="h-4 w-4 shrink-0"
                        style={{ accentColor: "var(--thread)" }}
                      />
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
                      <div className="flex shrink-0 flex-col gap-1.5 sm:flex-row sm:items-center">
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
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Draft Screenshots Gallery */}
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
