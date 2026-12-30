import type {
  HealthResponse,
  ImportUrlResponse,
  InventoryItem,
  JobEvent,
  JobRecord,
  JobSnapshot,
  ListingData,
  OptimizePhotosResponse,
  OverviewResponse,
  PhotoItem,
  RemoteLoginStatus,
  ServerConfig,
  SessionInfo,
  StandardizeItemsResponse,
  StyleResponse,
  TemplatesConfig,
  VisualSearchResponse,
  WatcherStatus,
} from "./types";

const STORAGE_KEY = "vinted_publisher_server_v1";

export class ApiError extends Error {
  status: number;
  isNetwork: boolean;
  isAuth: boolean;
  isBusy: boolean;

  constructor(message: string, status = 0, isNetwork = false) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.isNetwork = isNetwork;
    this.isAuth = status === 401 || status === 403;
    this.isBusy = status === 409;
  }
}

export function defaultBaseUrl(): string {
  const envUrl = (import.meta.env.VITE_API_BASE_URL || "").trim().replace(/\/+$/, "");
  if (envUrl) return envUrl;
  // When opened directly on localhost/127.0.0.1 (vinted web or vite dev proxy), use same-origin
  if (
    typeof window !== "undefined" &&
    (window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1")
  ) {
    return "";
  }
  return "";
}

export function loadServerConfig(): ServerConfig {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<ServerConfig>;
      return {
        baseUrl: (parsed.baseUrl ?? defaultBaseUrl()).trim().replace(/\/+$/, ""),
        token: (parsed.token ?? "").trim(),
      };
    }
  } catch {
    // ignore storage errors
  }
  return { baseUrl: defaultBaseUrl(), token: "" };
}

export function saveServerConfig(cfg: ServerConfig): ServerConfig {
  const normalized: ServerConfig = {
    baseUrl: cfg.baseUrl.trim().replace(/\/+$/, ""),
    token: cfg.token.trim(),
  };
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(normalized));
    if (typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("vp-config-saved", { detail: normalized }));
    }
  } catch {
    // ignore storage errors
  }
  return normalized;
}

export function resolveMediaUrl(config: ServerConfig, path: string | null | undefined): string {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `${config.baseUrl}${path}`;
}

export async function downloadMediaFile(
  config: ServerConfig,
  mediaPath: string,
  filename: string,
): Promise<void> {
  const url = resolveMediaUrl(config, mediaPath);
  if (!url) throw new Error("URL immagine non valido.");

  const hasSignedParam = /[?&]mt=/.test(url);
  const headers = !hasSignedParam && config.token ? buildHeaders(config) : undefined;
  const resp = await fetch(url, { headers, mode: "cors" });
  if (!resp.ok) {
    throw new Error(`Download fallito (HTTP ${resp.status}).`);
  }
  const blob = await resp.blob();
  const blobUrl = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = blobUrl;
    a.download = filename || "foto.jpg";
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(blobUrl), 4000);
  }
}

export function buildVisualSearchExternalUrl(
  config: ServerConfig,
  photo: Pick<PhotoItem, "url" | "lens_url">,
  engine: "google_lens" | "bing" | "yandex" = "google_lens",
): string {
  let raw = resolveMediaUrl(config, photo.lens_url || photo.url);
  if (!raw) return "";
  if (typeof window !== "undefined" && !raw.startsWith("http://") && !raw.startsWith("https://")) {
    raw = new URL(raw, window.location.origin).href;
  }
  const encoded = encodeURIComponent(raw);
  if (engine === "bing") {
    return `https://www.bing.com/images/search?view=detailv2&iss=sbi&q=imgurl:${encoded}`;
  }
  if (engine === "yandex") {
    return `https://yandex.com/images/search?rpt=imageview&url=${encoded}`;
  }
  return `https://lens.google.com/uploadbyurl?url=${encoded}`;
}

export function buildGoogleLensUrl(
  config: ServerConfig,
  photo: Pick<PhotoItem, "url" | "lens_url">,
): string {
  return buildVisualSearchExternalUrl(config, photo, "google_lens");
}

export function isHostedRemotely(): boolean {
  if (typeof window === "undefined") return false;
  return window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1";
}

function buildHeaders(config: ServerConfig, extra?: Record<string, string>): Headers {
  const headers = new Headers(extra);
  if (config.token) {
    headers.set("Authorization", `Bearer ${config.token}`);
  }
  return headers;
}

async function request<T>(
  config: ServerConfig,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  if (isHostedRemotely() && !config.baseUrl) {
    throw new ApiError("Configura l'URL HTTPS del server Oracle per collegarti.", 0, true);
  }
  const url = `${config.baseUrl}${path}`;
  const isFormData = init.body instanceof FormData;
  const headers = buildHeaders(
    config,
    isFormData ? undefined : { "Content-Type": "application/json" },
  );
  if (init.headers) {
    new Headers(init.headers).forEach((v, k) => headers.set(k, v));
  }

  let resp: Response;
  try {
    resp = await fetch(url, { ...init, headers, mode: "cors" });
  } catch {
    throw new ApiError(
      "Server Oracle non raggiungibile. Verifica che Tailscale sia attivo sul dispositivo.",
      0,
      true,
    );
  }

  if (!resp.ok) {
    let detail = `Errore HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data?.detail) detail = String(data.detail);
      else if (data?.error) detail = String(data.error);
    } catch {
      // ignore json parse failure
    }
    throw new ApiError(detail, resp.status, false);
  }

  return (await resp.json()) as T;
}

export const api = {
  health: (cfg: ServerConfig) => request<HealthResponse>(cfg, "/api/health"),
  overview: (cfg: ServerConfig) => request<OverviewResponse>(cfg, "/api/overview"),
  listItems: (cfg: ServerConfig, status?: string, q?: string) => {
    const params = new URLSearchParams();
    if (status && status !== "all") params.set("status", status);
    if (q?.trim()) params.set("q", q.trim());
    const qs = params.toString();
    return request<{ items: InventoryItem[] }>(cfg, `/api/items${qs ? `?${qs}` : ""}`);
  },
  getItem: (cfg: ServerConfig, folder: string) =>
    request<InventoryItem>(cfg, `/api/items/${encodeURIComponent(folder)}`),
  patchItem: (
    cfg: ServerConfig,
    folder: string,
    payload: { status?: string; listing_data?: Partial<ListingData>; listing_id?: string | null },
  ) =>
    request<InventoryItem>(cfg, `/api/items/${encodeURIComponent(folder)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  resetItem: (cfg: ServerConfig, folder: string) =>
    request<{ reset: boolean; item: InventoryItem }>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/reset`,
      { method: "POST" },
    ),
  deleteItem: (cfg: ServerConfig, folder: string, deleteFiles = false) =>
    request<{ deleted: boolean; deleted_files: boolean }>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}?delete_files=${deleteFiles ? "true" : "false"}`,
      { method: "DELETE" },
    ),
  standardizeItems: (
    cfg: ServerConfig,
    payload: {
      folders?: string[] | null;
      statuses?: string[] | null;
      include_title?: boolean;
      include_description?: boolean;
      dry_run?: boolean;
    } = {},
  ) =>
    request<StandardizeItemsResponse>(cfg, "/api/items/standardize", {
      method: "POST",
      body: JSON.stringify({
        folders: payload.folders ?? null,
        statuses: payload.statuses ?? null,
        include_title: payload.include_title ?? true,
        include_description: payload.include_description ?? true,
        dry_run: payload.dry_run ?? false,
      }),
    }),
  uploadPhotos: (cfg: ServerConfig, files: File[], folder?: string) => {
    const fd = new FormData();
    if (folder?.trim()) fd.append("folder", folder.trim());
    for (const f of files) fd.append("files", f);
    return request<{ folder: string; uploaded: number; item: InventoryItem }>(cfg, "/api/upload", {
      method: "POST",
      body: fd,
    });
  },
  addPhotos: (cfg: ServerConfig, folder: string, files: File[]) => {
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    return request<{ folder: string; uploaded: number; item: InventoryItem }>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/photos`,
      { method: "POST", body: fd },
    );
  },
  deletePhoto: (cfg: ServerConfig, folder: string, filename: string) =>
    request<{ deleted: boolean; item: InventoryItem }>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/photos/${encodeURIComponent(filename)}`,
      { method: "DELETE" },
    ),
  getStyle: (cfg: ServerConfig) => request<StyleResponse>(cfg, "/api/style"),
  getTemplates: (cfg: ServerConfig) =>
    request<{ templates: TemplatesConfig }>(cfg, "/api/templates"),
  saveTemplates: (cfg: ServerConfig, templates: TemplatesConfig) =>
    request<{ templates: TemplatesConfig }>(cfg, "/api/templates", {
      method: "PUT",
      body: JSON.stringify(templates),
    }),
  resetTemplates: (cfg: ServerConfig) =>
    request<{ templates: TemplatesConfig }>(cfg, "/api/templates/reset", { method: "POST" }),
  watcherStatus: (cfg: ServerConfig) =>
    request<{ watcher: WatcherStatus }>(cfg, "/api/watcher/status"),
  toggleWatcher: (cfg: ServerConfig, enabled: boolean) =>
    request<{ watcher: WatcherStatus }>(cfg, "/api/watcher/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  processInbox: (cfg: ServerConfig, autoScan = true) =>
    request<{
      created: { folder: string; photo_count: number; has_label: boolean; code: string | null; kind: string }[];
      waiting: string[];
      deleted_separators: string[];
      syncing: boolean;
      job?: JobRecord | null;
    }>(cfg, `/api/inbox/process?auto_scan=${autoScan ? "true" : "false"}`, {
      method: "POST",
    }),
  flushInbox: (
    cfg: ServerConfig,
    payload: { name?: string | null; filenames?: string[] | null; auto_scan?: boolean },
  ) =>
    request<{
      created: { folder: string; photo_count: number; has_label: boolean; code: string | null; kind: string };
      item: InventoryItem;
      job?: JobRecord | null;
    }>(cfg, "/api/inbox/flush", {
      method: "POST",
      body: JSON.stringify({
        name: payload.name ?? null,
        filenames: payload.filenames && payload.filenames.length > 0 ? payload.filenames : null,
        auto_scan: payload.auto_scan ?? true,
      }),
    }),
  deleteInboxPhoto: (cfg: ServerConfig, filename: string) =>
    request<{ deleted: boolean; trashed?: boolean }>(cfg, `/api/inbox/${encodeURIComponent(filename)}`, {
      method: "DELETE",
    }),
  restoreTrashPhoto: (cfg: ServerConfig, filename: string) =>
    request<{ restored: { filename: string; restored_to: string | null } }>(
      cfg,
      `/api/trash/${encodeURIComponent(filename)}/restore`,
      { method: "POST" },
    ),
  deleteTrashPhoto: (cfg: ServerConfig, filename: string) =>
    request<{ deleted: boolean }>(cfg, `/api/trash/${encodeURIComponent(filename)}`, {
      method: "DELETE",
    }),
  emptyTrash: (cfg: ServerConfig) =>
    request<{ deleted_count: number }>(cfg, "/api/trash/empty", { method: "POST" }),
  optimizePhotos: (cfg: ServerConfig, dryRun = false) =>
    request<OptimizePhotosResponse>(cfg, "/api/media/optimize", {
      method: "POST",
      body: JSON.stringify({ dry_run: dryRun }),
    }),
  researchBarcode: (
    cfg: ServerConfig,
    folder: string,
    payload: { barcode: string; reanalyze?: boolean; product_type?: string | null },
  ) =>
    request<{ barcode: string; query?: string; kind: string; job?: JobRecord; item?: InventoryItem }>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/barcode`,
      {
        method: "POST",
        body: JSON.stringify({ ...payload, query: payload.barcode }),
      },
    ),
  visualSearchPhoto: (
    cfg: ServerConfig,
    folder: string,
    filename: string,
    provider?: string | null,
  ) =>
    request<VisualSearchResponse>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/photos/${encodeURIComponent(filename)}/visual-search`,
      {
        method: "POST",
        body: JSON.stringify({ provider: provider ?? null }),
      },
    ),
  importFromUrl: (
    cfg: ServerConfig,
    folder: string,
    payload: {
      url: string;
      title_hint?: string | null;
      product_type?: string | null;
      overwrite_fields?: boolean;
    },
  ) =>
    request<ImportUrlResponse>(
      cfg,
      `/api/items/${encodeURIComponent(folder)}/import-url`,
      {
        method: "POST",
        body: JSON.stringify({
          url: payload.url,
          title_hint: payload.title_hint ?? null,
          product_type: payload.product_type ?? null,
          overwrite_fields: payload.overwrite_fields ?? true,
        }),
      },
    ),
  getCurrentJob: (cfg: ServerConfig) => request<JobSnapshot>(cfg, "/api/jobs/current"),
  startScan: (
    cfg: ServerConfig,
    folders?: string[],
    opts?: { product_type?: string | null; barcode_overrides?: Record<string, string> | null },
  ) =>
    request<{ job: JobRecord }>(cfg, "/api/jobs/scan", {
      method: "POST",
      body: JSON.stringify({
        folders: folders ?? null,
        product_type: opts?.product_type ?? null,
        barcode_overrides: opts?.barcode_overrides ?? null,
      }),
    }),
  startPublish: (cfg: ServerConfig, folders: string[], draft: boolean) =>
    request<{ job: JobRecord }>(cfg, "/api/jobs/publish", {
      method: "POST",
      body: JSON.stringify({ folders, draft }),
    }),
  startRepublish: (
    cfg: ServerConfig,
    opts: { dry_run: boolean; limit?: number | null; only?: string[] | null },
  ) =>
    request<{ job: JobRecord }>(cfg, "/api/jobs/republish", {
      method: "POST",
      body: JSON.stringify(opts),
    }),
  startFetchStyle: (cfg: ServerConfig, limit?: number | null) =>
    request<{ job: JobRecord }>(cfg, "/api/jobs/fetch-style", {
      method: "POST",
      body: JSON.stringify({ limit: limit ?? null }),
    }),
  stopJob: (cfg: ServerConfig) =>
    request<{ stopped: boolean }>(cfg, "/api/jobs/stop", { method: "POST" }),
  sessionStatus: (cfg: ServerConfig) =>
    request<{ session: SessionInfo | null; remote_login: RemoteLoginStatus; busy: boolean }>(
      cfg,
      "/api/session/status",
    ),
  checkSession: (cfg: ServerConfig) =>
    request<{ job: JobRecord }>(cfg, "/api/session/check", { method: "POST" }),
  startRemoteLogin: (cfg: ServerConfig) =>
    request<{ remote_login: RemoteLoginStatus }>(cfg, "/api/session/login/start", {
      method: "POST",
    }),
  completeRemoteLogin: (cfg: ServerConfig) =>
    request<{ session: SessionInfo; remote_login: RemoteLoginStatus }>(
      cfg,
      "/api/session/login/complete",
      { method: "POST" },
    ),
  stopRemoteLogin: (cfg: ServerConfig) =>
    request<{ remote_login: RemoteLoginStatus }>(cfg, "/api/session/login/stop", {
      method: "POST",
    }),
};

/**
 * Authenticated cross-origin SSE stream over fetch() ReadableStream.
 * Works cleanly between GitHub Pages (HTTPS) and Oracle Tailscale backend with Bearer auth.
 */
export async function streamJobs(
  config: ServerConfig,
  handlers: {
    onSnapshot: (snap: JobSnapshot) => void;
    onEvent: (ev: JobEvent) => void;
    onError: (err: ApiError) => void;
  },
  signal: AbortSignal,
): Promise<void> {
  if (isHostedRemotely() && !config.baseUrl) return;
  const url = `${config.baseUrl}/api/jobs/stream`;
  const headers = buildHeaders(config, { Accept: "text/event-stream" });

  let resp: Response;
  try {
    resp = await fetch(url, { headers, signal, mode: "cors", cache: "no-store" });
  } catch {
    if (!signal.aborted) {
      handlers.onError(new ApiError("Stream SSE interrotto: server non raggiungibile.", 0, true));
    }
    return;
  }

  if (!resp.ok || !resp.body) {
    handlers.onError(new ApiError(`Stream SSE rifiutato (${resp.status}).`, resp.status));
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let sepIdx: number;
      while ((sepIdx = buffer.indexOf("\n\n")) !== -1) {
        const block = buffer.slice(0, sepIdx);
        buffer = buffer.slice(sepIdx + 2);
        if (!block.trim() || block.startsWith(":")) continue;

        let evName = "message";
        const dataLines: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) evName = line.slice(6).trim();
          else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
        }
        const raw = dataLines.join("\n");
        if (!raw) continue;
        try {
          const parsed = JSON.parse(raw);
          if (evName === "snapshot") handlers.onSnapshot(parsed as JobSnapshot);
          else handlers.onEvent(parsed as JobEvent);
        } catch {
          // ignore malformed frames
        }
      }
    }
  } catch {
    if (!signal.aborted) {
      handlers.onError(new ApiError("Connessione live persa.", 0, true));
    }
  }
}
