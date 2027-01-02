import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Download,
  FolderSync,
  ImageDown,
  Loader2,
  Moon,
  Puzzle,
  Server,
  Sun,
  SunMoon,
} from "lucide-react";
import { api, ApiError } from "../api";
import type { JobRecord, OverviewResponse, ServerConfig, ThemeMode } from "../types";
import {
  formatRelativeDate,
  getInstalledExtensionVersion,
  isExtensionUpToDate,
  MIN_EXTENSION_VERSION,
} from "../utils";

interface ServerViewProps {
  config: ServerConfig;
  overview: OverviewResponse | null;
  job: JobRecord | null;
  theme: ThemeMode;
  onThemeChange: (t: ThemeMode) => void;
  onOpenConnection: () => void;
  onToggleWatcher: (enabled: boolean) => Promise<void>;
  onNotify: (msg: string, tone?: "ok" | "err") => void;
}

export function ServerView({
  config,
  overview,
  job,
  theme,
  onThemeChange,
  onOpenConnection,
  onToggleWatcher,
  onNotify,
}: ServerViewProps) {
  const [watcherBusy, setWatcherBusy] = useState(false);
  const [optBusy, setOptBusy] = useState(false);
  const [extVersion, setExtVersion] = useState<string>(() => getInstalledExtensionVersion());
  const [guideOpen, setGuideOpen] = useState(false);

  const anyRunning = job?.status === "running";
  const extUpToDate = isExtensionUpToDate(extVersion);

  useEffect(() => {
    const sync = () => setExtVersion(getInstalledExtensionVersion());
    sync();
    const timer = window.setTimeout(sync, 600);
    return () => window.clearTimeout(timer);
  }, []);

  async function handleOptimizePhotos() {
    setOptBusy(true);
    try {
      const res = await api.optimizePhotos(config, false);
      if (res.errors.length > 0 && res.optimized === 0) {
        onNotify(`Errore ottimizzazione foto: ${res.errors[0].error}`, "err");
      } else if (res.optimized > 0) {
        onNotify(
          `Ottimizzate ${res.optimized} foto (risparmiati ${(res.saved_bytes / 1e6).toFixed(1)} MB).`,
        );
      } else {
        onNotify(`Tutte le ${res.checked} foto rientrano già nei limiti Vinted.`);
      }
    } catch (e) {
      onNotify(
        e instanceof ApiError ? e.message : "Impossibile ottimizzare le foto su Oracle.",
        "err",
      );
    } finally {
      setOptBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Estensione &amp; Server Oracle
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Oracle gestisce Armadio, Syncthing, barcode e AI 24/7. Tutte le operazioni su Vinted girano nel tuo browser Chrome / Edge dal PC.
        </p>
      </header>

      <div className="grid gap-5 lg:grid-cols-2">
        {/* Browser Extension Card */}
        <section className="paper-card p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <span className="field-label mb-1">Estensione Chrome / Edge (PC)</span>
              <div className="flex items-center gap-2">
                {extUpToDate ? (
                  <>
                    <CheckCircle2 size={20} strokeWidth={1.75} style={{ color: "var(--ok)" }} />
                    <span className="font-display text-xl font-extrabold">
                      Attiva (v{extVersion})
                    </span>
                  </>
                ) : extVersion ? (
                  <>
                    <AlertCircle size={20} strokeWidth={1.75} style={{ color: "var(--warn)" }} />
                    <span className="font-display text-xl font-extrabold">
                      Aggiorna alla v{MIN_EXTENSION_VERSION}
                    </span>
                  </>
                ) : (
                  <>
                    <Puzzle size={20} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                    <span className="font-display text-xl font-extrabold">Non rilevata</span>
                  </>
                )}
              </div>
              <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                {extUpToDate
                  ? "Collegata alla PWA: pronta per Pubblica, Ripubblica e sincronizzazione Stile AI dal tuo browser."
                  : extVersion
                    ? `Rilevata v${extVersion}. Scarica la v${MIN_EXTENSION_VERSION} per sbloccare Ripubblica e Stile AI in locale.`
                    : "Nessun login Vinted su Oracle: installa l'estensione sul tuo PC per operare dal tuo IP domestico."}
              </p>
            </div>
          </div>

          <div
            className="rounded-lg border p-4 space-y-3"
            style={{ borderColor: "var(--line)", background: "var(--surface)" }}
          >
            <p className="text-xs leading-relaxed" style={{ color: "var(--muted)" }}>
              L&apos;estensione compila foto e campi su <code>vinted.it</code>, ripubblica annunci singoli o in coda dal tuo guardaroba e salva gli esempi di stile su Oracle. Il clic finale su <strong>Carica</strong> o <strong>Elimina</strong> resta sempre a te.
            </p>

            <a
              href={`${import.meta.env.BASE_URL}vinted-extension.zip`}
              download="vinted-guardaroba-extension.zip"
              className={`btn btn-sm w-full ${extUpToDate ? "btn-ghost" : "btn-primary"}`}
            >
              <Download size={14} strokeWidth={1.75} />
              {extUpToDate
                ? `Scarica estensione (.zip · v${MIN_EXTENSION_VERSION})`
                : extVersion
                  ? `Aggiorna estensione (.zip · v${MIN_EXTENSION_VERSION})`
                  : `Scarica estensione Chrome (.zip · v${MIN_EXTENSION_VERSION})`}
            </a>

            <button
              type="button"
              onClick={() => setGuideOpen((v) => !v)}
              className="flex w-full items-center justify-between text-xs font-bold hover:opacity-80"
              style={{ color: "var(--muted)" }}
            >
              <span>Come installarla o aggiornarla in 3 passi</span>
              <ChevronDown
                size={14}
                strokeWidth={2}
                className={guideOpen ? "rotate-180 transition-transform" : "transition-transform"}
              />
            </button>

            {guideOpen && (
              <ol
                className="list-decimal space-y-1 rounded-lg border pl-6 pr-3 py-2.5 text-xs"
                style={{
                  borderColor: "var(--line)",
                  background: "var(--paper)",
                  color: "var(--muted)",
                }}
              >
                <li>Estrai lo <code>.zip</code> sovrascrivendo la cartella dell&apos;estensione (es. in Documenti).</li>
                <li>
                  Apri <code>chrome://extensions</code> (o <code>edge://extensions</code>) e attiva <strong>Modalità sviluppatore</strong>.
                </li>
                <li>
                  La prima volta usa <strong>Carica estensione non pacchettizzata</strong>; per aggiornare premi l&apos;icona <strong>Ricarica</strong>.
                </li>
              </ol>
            )}
          </div>
        </section>

        {/* Oracle Server Connection & Diagnostics */}
        <section className="paper-card p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <span className="field-label mb-1">Endpoint Oracle (Tailscale)</span>
              <div className="flex items-center gap-2">
                <Server size={18} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                <span className="font-mono text-sm font-bold break-all">
                  {config.baseUrl || "Stesso host (locale)"}
                </span>
              </div>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={onOpenConnection}>
              Modifica
            </button>
          </div>

          {overview && (
            <dl className="grid grid-cols-2 gap-3 border-t pt-4 text-sm" style={{ borderColor: "var(--line)" }}>
              <div>
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Dominio Vinted</dt>
                <dd className="font-bold">{overview.config.domain}</dd>
              </div>
              <div>
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Modalità predefinita</dt>
                <dd className="font-bold">
                  {overview.config.default_mode === "publish" ? "Pubblica subito" : "Bozza"}
                </dd>
              </div>
              <div>
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Chiave Gemini AI</dt>
                <dd
                  className="font-bold"
                  style={{ color: overview.config.gemini_configured ? "var(--ok)" : "var(--err)" }}
                >
                  {overview.config.gemini_configured ? "Configurata" : "Mancante"}
                </dd>
              </div>
              <div>
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Ricerca visiva (0 token)</dt>
                <dd
                  className="font-bold"
                  style={{ color: overview.config.visual_search_configured ? "var(--ok)" : "var(--muted)" }}
                >
                  {overview.config.visual_search_providers?.length
                    ? overview.config.visual_search_providers.join(", ")
                    : "Solo Google Lens esterno"}
                </dd>
              </div>
              <div className="col-span-2">
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Cartella SYNC_DIR</dt>
                <dd className="font-mono text-xs break-all">
                  {overview.config.sync_dir}{" "}
                  <span style={{ color: overview.config.sync_dir_exists ? "var(--ok)" : "var(--warn)" }}>
                    ({overview.config.sync_dir_exists ? "presente" : "verrà creata al primo upload"})
                  </span>
                </dd>
              </div>
            </dl>
          )}

          {/* Vinted Photo Optimization */}
          <div
            className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"
            style={{ borderColor: "var(--line)" }}
          >
            <div className="min-w-0 flex-1">
              <span className="field-label mb-0.5">Ottimizzazione foto Vinted</span>
              <p className="text-xs" style={{ color: "var(--muted)" }}>
                Upload e invio all&apos;estensione riducono già in automatico foto HEIC o troppo grandi; usa questo comando per snellire subito i file presenti in <code>SYNC_DIR</code>.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-ghost btn-sm shrink-0"
              disabled={anyRunning || optBusy}
              onClick={handleOptimizePhotos}
            >
              {optBusy ? (
                <Loader2 size={14} className="animate-spin" />
              ) : (
                <ImageDown size={14} strokeWidth={1.75} />
              )}
              Ottimizza foto pesanti
            </button>
          </div>

          {/* Theme Switcher */}
          <div className="border-t pt-4" style={{ borderColor: "var(--line)" }}>
            <span className="field-label">Aspetto interfaccia</span>
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  { id: "system", label: "Sistema", Icon: SunMoon },
                  { id: "light", label: "Carta", Icon: Sun },
                  { id: "dark", label: "Ardesia", Icon: Moon },
                ] as const
              ).map(({ id, label, Icon }) => {
                const active = theme === id;
                return (
                  <button
                    key={id}
                    type="button"
                    onClick={() => onThemeChange(id)}
                    className="flex items-center justify-center gap-1.5 rounded-lg border py-2 text-xs font-bold transition-colors"
                    style={{
                      borderColor: active ? "var(--thread)" : "var(--line)",
                      background: active ? "var(--thread-soft)" : "var(--surface)",
                      color: active ? "var(--thread)" : "var(--ink)",
                    }}
                  >
                    <Icon size={14} strokeWidth={1.75} />
                    {label}
                  </button>
                );
              })}
            </div>
          </div>
        </section>
      </div>

      {/* Syncthing Automatic Watcher Card */}
      {overview?.watcher && (
        <section className="paper-card p-5 space-y-3">
          <div className="flex items-start justify-between gap-4">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <FolderSync size={18} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
                <h2 className="font-display text-lg font-bold">Auto-scansione Syncthing + Ricerca prodotto</h2>
              </div>
              <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                Puoi mettere tutte le foto direttamente dentro <code>SYNC_DIR</code> senza creare sottocartelle: l&apos;ultima foto con <strong>barcode/QR</strong> chiude e identifica il prodotto (0 token), mentre una <strong>foto scura col dito sull&apos;obiettivo</strong> chiude un articolo <strong>senza etichetta</strong> (scartando automaticamente la foto nera). Funzionano ancora anche le sottocartelle classiche.
              </p>
            </div>
            <button
              type="button"
              disabled={watcherBusy}
              className={`btn btn-sm shrink-0 ${overview.watcher.enabled ? "btn-primary" : "btn-ghost"}`}
              onClick={async () => {
                setWatcherBusy(true);
                try {
                  await onToggleWatcher(!overview.watcher!.enabled);
                } finally {
                  setWatcherBusy(false);
                }
              }}
            >
              {watcherBusy && <Loader2 size={13} className="animate-spin" />}
              {overview.watcher.enabled ? "Attivo" : "In pausa"}
            </button>
          </div>

          <div className="flex flex-wrap gap-x-6 gap-y-2 border-t pt-3 text-xs" style={{ borderColor: "var(--line)", color: "var(--muted)" }}>
            <span>
              Cartella osservata: <code className="font-mono font-bold" style={{ color: "var(--ink)" }}>{overview.watcher.sync_dir}</code>
            </span>
            {overview.watcher.last_triggered && (
              <span>
                Ultima auto-analisi: <strong style={{ color: "var(--ink)" }}>{overview.watcher.last_triggered.folders}</strong> ({formatRelativeDate(overview.watcher.last_triggered.at)})
              </span>
            )}
            {overview.watcher.settling_folders.length > 0 && (
              <span style={{ color: "var(--thread)" }}>
                In attesa di completamento sync: <strong>{overview.watcher.settling_folders.join(", ")}</strong>
              </span>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
