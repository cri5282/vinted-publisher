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
}

export interface InventoryItem {
  folder: string;
  status: ItemStatus;
  listing_data: ListingData | null;
  listing_id: string | null;
  processed_at: string;
  photo_count: number;
  photos: PhotoItem[];
  draft_screenshot_url: string | null;
  has_files: boolean;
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
  };
  style: {
    count: number;
    fetched_at: string;
  };
  job: JobRecord | null;
  last_session: SessionInfo | null;
  remote_login: RemoteLoginStatus;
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

export interface ServerConfig {
  baseUrl: string;
  token: string;
}

export type NavSection = "armadio" | "pubblica" | "ripubblica" | "stile" | "server";
export type ThemeMode = "system" | "light" | "dark";
