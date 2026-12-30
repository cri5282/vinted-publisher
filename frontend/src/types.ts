export type ItemStatus =
  | "new"
  | "pending"
  | "analyzed"
  | "approved"
  | "draft"
  | "published"
  | "skipped";

export interface PhotoItem {
  index: number;
  filename: string;
  url: string;
  thumb_url: string;
  lens_url?: string;
  vinted_url?: string;
}

export interface ListingData {
  title: string;
  description: string;
  category_path: string[];
  brand: string;
  size: string;
  condition: string;
  color: string;
  material: string;
  gender: string;
  price: number;
  photo_order: number[];
  product_type?: string;
}

export interface BarcodeSource {
  title: string;
  url: string;
}

export interface BarcodeInfo {
  barcode: string;
  query?: string;
  kind: string;
  found: boolean;
  product_name: string;
  brand: string;
  model: string;
  category_hint: string;
  retail_price_eur: number | null;
  specs: string[];
  summary: string;
  sources: BarcodeSource[];
  providers_hit: string[];
  searched_at: string;
}

export type LabelStatus = "barcode" | "qr" | "name" | "none";

export interface InboxStatus {
  waiting_count: number;
  syncing: boolean;
  zxing_available: boolean;
  photos: PhotoItem[];
}

export interface TrashPhoto extends PhotoItem {
  original_name: string;
  origin_folder: string | null;
  trashed_at: string;
}

export interface TrashStatus {
  count: number;
  photos: TrashPhoto[];
}

export interface InventoryItem {
  folder: string;
  status: ItemStatus;
  listing_data: ListingData | null;
  listing_id: string | null;
  processed_at: string;
  barcode_info?: BarcodeInfo | null;
  detected_barcode?: string | null;
  detected_query?: string | null;
  detected_query_kind?: string | null;
  label_status?: LabelStatus;
  photo_count: number;
  photos: PhotoItem[];
  draft_screenshot_url: string | null;
  has_files: boolean;
}

export interface ProductTypeTemplate {
  id: string;
  label: string;
  keywords: string;
  pattern: string;
}

export interface TemplatesConfig {
  tone: "diretto" | "dettagliato" | "cordiale";
  use_emoji: boolean;
  title_pattern?: string;
  title_example?: string;
  footer: string;
  base_pattern: string;
  condition_rules: Record<string, string>;
  product_types: ProductTypeTemplate[];
}

export interface WatcherStatus {
  enabled: boolean;
  sync_dir: string;
  sync_dir_exists: boolean;
  gemini_configured: boolean;
  poll_interval: number;
  settle_seconds: number;
  settling_folders: string[];
  last_check_at: string | null;
  last_triggered: { folders: string; at: string } | null;
  last_error: string | null;
}

export interface HealthResponse {
  ok: boolean;
  version: string;
  auth_required: boolean;
  domain: string;
  display: string | null;
  heif_supported: boolean;
  timestamp: string;
}

export interface SessionInfo {
  logged_in: boolean;
  member_id: string | null;
  checked_at: string;
  error: string | null;
}

export interface RemoteLoginStatus {
  active: boolean;
  started_at: string | null;
  display: string | null;
  vnc_running: boolean;
  novnc_running: boolean;
  vnc_port: number;
  novnc_port: number;
  novnc_url: string | null;
  tools_missing: string[];
  error: string | null;
  last_result: SessionInfo | null;
}

export interface JobRecord {
  id: number;
  kind: "scan" | "publish" | "republish" | "fetch-style" | "session-check";
  params: Record<string, unknown>;
  status: "running" | "completed" | "failed" | "cancelled";
  started_at: string;
  finished_at: string | null;
  summary: Record<string, unknown> | null;
  error: string | null;
  cancelled: boolean;
}

export interface JobEvent {
  id: number;
  ts: string;
  type: string;
  job_id?: number;
  job_kind?: string;
  payload: Record<string, unknown>;
}

export interface DryRunItem {
  id: string;
  title?: string;
  price?: number;
  catalog_name?: string;
  catalog_id?: string;
  brand?: string;
  size?: string;
  condition?: string;
  colors?: string[];
  photo_count?: number;
  description?: string;
  skippable?: boolean;
  status: string;
}

export interface JobSnapshot {
  job: JobRecord | null;
  events: JobEvent[];
  last_dry_run: DryRunItem[];
  last_dry_run_at: string | null;
  last_session?: SessionInfo | null;
}

export interface OverviewResponse {
  counts: {
    total: number;
    new: number;
    pending: number;
    analyzed: number;
    approved: number;
    draft: number;
    published: number;
    skipped: number;
  };
  config: {
    domain: string;
    default_mode: string;
    sync_dir: string;
    sync_dir_exists: boolean;
    style_sample_size: number;
    gemini_configured: boolean;
    display: string | null;
    heif_supported: boolean;
    visual_search_providers?: string[];
    visual_search_configured?: boolean;
  };
  style: {
    count: number;
    fetched_at: string;
  };
  watcher?: WatcherStatus;
  inbox?: InboxStatus;
  trash?: TrashStatus;
  job: JobRecord | null;
  last_session: SessionInfo | null;
  remote_login: RemoteLoginStatus;
}

export interface VisualMatch {
  title: string;
  url: string;
  source: string;
  price: string | null;
  thumbnail: string | null;
}

export interface VisualSearchResponse {
  configured: boolean;
  available_providers: string[];
  provider: string | null;
  best_guesses: string[];
  entities: { description: string; score?: number | null }[];
  matches: VisualMatch[];
  external_urls: {
    google_lens: string;
    bing: string;
    yandex: string;
  };
  image_url: string;
  hint?: string;
}

export interface ImportUrlResponse {
  imported: boolean;
  tokens_used: number;
  report: BarcodeInfo;
  item: InventoryItem;
}

export interface StyleExample {
  title: string;
  description: string;
  price: string;
  brand: string;
  size: string;
  category: string;
}

export interface StyleResponse {
  listings: StyleExample[];
  fetched_at: string;
  sample_size: number;
}

export interface OptimizePhotosResponse {
  checked: number;
  oversized: number;
  optimized: number;
  saved_bytes: number;
  dry_run: boolean;
  items: Array<{
    path: string;
    before_bytes: number;
    after_bytes: number;
    width: number;
    height: number;
    converted_to?: string | null;
  }>;
  errors: Array<{
    path: string;
    error: string;
  }>;
}

export interface StandardizeChangeItem {
  folder: string;
  status: string;
  brand: string;
  old_title: string;
  new_title: string;
  title_changed: boolean;
  description_changed: boolean;
}

export interface StandardizeItemsResponse {
  dry_run: boolean;
  checked: number;
  updated: number;
  unchanged: number;
  tokens_used: number;
  title_pattern: string;
  changes: StandardizeChangeItem[];
}

export interface ServerConfig {
  baseUrl: string;
  token: string;
}

export type NavSection = "armadio" | "pubblica" | "ripubblica" | "stile" | "server";
export type ThemeMode = "system" | "light" | "dark";
