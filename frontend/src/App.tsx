import { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  Palette,
  RefreshCw,
  RotateCw,
  Send,
  Server,
  Shirt,
  WifiOff,
} from "lucide-react";
import {
  api,
  ApiError,
  isHostedRemotely,
  loadServerConfig,
  streamJobs,
} from "./api";
import { ConnectionDialog } from "./components/ConnectionDialog";
import { ItemEditorDrawer } from "./components/ItemEditorDrawer";
import { StandardizeDialog } from "./components/StandardizeDialog";
import { UploadDialog } from "./components/UploadDialog";
import type {
  DryRunItem,
  InventoryItem,
  JobEvent,
  JobRecord,
  NavSection,
  OverviewResponse,
  RemoteLoginStatus,
  ServerConfig,
  SessionInfo,
  StyleResponse,
  TemplatesConfig,
  ThemeMode,
} from "./types";
import { ArmadioView } from "./views/ArmadioView";
import { PubblicaView } from "./views/PubblicaView";
import { RipubblicaView } from "./views/RipubblicaView";
import { ServerView } from "./views/ServerView";
import { StileView } from "./views/StileView";

const THEME_KEY = "vinted_publisher_theme_v1";

const NAV_ITEMS: { id: NavSection; label: string; Icon: typeof Shirt }[] = [
  { id: "armadio", label: "Armadio", Icon: Shirt },
  { id: "pubblica", label: "Pubblica", Icon: Send },
  { id: "ripubblica", label: "Ripubblica", Icon: RotateCw },
  { id: "stile", label: "Pattern", Icon: Palette },
  { id: "server", label: "Server", Icon: Server },
];

function applyTheme(mode: ThemeMode) {
  const root = document.documentElement;
  if (mode === "system") root.removeAttribute("data-theme");
  else root.setAttribute("data-theme", mode);
}

export function App() {
  const [section, setSection] = useState<NavSection>("armadio");
  const [config, setConfig] = useState<ServerConfig>(() => loadServerConfig());
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = localStorage.getItem(THEME_KEY) as ThemeMode | null;
    return saved === "light" || saved === "dark" || saved === "system" ? saved : "system";
  });

  const [overview, setOverview] = useState<OverviewResponse | null>(null);
  const [items, setItems] = useState<InventoryItem[]>([]);
  const [styleData, setStyleData] = useState<StyleResponse | null>(null);
  const [templates, setTemplates] = useState<TemplatesConfig | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [remoteLogin, setRemoteLogin] = useState<RemoteLoginStatus | null>(null);

  const [job, setJob] = useState<JobRecord | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const [lastDryRun, setLastDryRun] = useState<DryRunItem[]>([]);
  const [lastDryRunAt, setLastDryRunAt] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [connError, setConnError] = useState<{ message: string; isAuth: boolean } | null>(null);
  const [connOpen, setConnOpen] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [standardizeOpen, setStandardizeOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<InventoryItem | null>(null);
  const [toast, setToast] = useState<{ msg: string; tone: "ok" | "err" } | null>(null);
  const toastTimer = useRef<number | null>(null);

  useEffect(() => {
    applyTheme(theme);
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // ignore
    }
  }, [theme]);

  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, [section]);

  const notify = useCallback((msg: string, tone: "ok" | "err" = "ok") => {
    setToast({ msg, tone });
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 4000);
  }, []);

  const refreshAll = useCallback(async () => {
    if (isHostedRemotely() && !config.baseUrl) {
      setLoading(false);
      setConnError({
        message: "Configura l'URL HTTPS Tailscale del tuo server Oracle per iniziare.",
        isAuth: false,
      });
      return;
    }
    setLoading(true);
    try {
      const [ov, itRes, stRes, tplRes] = await Promise.all([
        api.overview(config),
        api.listItems(config),
        api.getStyle(config),
        api.getTemplates(config),
      ]);
      setOverview(ov);
      setItems(itRes.items);
      setStyleData(stRes);
      setTemplates(tplRes.templates);
      setSession(ov.last_session);
      setRemoteLogin(ov.remote_login);
      setConnError(null);
    } catch (e) {
      if (e instanceof ApiError) {
        setConnError({ message: e.message, isAuth: e.isAuth });
      } else {
        setConnError({ message: "Errore di connessione al server Oracle.", isAuth: false });
      }
    } finally {
      setLoading(false);
    }
  }, [config]);

  const lastAutoRefreshRef = useRef(0);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState !== "visible") return;
      if (Date.now() - lastAutoRefreshRef.current <= 3000) return;
      lastAutoRefreshRef.current = Date.now();
      refreshAll();
    };
    const onItemsChanged = (ev: Event) => {
      lastAutoRefreshRef.current = Date.now();
      refreshAll();
      const detail = (ev as CustomEvent<{ status?: string }>).detail;
      if (detail?.status === "published") {
        notify("Articolo aggiornato a Pubblicato.");
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("vp-items-changed", onItemsChanged);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("vp-items-changed", onItemsChanged);
    };
  }, [refreshAll, notify]);

  // Persistent authenticated SSE connection to Oracle backend
  useEffect(() => {
    if (isHostedRemotely() && !config.baseUrl) return;
    const controller = new AbortController();
    let reconnectTimer: number | null = null;

    const connect = () => {
      streamJobs(
        config,
        {
          onSnapshot: (snap) => {
            setJob(snap.job);
            setEvents(snap.events || []);
            setLastDryRun(snap.last_dry_run || []);
            setLastDryRunAt(snap.last_dry_run_at || null);
          },
          onEvent: (ev) => {
            if (ev.type === "job_started") {
              setJob(ev.payload.job as JobRecord);
              setEvents([ev]);
              return;
            }
            if (ev.type === "job_finished") {
              const finished = ev.payload.job as JobRecord;
              setJob(finished);
              setEvents((prev) => [...prev, ev]);
              if (finished.status === "failed" && finished.error) {
                notify(finished.error, "err");
              } else if (finished.status === "completed") {
                if (finished.kind === "republish" && finished.params?.dry_run && finished.summary?.results) {
                  setLastDryRun(finished.summary.results as DryRunItem[]);
                  setLastDryRunAt(finished.finished_at);
                }
                if (finished.kind === "session-check" && finished.summary) {
                  setSession(finished.summary as unknown as SessionInfo);
                }
                notify("Operazione completata.");
              }
              refreshAll();
              return;
            }
            if (ev.type === "session_result") {
              setSession(ev.payload as unknown as SessionInfo);
            }
            setEvents((prev) => [...prev, ev]);
          },
          onError: () => {
            if (!controller.signal.aborted) {
              reconnectTimer = window.setTimeout(connect, 4000);
            }
          },
        },
        controller.signal,
      );
    };

    connect();
    return () => {
      controller.abort();
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
    };
  }, [config, notify, refreshAll]);

  async function handleStartScan(folders?: string[], productType?: string | null) {
    try {
      await api.startScan(config, folders, { product_type: productType ?? null });
      notify(folders?.length ? "Ricerca barcode e analisi AI avviate." : "Scansione e analisi AI avviate.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile avviare la scansione.", "err");
    }
  }

  async function handleResearchBarcode(folder: string, barcode: string, productType?: string | null) {
    try {
      await api.researchBarcode(config, folder, {
        barcode,
        reanalyze: true,
        product_type: productType ?? null,
      });
      notify(`Ricerca approfondita per "${barcode}" avviata.`);
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Errore avvio ricerca prodotto.", "err");
    }
  }

  async function handleProcessInbox() {
    try {
      const res = await api.processInbox(config, true);
      if (res.syncing) {
        notify("Syncthing sta ancora sincronizzando le foto. Riprova tra qualche secondo.");
      } else if (res.created.length > 0) {
        notify(`Raggruppati ${res.created.length} articoli dalle foto in arrivo.`);
      } else {
        notify("Nessun barcode/QR o scatto separatore trovato nelle foto in attesa.");
      }
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Errore analisi foto in arrivo.", "err");
    }
  }

  async function handleFlushInbox(name?: string, filenames?: string[]) {
    try {
      const res = await api.flushInbox(config, {
        name: name?.trim() || null,
        filenames: filenames && filenames.length > 0 ? filenames : null,
        auto_scan: true,
      });
      const labelTxt = res.created.has_label && res.created.code ? ` · ${res.created.code}` : "";
      notify(`Creato articolo "${res.created.folder}" (${res.created.photo_count} foto${labelTxt}).`);
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile raggruppare le foto.", "err");
    }
  }

  async function handleDeleteInboxPhoto(filename: string) {
    try {
      await api.deleteInboxPhoto(config, filename);
      notify("Foto spostata nel cestino.");
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile spostare la foto nel cestino.", "err");
    }
  }

  async function handleRestoreTrashPhoto(filename: string) {
    try {
      const res = await api.restoreTrashPhoto(config, filename);
      notify(
        res.restored.restored_to
          ? `Foto ripristinata in "${res.restored.restored_to}".`
          : "Foto ripristinata nella coda.",
      );
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile ripristinare la foto.", "err");
    }
  }

  async function handleDeleteTrashPhoto(filename: string) {
    try {
      await api.deleteTrashPhoto(config, filename);
      notify("Foto eliminata definitivamente.");
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile eliminare la foto.", "err");
    }
  }

  async function handleEmptyTrash() {
    try {
      const res = await api.emptyTrash(config);
      notify(
        res.deleted_count === 1
          ? "Cestino svuotato: 1 foto eliminata definitivamente."
          : `Cestino svuotato: ${res.deleted_count} foto eliminate definitivamente.`,
      );
      await refreshAll();
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile svuotare il cestino.", "err");
    }
  }

  async function handleSaveTemplates(tpl: TemplatesConfig) {
    try {
      const res = await api.saveTemplates(config, tpl);
      setTemplates(res.templates);
      notify("Pattern e regole salvati.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile salvare i pattern.", "err");
    }
  }

  async function handleResetTemplates() {
    try {
      const res = await api.resetTemplates(config);
      setTemplates(res.templates);
      notify("Pattern predefiniti ripristinati.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile ripristinare i pattern.", "err");
    }
  }

  async function handleToggleWatcher(enabled: boolean) {
    try {
      const res = await api.toggleWatcher(config, enabled);
      setOverview((prev) => (prev ? { ...prev, watcher: res.watcher } : prev));
      notify(enabled ? "Auto-scansione Syncthing attivata." : "Auto-scansione Syncthing messa in pausa.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile cambiare stato watcher.", "err");
    }
  }

  async function handleStartPublish(folders: string[], draft: boolean) {
    try {
      await api.startPublish(config, folders, draft);
      notify(draft ? "Generazione bozze avviata." : "Pubblicazione su Vinted avviata.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile avviare la pubblicazione.", "err");
    }
  }

  async function handleStartRepublish(opts: {
    dry_run: boolean;
    limit?: number | null;
    only?: string[] | null;
  }) {
    try {
      await api.startRepublish(config, opts);
      notify(opts.dry_run ? "Controllo guardaroba avviato." : "Ripubblicazione avviata.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile avviare la ripubblicazione.", "err");
    }
  }

  async function handleStartFetchStyle() {
    try {
      await api.startFetchStyle(config);
      notify("Aggiornamento stile da Vinted avviato.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile aggiornare lo stile.", "err");
    }
  }

  async function handleCheckSession() {
    try {
      await api.checkSession(config);
      notify("Verifica sessione Vinted in corso...");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile verificare la sessione.", "err");
    }
  }

  async function handleStopJob() {
    try {
      await api.stopJob(config);
      notify("Interruzione richiesta.");
    } catch (e) {
      notify(e instanceof ApiError ? e.message : "Impossibile interrompere.", "err");
    }
  }

  const isOnline = !connError && overview !== null;
  const approvedCount = overview?.counts.approved ?? 0;

  return (
    <div className="min-h-dvh md:grid md:grid-cols-[232px_1fr]">
      {/* Desktop Quiet Atelier Sidebar */}
      <aside
        className="hidden md:flex md:flex-col md:justify-between md:sticky md:top-0 md:h-dvh p-5"
        style={{ background: "var(--surface)", borderRight: "1px solid var(--line)" }}
      >
        <div className="space-y-6">
          <div>
            <div className="font-display text-2xl font-extrabold tracking-tight">Guardaroba</div>
            <button
              type="button"
              onClick={() => setConnOpen(true)}
              className="mt-1.5 inline-flex items-center gap-2 text-xs font-bold hover:underline"
              style={{ color: isOnline ? "var(--ok)" : "var(--err)" }}
            >
              <span
                className="h-2 w-2 rounded-full"
                style={{ background: isOnline ? "var(--ok)" : "var(--err)" }}
              />
              {isOnline ? "Oracle connesso" : "Non connesso"}
            </button>
          </div>

          <nav aria-label="Navigazione principale" className="space-y-1">
            {NAV_ITEMS.map(({ id, label, Icon }) => {
              const active = section === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setSection(id)}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-sm font-bold transition-colors"
                  style={{
                    background: active ? "var(--thread-soft)" : "transparent",
                    color: active ? "var(--thread)" : "var(--ink)",
                  }}
                >
                  <span className="inline-flex items-center gap-2.5">
                    <Icon size={17} strokeWidth={1.6} />
                    {label}
                  </span>
                  {id === "pubblica" && approvedCount > 0 && (
                    <span
                      className="rounded-full px-2 py-0.5 text-[11px] tabular-nums"
                      style={{ background: "var(--thread)", color: "var(--paper)" }}
                    >
                      {approvedCount}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="space-y-3">
          {job?.status === "running" && (
            <div
              className="rounded-lg border p-3 text-xs"
              style={{ borderColor: "var(--thread)", background: "var(--thread-soft)", color: "var(--thread)" }}
            >
              <div className="font-bold">Attività in corso: {job.kind}</div>
              <p className="mt-0.5 opacity-85">Continua sul server Oracle anche se chiudi.</p>
            </div>
          )}
          <p className="text-xs" style={{ color: "var(--muted)" }}>
            {overview?.config.domain || "vinted.it"} · PWA
          </p>
        </div>
      </aside>

      {/* Mobile Top Header */}
      <div className="flex min-w-0 flex-col">
        <header
          className="sticky top-0 z-20 flex items-center justify-between px-4 py-3 md:hidden"
          style={{ background: "var(--surface)", borderBottom: "1px solid var(--line)" }}
        >
          <div className="flex items-center gap-2.5">
            <span className="font-display text-xl font-extrabold">Guardaroba</span>
            <button
              type="button"
              onClick={() => setConnOpen(true)}
              aria-label="Stato connessione Oracle"
              className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-bold"
              style={{
                background: isOnline ? "var(--ok-soft)" : "var(--err-soft)",
                color: isOnline ? "var(--ok)" : "var(--err)",
              }}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ background: isOnline ? "var(--ok)" : "var(--err)" }}
              />
              {isOnline ? "Oracle" : "Offline"}
            </button>
          </div>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => setUploadOpen(true)}
          >
            <Camera size={14} strokeWidth={1.75} />
            Carica
          </button>
        </header>

        {/* Main Content */}
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-28 pt-6 sm:px-6 md:px-10 md:pb-14 md:pt-9">
          {/* Connection / Tailscale Banner */}
          {connError && (
            <div
              className="mb-6 flex flex-col gap-3 rounded-xl border p-4 sm:flex-row sm:items-center sm:justify-between"
              style={{
                borderColor: "var(--err)",
                background: "var(--err-soft)",
                color: "var(--err)",
              }}
            >
              <div className="flex items-start gap-3">
                <WifiOff size={20} strokeWidth={1.75} className="mt-0.5 shrink-0" />
                <div className="text-sm">
                  <p className="font-bold">
                    {connError.isAuth
                      ? "Autenticazione richiesta"
                      : "Server Oracle non raggiungibile"}
                  </p>
                  <p className="mt-0.5 opacity-90">{connError.message}</p>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setConnOpen(true)}
                >
                  Imposta server
                </button>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={refreshAll}
                >
                  <RefreshCw size={14} strokeWidth={1.75} />
                  Riprova
                </button>
              </div>
            </div>
          )}

          {section === "armadio" && (
            <ArmadioView
              config={config}
              overview={overview}
              items={items}
              loading={loading}
              job={job}
              events={events}
              onRefresh={refreshAll}
              onOpenUpload={() => setUploadOpen(true)}
              onOpenStandardize={() => setStandardizeOpen(true)}
              onSelectItem={(it) => setEditingItem(it)}
              onStartScan={handleStartScan}
              onStopJob={handleStopJob}
              onProcessInbox={handleProcessInbox}
              onFlushInbox={handleFlushInbox}
              onDeleteInboxPhoto={handleDeleteInboxPhoto}
              onToggleWatcher={handleToggleWatcher}
              onRestoreTrashPhoto={handleRestoreTrashPhoto}
              onDeleteTrashPhoto={handleDeleteTrashPhoto}
              onEmptyTrash={handleEmptyTrash}
              onNotify={notify}
            />
          )}

          {section === "pubblica" && (
            <PubblicaView
              config={config}
              overview={overview}
              items={items}
              job={job}
              events={events}
              onStartPublish={handleStartPublish}
              onStopJob={handleStopJob}
              onSelectItem={(it) => setEditingItem(it)}
            />
          )}

          {section === "ripubblica" && (
            <RipubblicaView
              job={job}
              events={events}
              lastDryRun={lastDryRun}
              lastDryRunAt={lastDryRunAt}
              onStartRepublish={handleStartRepublish}
              onStopJob={handleStopJob}
            />
          )}

          {section === "stile" && (
            <StileView
              styleData={styleData}
              templates={templates}
              job={job}
              events={events}
              onStartFetchStyle={handleStartFetchStyle}
              onStopJob={handleStopJob}
              onSaveTemplates={handleSaveTemplates}
              onResetTemplates={handleResetTemplates}
              onOpenStandardize={() => setStandardizeOpen(true)}
            />
          )}

          {section === "server" && (
            <ServerView
              config={config}
              overview={overview}
              session={session}
              remoteLogin={remoteLogin}
              job={job}
              theme={theme}
              onThemeChange={setTheme}
              onOpenConnection={() => setConnOpen(true)}
              onCheckSession={handleCheckSession}
              onToggleWatcher={handleToggleWatcher}
              onSessionUpdated={(s, rl) => {
                setSession(s);
                setRemoteLogin(rl);
              }}
              onNotify={notify}
            />
          )}
        </main>

        {/* Mobile Bottom Navigation */}
        <nav
          aria-label="Navigazione mobile"
          className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t px-1 pt-1.5 pb-safe md:hidden"
          style={{ background: "var(--surface)", borderColor: "var(--line)" }}
        >
          {NAV_ITEMS.map(({ id, label, Icon }) => {
            const active = section === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setSection(id)}
                className="relative flex flex-col items-center justify-center gap-0.5 py-1 text-[11px] font-bold"
                style={{ color: active ? "var(--thread)" : "var(--muted)" }}
              >
                <Icon size={19} strokeWidth={active ? 2 : 1.5} />
                <span>{label}</span>
                {id === "pubblica" && approvedCount > 0 && (
                  <span
                    className="absolute right-2.5 top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[10px] tabular-nums"
                    style={{ background: "var(--thread)", color: "var(--paper)" }}
                  >
                    {approvedCount}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Toast Notification */}
      {toast && (
        <div
          role="status"
          className="fixed bottom-20 left-1/2 z-50 -translate-x-1/2 rounded-full px-4 py-2 text-sm font-bold shadow-lg md:bottom-6"
          style={{
            background: toast.tone === "err" ? "var(--err)" : "var(--ink)",
            color: toast.tone === "err" ? "#ffffff" : "var(--paper)",
          }}
        >
          {toast.msg}
        </div>
      )}

      {/* Dialogs & Drawers */}
      <ConnectionDialog
        open={connOpen}
        onOpenChange={setConnOpen}
        config={config}
        onSave={(saved) => {
          setConfig(saved);
          notify("Configurazione server aggiornata.");
        }}
      />

      <UploadDialog
        open={uploadOpen}
        onOpenChange={setUploadOpen}
        config={config}
        onUploaded={(newItem, autoAnalyze) => {
          setItems((prev) => [newItem, ...prev.filter((i) => i.folder !== newItem.folder)]);
          notify(`Foto caricate in "${newItem.folder}".`);
          if (autoAnalyze) {
            handleStartScan([newItem.folder]);
          } else {
            setEditingItem(newItem);
          }
        }}
      />

      <StandardizeDialog
        open={standardizeOpen}
        onOpenChange={setStandardizeOpen}
        config={config}
        onApplied={async (count) => {
          notify(
            count === 1
              ? "1 articolo omologato al pattern del profilo."
              : `${count} articoli omologati al pattern del profilo.`,
          );
          await refreshAll();
        }}
        onNotify={notify}
      />

      <ItemEditorDrawer
        item={editingItem}
        open={editingItem !== null}
        onOpenChange={(open) => {
          if (!open) setEditingItem(null);
        }}
        config={config}
        templates={templates}
        visualSearchProviders={overview?.config.visual_search_providers ?? []}
        busy={job?.status === "running"}
        onUpdated={(updated) => {
          setItems((prev) => {
            const exists = prev.some((i) => i.folder === updated.folder);
            return exists
              ? prev.map((i) => (i.folder === updated.folder ? updated : i))
              : [updated, ...prev];
          });
          setEditingItem(updated);
          refreshAll();
        }}
        onAnalyzeSingle={(folder, ptype) => handleStartScan([folder], ptype)}
        onResearchBarcode={handleResearchBarcode}
        onNotify={notify}
      />
    </div>
  );
}

export default App;
