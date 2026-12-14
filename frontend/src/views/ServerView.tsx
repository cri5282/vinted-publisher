import { useState } from "react";
import {
  CheckCircle2,
  ExternalLink,
  FolderSync,
  ImageDown,
  Loader2,
  LogIn,
  Monitor,
  Moon,
  RefreshCw,
  Server,
  ShieldAlert,
  Sun,
  SunMoon,
  XCircle,
} from "lucide-react";
import { api, ApiError } from "../api";
import type {
  JobRecord,
  OverviewResponse,
  RemoteLoginStatus,
  ServerConfig,
  SessionInfo,
  ThemeMode,
} from "../types";
import { formatRelativeDate } from "../utils";

interface ServerViewProps {
  config: ServerConfig;
  overview: OverviewResponse | null;
  session: SessionInfo | null;
  remoteLogin: RemoteLoginStatus | null;
  job: JobRecord | null;
  theme: ThemeMode;
  onThemeChange: (t: ThemeMode) => void;
  onOpenConnection: () => void;
  onCheckSession: () => void;
  onToggleWatcher: (enabled: boolean) => Promise<void>;
  onSessionUpdated: (s: SessionInfo | null, rl: RemoteLoginStatus) => void;
  onNotify: (msg: string, tone?: "ok" | "err") => void;
}

export function ServerView({
  config,
  overview,
  session,
  remoteLogin,
  job,
  theme,
  onThemeChange,
  onOpenConnection,
  onCheckSession,
  onToggleWatcher,
  onSessionUpdated,
  onNotify,
}: ServerViewProps) {
  const [loginBusy, setLoginBusy] = useState(false);
  const [watcherBusy, setWatcherBusy] = useState(false);
  const [optBusy, setOptBusy] = useState(false);

  const checkingSession = job?.status === "running" && job.kind === "session-check";
  const anyRunning = job?.status === "running";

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

  async function handleStartRemoteLogin() {
    setLoginBusy(true);
    try {
      const res = await api.startRemoteLogin(config);
      onSessionUpdated(session, res.remote_login);
      onNotify("Browser di login avviato sul server Oracle.");
    } catch (e) {
      onNotify(e instanceof ApiError ? e.message : "Impossibile avviare il login remoto.", "err");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleCompleteRemoteLogin() {
    setLoginBusy(true);
    try {
      const res = await api.completeRemoteLogin(config);
      onSessionUpdated(res.session, res.remote_login);
      onNotify(
        res.session.logged_in
          ? "Sessione Vinted verificata e salvata."
          : "Login non ancora rilevato. Riprova se necessario.",
        res.session.logged_in ? "ok" : "err",
      );
    } catch (e) {
      onNotify(e instanceof ApiError ? e.message : "Errore verifica login.", "err");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleStopRemoteLogin() {
    setLoginBusy(true);
    try {
      const res = await api.stopRemoteLogin(config);
      onSessionUpdated(session, res.remote_login);
      onNotify("Sessione browser di login chiusa.");
    } catch (e) {
      onNotify(e instanceof ApiError ? e.message : "Errore chiusura login.", "err");
    } finally {
      setLoginBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <header>
        <h1 className="font-display text-3xl font-extrabold leading-tight sm:text-4xl">
          Sessione &amp; Server Oracle
        </h1>
        <p className="mt-1 text-sm sm:text-base" style={{ color: "var(--muted)" }}>
          Controlla la sessione Vinted, avvia il login remoto su Xvfb/noVNC e gestisci il collegamento Tailscale.
        </p>
      </header>

      <div className="grid gap-5 lg:grid-cols-2">
        {/* Vinted Session Card */}
        <section className="paper-card p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <span className="field-label mb-1">Sessione Vinted</span>
              <div className="flex items-center gap-2">
                {session?.logged_in ? (
                  <>
                    <CheckCircle2 size={20} strokeWidth={1.75} style={{ color: "var(--ok)" }} />
                    <span className="font-display text-xl font-extrabold">Sessione attiva</span>
                  </>
                ) : session ? (
                  <>
                    <XCircle size={20} strokeWidth={1.75} style={{ color: "var(--err)" }} />
                    <span className="font-display text-xl font-extrabold">Login richiesto</span>
                  </>
                ) : (
                  <span className="font-display text-xl font-extrabold">Non ancora verificata</span>
                )}
              </div>
              <p className="mt-1 text-xs" style={{ color: "var(--muted)" }}>
                {session
                  ? `Ultimo controllo: ${formatRelativeDate(session.checked_at)}${session.member_id ? ` · Member ID ${session.member_id}` : ""}`
                  : "Profilo persistente in ~/.vinted-publisher/browser-data/"}
              </p>
            </div>

            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={anyRunning || remoteLogin?.active}
              onClick={onCheckSession}
            >
              <RefreshCw
                size={14}
                strokeWidth={1.75}
                className={checkingSession ? "animate-spin" : ""}
              />
              Verifica
            </button>
          </div>

          {session?.error && (
            <p className="rounded-lg p-3 text-xs font-bold" style={{ background: "var(--err-soft)", color: "var(--err)" }}>
              {session.error}
            </p>
          )}

          {/* Remote Login Oracle (noVNC / Xvfb) */}
          <div
            className="rounded-lg border p-4 space-y-3"
            style={{ borderColor: "var(--line)", background: "var(--surface)" }}
          >
            <div className="flex items-center gap-2 text-sm font-bold">
              <Monitor size={16} strokeWidth={1.75} style={{ color: "var(--thread)" }} />
              Login remoto dal server Oracle
            </div>

            {!remoteLogin?.active ? (
              <>
                <p className="text-xs" style={{ color: "var(--muted)" }}>
                  Apre Chromium sul display virtuale Xvfb di Oracle e avvia on-demand <code>x11vnc</code> + <code>noVNC</code> in locale (protetto dietro Tailscale) per accedere a Vinted senza SSH.
                </p>
                {remoteLogin && remoteLogin.tools_missing.length > 0 && (
                  <div
                    className="flex items-start gap-2 rounded-md p-2.5 text-xs"
                    style={{ background: "var(--warn-soft)", color: "var(--warn)" }}
                  >
                    <ShieldAlert size={15} strokeWidth={1.75} className="mt-0.5 shrink-0" />
                    <span>
                      Sul server mancano: <strong>{remoteLogin.tools_missing.join(", ")}</strong>. Vedi <code>DEPLOY_ORACLE.md</code>.
                    </span>
                  </div>
                )}
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={loginBusy || anyRunning}
                  onClick={handleStartRemoteLogin}
                >
                  {loginBusy ? <Loader2 size={14} className="animate-spin" /> : <LogIn size={14} strokeWidth={1.75} />}
                  Avvia browser di login
                </button>
              </>
            ) : (
              <div className="space-y-3">
                <p className="text-xs font-bold" style={{ color: "var(--ok)" }}>
                  Browser di login aperto su {remoteLogin.display || "display locale"}.
                </p>
                {remoteLogin.novnc_url && (
                  <a
                    href={remoteLogin.novnc_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="btn btn-ghost btn-sm"
                  >
                    Apri schermata noVNC
                    <ExternalLink size={14} strokeWidth={1.75} />
                  </a>
                )}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={loginBusy}
                    onClick={handleCompleteRemoteLogin}
                  >
                    {loginBusy && <Loader2 size={14} className="animate-spin" />}
                    Ho completato il login
                  </button>
                  <button
                    type="button"
                    className="btn btn-subtle btn-sm"
                    disabled={loginBusy}
                    onClick={handleStopRemoteLogin}
                  >
                    Chiudi
                  </button>
                </div>
              </div>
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
                <dt className="text-xs" style={{ color: "var(--muted)" }}>Display Xvfb</dt>
                <dd className="font-mono text-xs font-bold">
                  {overview.config.display || "Non rilevato"}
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
                Upload e pubblicazione riducono già in automatico foto HEIC o troppo grandi; usa questo comando per snellire subito i file presenti in <code>SYNC_DIR</code>.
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
