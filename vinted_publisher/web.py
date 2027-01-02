"""FastAPI web backend for vinted-publisher: REST API, SSE job stream, media serving, Oracle remote login."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import hmac
import json
import os
from pathlib import Path
import shutil
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response
import uvicorn

from .barcode import BARCODE_KINDS, classify_lookup_query, extract_barcode
from .inbox import (
    ZXING_AVAILABLE,
    detect_best_code_in_photos,
    flush_waiting_inbox,
    has_root_syncthing_temp,
    list_inbox_photos,
    process_inbox,
    resolve_inbox_photo,
)
from .jobs import JobBusyError, JobManager
from .media import (
    HEIF_SUPPORTED,
    draft_screenshot_path,
    ensure_thumbnail,
    optimize_sync_dir_photos,
    prepare_vinted_photo,
    read_folder_hint,
    resolve_folder_photos,
    resolve_photo_path,
    save_uploaded_photos,
    sign_media_token,
    validate_segment,
    verify_media_token,
)
from .models import ListingData, StateStore, Status
from .remote_login import RemoteLoginManager
from .scanner import scan_directory
from .templates import DEFAULT_TEMPLATES, standardize_listing_data
from .trash import (
    delete_from_trash,
    empty_trash,
    list_trash,
    move_to_trash,
    resolve_trash_photo,
    restore_from_trash,
)
from .visual_search import (
    build_external_lens_urls,
    build_listing_from_report,
    configured_visual_providers,
    fetch_product_metadata_zero_token,
    search_photo_visually,
)
from .watcher import SyncWatcher

load_dotenv()

DEFAULT_ORIGINS = [
    "https://cri5282.github.io",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://127.0.0.1:8765",
    "http://localhost:8765",
]

LEGACY_HTML_PATH = Path(__file__).parent / "web.html"
DEFAULT_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"


class PrivateNetworkAccessMiddleware(BaseHTTPMiddleware):
    """Adds Access-Control-Allow-Private-Network header required by Chromium for HTTPS -> Tailscale calls."""

    async def dispatch(self, request: Request, call_next):
        response: Response = await call_next(request)
        if request.headers.get("access-control-request-private-network", "").lower() == "true":
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response


class ListingPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    category_path: list[str] | None = None
    brand: str | None = None
    size: str | None = None
    condition: str | None = None
    color: str | None = None
    material: str | None = None
    gender: str | None = None
    price: float | None = None
    photo_order: list[int] | None = None
    product_type: str | None = None


class ItemPatchRequest(BaseModel):
    status: str | None = None
    listing_data: ListingPatch | None = None
    listing_id: str | None = None


class ScanJobRequest(BaseModel):
    folders: list[str] | None = None
    product_type: str | None = None
    barcode_overrides: dict[str, str] | None = None


class BarcodeActionRequest(BaseModel):
    barcode: str | None = None
    query: str | None = None
    reanalyze: bool = True
    product_type: str | None = None


class TemplatesPayload(BaseModel):
    tone: str = "diretto"
    use_emoji: bool = False
    title_pattern: str = ""
    title_example: str = ""
    footer: str = ""
    base_pattern: str = ""
    condition_rules: dict[str, str] = Field(default_factory=dict)
    product_types: list[dict[str, str]] = Field(default_factory=list)


class StyleExamplePayload(BaseModel):
    title: str = ""
    description: str = ""
    price: str = ""
    brand: str = ""
    size: str = ""
    category: str = ""


class StyleSavePayload(BaseModel):
    listings: list[StyleExamplePayload] = Field(default_factory=list)


class WatcherToggleRequest(BaseModel):
    enabled: bool


class PublishJobRequest(BaseModel):
    folders: list[str] = Field(default_factory=list)
    draft: bool = True


class RepublishJobRequest(BaseModel):
    dry_run: bool = True
    limit: int | None = None
    only: list[str] | None = None


class FetchStyleRequest(BaseModel):
    limit: int | None = None


class InboxFlushRequest(BaseModel):
    name: str | None = None
    filenames: list[str] | None = None
    auto_scan: bool = True


class VisualSearchRequest(BaseModel):
    provider: str | None = None


class ImportUrlRequest(BaseModel):
    url: str
    title_hint: str | None = None
    product_type: str | None = None
    overwrite_fields: bool = True


class OptimizePhotosRequest(BaseModel):
    dry_run: bool = False


class StandardizeItemsRequest(BaseModel):
    folders: list[str] | None = None
    statuses: list[str] | None = None
    include_title: bool = True
    include_description: bool = True
    dry_run: bool = False


def _parse_origins(raw: str | None) -> list[str]:
    if not raw:
        return list(DEFAULT_ORIGINS)
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    return origins or list(DEFAULT_ORIGINS)


def create_app(
    *,
    sync_dir: Path | None = None,
    state_path: Path | None = None,
    api_token: str | None = None,
    allowed_origins: list[str] | None = None,
    dist_dir: Path | None = None,
    start_watcher: bool = True,
) -> FastAPI:
    load_dotenv()

    def get_sync_dir() -> Path:
        if sync_dir is not None:
            return sync_dir
        return Path(os.getenv("SYNC_DIR", "~/Sync/Vinted")).expanduser()

    def get_state_path() -> Path:
        if state_path is not None:
            return state_path
        return Path.home() / ".vinted-publisher" / "state.json"

    def get_state() -> StateStore:
        return StateStore(get_state_path())

    def get_domain() -> str:
        return os.getenv("VINTED_DOMAIN", "vinted.it")

    def get_api_key() -> str:
        return os.getenv("GEMINI_API_KEY", "")

    def get_style_limit() -> int:
        try:
            return max(1, int(os.getenv("STYLE_SAMPLE_SIZE", "15")))
        except ValueError:
            return 15

    def get_web_token() -> str:
        if api_token is not None:
            return api_token
        return (os.getenv("WEB_API_TOKEN") or "").strip()

    origins = allowed_origins if allowed_origins is not None else _parse_origins(os.getenv("ALLOWED_ORIGINS"))
    frontend_dist = dist_dir if dist_dir is not None else DEFAULT_DIST_DIR

    jobs = JobManager(
        sync_dir_fn=get_sync_dir,
        state_fn=get_state,
        domain_fn=get_domain,
        api_key_fn=get_api_key,
        style_limit_fn=get_style_limit,
    )
    remote_login = RemoteLoginManager(jobs.browser_lock)
    watcher = SyncWatcher(
        sync_dir_fn=get_sync_dir,
        state_fn=get_state,
        api_key_fn=get_api_key,
        jobs=jobs,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_watcher:
            watcher.start()
        try:
            yield
        finally:
            watcher.stop()

    app = FastAPI(title="Vinted Publisher API", version="0.3.0", lifespan=lifespan)
    app.state.watcher = watcher
    app.state.jobs = jobs

    import inspect

    cors_kwargs: dict[str, Any] = {
        "allow_origins": origins,
        "allow_credentials": False,
        "allow_methods": ["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Authorization", "Content-Type", "Accept", "Cache-Control"],
    }
    if "allow_private_network" in inspect.signature(CORSMiddleware.__init__).parameters:
        cors_kwargs["allow_private_network"] = True

    # PNA middleware wraps CORS so older Starlette versions also return Access-Control-Allow-Private-Network
    app.add_middleware(CORSMiddleware, **cors_kwargs)
    app.add_middleware(PrivateNetworkAccessMiddleware)

    def _is_loopback(request: Request) -> bool:
        host = (request.client.host if request.client else "") or ""
        return host in {"127.0.0.1", "::1", "localhost", "testclient"}

    def require_auth(request: Request):
        token = get_web_token()
        if not token:
            if _is_loopback(request):
                return
            raise HTTPException(
                status_code=401,
                detail="WEB_API_TOKEN non configurato in .env: accesso remoto negato.",
            )
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="Token Bearer mancante.")
        provided = header[7:].strip()
        if not hmac.compare_digest(provided, token):
            raise HTTPException(status_code=401, detail="Token API non valido.")

    def require_media_auth(request: Request, resource: str, mt: str | None):
        token = get_web_token()
        if not token:
            if _is_loopback(request):
                return
            raise HTTPException(status_code=401, detail="WEB_API_TOKEN non configurato.")
        header = request.headers.get("authorization", "")
        if header.lower().startswith("bearer ") and hmac.compare_digest(header[7:].strip(), token):
            return
        if verify_media_token(token, resource, mt):
            return
        raise HTTPException(status_code=401, detail="Accesso media non autorizzato.")

    def _media_query(resource: str, ttl_seconds: int = 3600) -> str:
        token = get_web_token()
        if not token:
            return ""
        return f"mt={sign_media_token(token, resource, ttl_seconds=ttl_seconds)}"

    def _resolve_public_origin(request: Request) -> str:
        configured = (os.getenv("PUBLIC_API_BASE_URL") or "").strip().rstrip("/")
        if configured:
            return configured
        xf_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip()
        xf_host = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip()
        scheme = xf_proto or request.url.scheme or "https"
        host = xf_host or request.headers.get("host") or request.url.netloc
        if not host:
            return ""
        return f"{scheme}://{host}".rstrip("/")

    def _serialize_item(folder: str, rec: dict[str, Any] | None, sync: Path) -> dict[str, Any]:
        photos = resolve_folder_photos(sync, folder)
        photo_items = []
        for idx, p in enumerate(photos):
            res_id = f"photo:{folder}/{p.name}"
            mq = _media_query(res_id)
            q_full = f"?{mq}" if mq else ""
            q_thumb = f"?thumb=1&{mq}" if mq else "?thumb=1"
            q_web = f"?web=1&{mq}" if mq else "?web=1"
            q_vinted = f"?vinted=1&{mq}" if mq else "?vinted=1"
            photo_items.append(
                {
                    "index": idx,
                    "filename": p.name,
                    "url": f"/api/media/photo/{folder}/{p.name}{q_full}",
                    "thumb_url": f"/api/media/photo/{folder}/{p.name}{q_thumb}",
                    "lens_url": f"/api/media/photo/{folder}/{p.name}{q_web}",
                    "vinted_url": f"/api/media/photo/{folder}/{p.name}{q_vinted}",
                }
            )

        shot = draft_screenshot_path(folder)
        shot_url = None
        if shot.exists():
            res_id = f"screenshot:{folder}"
            mq = _media_query(res_id)
            shot_url = f"/api/media/screenshot/{folder}" + (f"?{mq}" if mq else "")

        if rec:
            status = rec.get("status", Status.PENDING.value)
            listing_data = rec.get("listing_data")
            listing_id = rec.get("listing_id")
            processed_at = rec.get("processed_at", "")
            barcode_info = rec.get("barcode_info")
        else:
            status = "new"
            listing_data = None
            listing_id = None
            processed_at = ""
            barcode_info = None

        hint = read_folder_hint(sync, folder)
        stored_query = (barcode_info or {}).get("query") or (barcode_info or {}).get("barcode")
        detected_bc = extract_barcode((barcode_info or {}).get("barcode") or hint or folder)
        detected_barcode = detected_bc[0] if detected_bc else None

        if stored_query:
            det_q = classify_lookup_query(stored_query, allow_generic=True)
        elif hint:
            det_q = classify_lookup_query(hint, allow_generic=True)
        else:
            det_q = classify_lookup_query(folder, allow_generic=False)

        bi_kind = (barcode_info or {}).get("kind") or ""
        det_kind = det_q[1] if det_q else ""
        if detected_barcode or bi_kind in BARCODE_KINDS:
            label_status = "barcode"
        elif bi_kind in ("QR_URL", "QR_CODE") or det_kind in ("QR_URL", "QR_CODE"):
            label_status = "qr"
        elif bi_kind == "PRODUCT_NAME" or det_kind == "PRODUCT_NAME":
            label_status = "name"
        else:
            label_status = "none"

        return {
            "folder": folder,
            "status": status,
            "listing_data": listing_data,
            "listing_id": listing_id,
            "processed_at": processed_at,
            "barcode_info": barcode_info,
            "detected_barcode": detected_barcode,
            "detected_query": det_q[0] if det_q else None,
            "detected_query_kind": det_q[1] if det_q else None,
            "label_status": label_status,
            "photo_count": len(photo_items),
            "photos": photo_items,
            "draft_screenshot_url": shot_url,
            "has_files": len(photo_items) > 0,
        }

    def _serialize_inbox(sync: Path) -> dict[str, Any]:
        loose = list_inbox_photos(sync)
        photos = []
        for idx, p in enumerate(loose):
            res_id = f"inbox:{p.name}"
            mq = _media_query(res_id)
            q_full = f"?{mq}" if mq else ""
            q_thumb = f"?thumb=1&{mq}" if mq else "?thumb=1"
            photos.append(
                {
                    "index": idx,
                    "filename": p.name,
                    "url": f"/api/media/inbox/{p.name}{q_full}",
                    "thumb_url": f"/api/media/inbox/{p.name}{q_thumb}",
                }
            )
        return {
            "waiting_count": len(photos),
            "syncing": has_root_syncthing_temp(sync),
            "zxing_available": ZXING_AVAILABLE,
            "photos": photos,
        }

    def _serialize_trash(sync: Path) -> dict[str, Any]:
        entries = list_trash(sync)
        photos = []
        for idx, e in enumerate(entries):
            fn = e["filename"]
            res_id = f"trash:{fn}"
            mq = _media_query(res_id)
            q_full = f"?{mq}" if mq else ""
            q_thumb = f"?thumb=1&{mq}" if mq else "?thumb=1"
            photos.append(
                {
                    "index": idx,
                    "filename": fn,
                    "original_name": e["original_name"],
                    "origin_folder": e["origin_folder"],
                    "trashed_at": e["trashed_at"],
                    "url": f"/api/media/trash/{fn}{q_full}",
                    "thumb_url": f"/api/media/trash/{fn}{q_thumb}",
                }
            )
        return {
            "count": len(photos),
            "photos": photos,
        }

    def _collect_all_items() -> list[dict[str, Any]]:
        sync = get_sync_dir()
        state = get_state()
        scanned = {it.folder: it for it in scan_directory(sync)}
        state.prune_missing(sync, set(scanned.keys()))
        processed = state.all_processed()
        all_folders = sorted(set(processed.keys()) | set(scanned.keys()))
        items = [_serialize_item(f, processed.get(f), sync) for f in all_folders]
        # Sort newest processed first, keeping unanalyzed new folders near top
        items.sort(key=lambda x: (x["status"] != "new", x["processed_at"] or "", x["folder"]), reverse=True)
        # Put 'new' first cleanly
        new_items = [x for x in items if x["status"] == "new"]
        other_items = [x for x in items if x["status"] != "new"]
        other_items.sort(key=lambda x: x["processed_at"] or "", reverse=True)
        return new_items + other_items

    # --- Public Health ---

    @app.get("/api/health")
    def health():
        return {
            "ok": True,
            "version": "0.3.0",
            "auth_required": bool(get_web_token()),
            "domain": get_domain(),
            "display": os.getenv("DISPLAY") or None,
            "heif_supported": HEIF_SUPPORTED,
            "timestamp": datetime.now().isoformat(),
        }

    # --- Overview ---

    @app.get("/api/overview", dependencies=[Depends(require_auth)])
    def overview():
        items = _collect_all_items()
        counts = {
            "total": len(items),
            "new": 0,
            "pending": 0,
            "analyzed": 0,
            "approved": 0,
            "draft": 0,
            "published": 0,
            "skipped": 0,
        }
        for it in items:
            st = it["status"]
            if st in counts:
                counts[st] += 1
        state = get_state()
        style_meta = state.get_style_meta()
        snap = jobs.snapshot()
        sync = get_sync_dir()
        return {
            "counts": counts,
            "config": {
                "domain": get_domain(),
                "default_mode": os.getenv("DEFAULT_MODE", "draft"),
                "sync_dir": str(sync),
                "sync_dir_exists": sync.exists(),
                "style_sample_size": get_style_limit(),
                "gemini_configured": bool(get_api_key()),
                "display": os.getenv("DISPLAY") or None,
                "heif_supported": HEIF_SUPPORTED,
                "visual_search_providers": configured_visual_providers(),
                "visual_search_configured": bool(configured_visual_providers()),
            },
            "style": {
                "count": len(style_meta["listings"]),
                "fetched_at": style_meta["fetched_at"],
            },
            "watcher": watcher.status(),
            "inbox": _serialize_inbox(sync),
            "trash": _serialize_trash(sync),
            "job": snap["job"],
            "last_session": snap["last_session"],
            "remote_login": remote_login.status(),
        }

    # --- Inventory Items ---

    @app.get("/api/items", dependencies=[Depends(require_auth)])
    def list_items(status: str | None = Query(default=None), q: str | None = Query(default=None)):
        items = _collect_all_items()
        if status and status != "all":
            items = [it for it in items if it["status"] == status]
        if q:
            needle = q.strip().lower()
            items = [
                it
                for it in items
                if needle in it["folder"].lower()
                or needle in ((it.get("listing_data") or {}).get("title") or "").lower()
                or needle in ((it.get("listing_data") or {}).get("brand") or "").lower()
                or needle in (it.get("detected_query") or "").lower()
                or needle in ((it.get("barcode_info") or {}).get("product_name") or "").lower()
            ]
        return {"items": items}

    @app.post("/api/items/standardize", dependencies=[Depends(require_auth)])
    def standardize_items(body: StandardizeItemsRequest | None = None):
        req = body or StandardizeItemsRequest()
        state = get_state()
        tpl = state.get_templates()
        processed = state.all_processed()

        allowed_statuses = (
            {s.strip() for s in req.statuses if s and s.strip()}
            if req.statuses is not None
            else {Status.ANALYZED.value, Status.APPROVED.value, Status.DRAFT.value}
        )

        target_folders: set[str] | None = None
        if req.folders is not None:
            validated: set[str] = set()
            for raw_f in req.folders:
                try:
                    validated.add(validate_segment(raw_f))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e))
            target_folders = validated

        checked = 0
        unchanged = 0
        pending_updates: dict[str, dict[str, Any]] = {}
        changes: list[dict[str, Any]] = []

        for folder in sorted(processed.keys()):
            if target_folders is not None and folder not in target_folders:
                continue
            rec = processed.get(folder) or {}
            status = str(rec.get("status") or "")
            if status not in allowed_statuses:
                continue
            ld = rec.get("listing_data")
            if not isinstance(ld, dict):
                continue

            checked += 1
            updated_ld, flags = standardize_listing_data(
                ld,
                tpl,
                include_title=bool(req.include_title),
                include_description=bool(req.include_description),
            )
            did_change = flags["title"] or flags["description"]
            if did_change:
                pending_updates[folder] = updated_ld
                changes.append(
                    {
                        "folder": folder,
                        "status": status,
                        "brand": str(updated_ld.get("brand") or ""),
                        "old_title": str(ld.get("title") or ""),
                        "new_title": str(updated_ld.get("title") or ""),
                        "title_changed": flags["title"],
                        "description_changed": flags["description"],
                    }
                )
            else:
                unchanged += 1

        updated_count = len(pending_updates)
        if not req.dry_run and pending_updates:
            state.batch_update_listing_data(pending_updates)

        return {
            "dry_run": bool(req.dry_run),
            "checked": checked,
            "updated": updated_count,
            "unchanged": unchanged,
            "tokens_used": 0,
            "title_pattern": tpl.get("title_pattern", DEFAULT_TEMPLATES["title_pattern"]),
            "changes": changes,
        }

    @app.get("/api/items/{folder}", dependencies=[Depends(require_auth)])
    def get_item(folder: str):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        sync = get_sync_dir()
        state = get_state()
        rec = state.get_processed(folder)
        photos = resolve_folder_photos(sync, folder)
        if rec is None and not photos:
            raise HTTPException(status_code=404, detail="Articolo non trovato.")
        return _serialize_item(folder, rec, sync)

    @app.patch("/api/items/{folder}", dependencies=[Depends(require_auth)])
    def patch_item(folder: str, body: ItemPatchRequest):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        sync = get_sync_dir()
        state = get_state()
        existing = state.get_processed(folder)
        photos = resolve_folder_photos(sync, folder)
        if existing is None and not photos:
            raise HTTPException(status_code=404, detail="Articolo non trovato.")

        new_status: Status | None = None
        if body.status is not None:
            try:
                new_status = Status(body.status)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"Stato non valido: {body.status}")

        new_ld: ListingData | None = None
        if body.listing_data is not None:
            base = ListingData.from_dict(existing["listing_data"]) if existing and existing.get("listing_data") else ListingData()
            updates = body.listing_data.model_dump(exclude_unset=True)
            for k, v in updates.items():
                setattr(base, k, v)
            new_ld = base
            if new_status is None and (existing is None or existing.get("status") == Status.PENDING.value):
                new_status = Status.ANALYZED

        updated = state.update(
            folder,
            status=new_status,
            listing_data=new_ld,
            listing_id=body.listing_id,
        )
        return _serialize_item(folder, updated, sync)

    @app.post("/api/items/{folder}/reset", dependencies=[Depends(require_auth)])
    def reset_item(folder: str):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        state = get_state()
        removed = state.remove(folder)
        sync = get_sync_dir()
        return {"reset": removed, "item": _serialize_item(folder, None, sync)}

    @app.delete("/api/items/{folder}", dependencies=[Depends(require_auth)])
    def delete_item(folder: str, delete_files: bool = Query(default=False)):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        state = get_state()
        state.remove(folder)
        deleted_files = False
        if delete_files:
            sync = get_sync_dir()
            sub = sync / folder
            if sub.is_dir():
                shutil.rmtree(sub)
                deleted_files = True
            else:
                for p in resolve_folder_photos(sync, folder):
                    p.unlink(missing_ok=True)
                    deleted_files = True
        shot = draft_screenshot_path(folder)
        shot.unlink(missing_ok=True)
        return {"deleted": True, "deleted_files": deleted_files}

    # --- Direct Upload & Photo Management ---

    @app.post("/api/upload", dependencies=[Depends(require_auth)])
    async def upload_item(
        files: list[UploadFile] = File(...),
        folder: str | None = Form(default=None),
    ):
        raw_files: list[tuple[str, bytes]] = []
        for f in files:
            content = await f.read()
            raw_files.append((f.filename or "foto.jpg", content))
        try:
            saved_folder, saved_paths = save_uploaded_photos(get_sync_dir(), folder, raw_files)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        sync = get_sync_dir()
        # 0-token local barcode/QR detection if user didn't provide an explicit folder name (1D barcode > QR)
        if not (folder or "").strip() and saved_paths:
            best = detect_best_code_in_photos(saved_paths)
            if best:
                if best["kind"] in BARCODE_KINDS:
                    desired = best["query"]
                    target = sync / desired
                    if not target.exists():
                        (sync / saved_folder).rename(target)
                        saved_folder = desired
                else:
                    (sync / saved_folder / "qr.txt").write_text(best["query"] + "\n", encoding="utf-8")

        state = get_state()
        return {
            "folder": saved_folder,
            "uploaded": len(saved_paths),
            "item": _serialize_item(saved_folder, state.get_processed(saved_folder), sync),
        }

    # --- Flat Photo Inbox (Barcode/QR & Covered-Lens Auto-Grouping) ---

    @app.get("/api/inbox", dependencies=[Depends(require_auth)])
    def get_inbox():
        return _serialize_inbox(get_sync_dir())

    @app.post("/api/inbox/process", dependencies=[Depends(require_auth)])
    def trigger_inbox_process(auto_scan: bool = Query(default=True)):
        sync = get_sync_dir()
        res = process_inbox(sync)
        job = None
        created_folders = [c["folder"] for c in res.get("created") or []]
        if auto_scan and created_folders and get_api_key() and not jobs.is_running():
            try:
                job = jobs.start_scan(created_folders, source="inbox")
            except JobBusyError:
                job = None
        return {
            **res,
            "inbox": _serialize_inbox(sync),
            "job": job,
        }

    @app.post("/api/inbox/flush", dependencies=[Depends(require_auth)])
    def trigger_inbox_flush(body: InboxFlushRequest):
        sync = get_sync_dir()
        try:
            created = flush_waiting_inbox(sync, name=body.name, filenames=body.filenames)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        job = None
        if body.auto_scan and get_api_key() and not jobs.is_running():
            try:
                job = jobs.start_scan([created["folder"]], source="inbox-flush")
            except JobBusyError:
                job = None
        state = get_state()
        return {
            "created": created,
            "item": _serialize_item(created["folder"], state.get_processed(created["folder"]), sync),
            "inbox": _serialize_inbox(sync),
            "job": job,
        }

    @app.delete("/api/inbox/{filename}", dependencies=[Depends(require_auth)])
    def delete_inbox_photo(filename: str):
        sync = get_sync_dir()
        try:
            target = resolve_inbox_photo(sync, filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not target or not target.exists():
            raise HTTPException(status_code=404, detail="Foto in coda non trovata.")
        entry = move_to_trash(sync, target, origin_folder=None)
        return {
            "deleted": True,
            "trashed": True,
            "entry": entry,
            "inbox": _serialize_inbox(sync),
            "trash": _serialize_trash(sync),
        }

    # --- Soft-Delete Photo Trash (SYNC_DIR/.trash) ---

    @app.get("/api/trash", dependencies=[Depends(require_auth)])
    def get_trash():
        return _serialize_trash(get_sync_dir())

    @app.post("/api/trash/{filename}/restore", dependencies=[Depends(require_auth)])
    def restore_trash_photo(filename: str):
        sync = get_sync_dir()
        try:
            res = restore_from_trash(sync, filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except FileNotFoundError as e:
            raise HTTPException(status_code=404, detail=str(e))
        return {
            "restored": res,
            "inbox": _serialize_inbox(sync),
            "trash": _serialize_trash(sync),
        }

    @app.delete("/api/trash/{filename}", dependencies=[Depends(require_auth)])
    def permanently_delete_trash_photo(filename: str):
        sync = get_sync_dir()
        try:
            ok = delete_from_trash(sync, filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not ok:
            raise HTTPException(status_code=404, detail="Foto nel cestino non trovata.")
        return {"deleted": True, "trash": _serialize_trash(sync)}

    @app.post("/api/trash/empty", dependencies=[Depends(require_auth)])
    def trigger_empty_trash():
        sync = get_sync_dir()
        deleted_count = empty_trash(sync)
        return {"deleted_count": deleted_count, "trash": _serialize_trash(sync)}

    @app.post("/api/items/{folder}/photos", dependencies=[Depends(require_auth)])
    async def add_photos(folder: str, files: list[UploadFile] = File(...)):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        raw_files: list[tuple[str, bytes]] = []
        for f in files:
            raw_files.append((f.filename or "foto.jpg", await f.read()))
        try:
            saved_folder, saved_paths = save_uploaded_photos(get_sync_dir(), folder, raw_files)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        state = get_state()
        return {
            "folder": saved_folder,
            "uploaded": len(saved_paths),
            "item": _serialize_item(saved_folder, state.get_processed(saved_folder), get_sync_dir()),
        }

    @app.delete("/api/items/{folder}/photos/{filename}", dependencies=[Depends(require_auth)])
    def delete_photo(folder: str, filename: str):
        sync = get_sync_dir()
        try:
            target = resolve_photo_path(sync, folder, filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not target or not target.exists():
            raise HTTPException(status_code=404, detail="Foto non trovata.")
        old_photos = resolve_folder_photos(sync, folder)
        removed_idx = next((i for i, p in enumerate(old_photos) if p.name == filename), None)
        move_to_trash(sync, target, origin_folder=folder)

        # Re-index photo_order if present
        state = get_state()
        rec = state.get_processed(folder)
        if rec and rec.get("listing_data") and removed_idx is not None:
            ld = ListingData.from_dict(rec["listing_data"])
            if ld.photo_order:
                new_order = []
                for idx in ld.photo_order:
                    if idx == removed_idx:
                        continue
                    new_order.append(idx - 1 if idx > removed_idx else idx)
                ld.photo_order = new_order
                state.update(folder, listing_data=ld)
        return {
            "deleted": True,
            "trashed": True,
            "item": _serialize_item(folder, state.get_processed(folder), sync),
            "trash": _serialize_trash(sync),
        }

    # --- Protected Media Endpoints ---

    @app.get("/api/media/trash/{filename}")
    def serve_trash_photo(
        request: Request,
        filename: str,
        thumb: bool = Query(default=False),
        mt: str | None = Query(default=None),
    ):
        try:
            filename = validate_segment(filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        require_media_auth(request, f"trash:{filename}", mt)
        path = resolve_trash_photo(get_sync_dir(), filename)
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Foto nel cestino non trovata.")
        if thumb:
            try:
                tpath = ensure_thumbnail(path, "__trash__")
                return FileResponse(tpath, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=120"})
            except Exception:
                pass
        return FileResponse(path, headers={"Cache-Control": "private, max-age=120"})

    @app.get("/api/media/inbox/{filename}")
    def serve_inbox_photo(
        request: Request,
        filename: str,
        thumb: bool = Query(default=False),
        web: bool = Query(default=False),
        mt: str | None = Query(default=None),
    ):
        try:
            filename = validate_segment(filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        require_media_auth(request, f"inbox:{filename}", mt)
        path = resolve_inbox_photo(get_sync_dir(), filename)
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Foto non trovata.")
        if thumb:
            try:
                tpath = ensure_thumbnail(path, "__inbox__")
                return FileResponse(tpath, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=120"})
            except Exception:
                pass
        if web:
            try:
                wpath = ensure_thumbnail(path, "__inbox__", max_size=1280)
                return FileResponse(wpath, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=120"})
            except Exception:
                pass
        return FileResponse(path, headers={"Cache-Control": "private, max-age=120"})

    @app.get("/api/media/photo/{folder}/{filename}")
    def serve_photo(
        request: Request,
        folder: str,
        filename: str,
        thumb: bool = Query(default=False),
        web: bool = Query(default=False),
        vinted: bool = Query(default=False),
        mt: str | None = Query(default=None),
    ):
        try:
            folder = validate_segment(folder)
            filename = validate_segment(filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        require_media_auth(request, f"photo:{folder}/{filename}", mt)
        path = resolve_photo_path(get_sync_dir(), folder, filename)
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Foto non trovata.")
        if thumb:
            try:
                tpath = ensure_thumbnail(path, folder)
                return FileResponse(tpath, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})
            except Exception:
                pass
        if web:
            try:
                wpath = ensure_thumbnail(path, folder, max_size=1280)
                return FileResponse(wpath, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})
            except Exception:
                pass
        if vinted:
            try:
                vpath = prepare_vinted_photo(path)
                ext = vpath.suffix.lower()
                media_type = {
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".png": "image/png",
                    ".webp": "image/webp",
                }.get(ext, "image/jpeg")
                return FileResponse(vpath, media_type=media_type, headers={"Cache-Control": "private, max-age=300"})
            except Exception:
                pass
        return FileResponse(path, headers={"Cache-Control": "private, max-age=300"})

    @app.get("/api/media/screenshot/{folder}")
    def serve_screenshot(
        request: Request,
        folder: str,
        mt: str | None = Query(default=None),
    ):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        require_media_auth(request, f"screenshot:{folder}", mt)
        shot = draft_screenshot_path(folder)
        if not shot.exists():
            raise HTTPException(status_code=404, detail="Screenshot bozza non disponibile.")
        return FileResponse(shot, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.post("/api/media/optimize", dependencies=[Depends(require_auth)])
    def optimize_media_photos(body: OptimizePhotosRequest | None = None):
        if jobs.is_running():
            raise HTTPException(
                status_code=409,
                detail="Attendi la fine del job in corso prima di ottimizzare le foto.",
            )
        sync = get_sync_dir()
        dry_run = bool(body.dry_run) if body else False
        if not sync.exists():
            return {
                "checked": 0,
                "oversized": 0,
                "optimized": 0,
                "saved_bytes": 0,
                "dry_run": dry_run,
                "items": [],
                "errors": [],
            }
        return optimize_sync_dir_photos(sync, dry_run=dry_run)

    # --- Style Cache & Listing Patterns ---

    @app.get("/api/style", dependencies=[Depends(require_auth)])
    def get_style():
        meta = get_state().get_style_meta()
        return {
            "listings": meta["listings"],
            "fetched_at": meta["fetched_at"],
            "sample_size": get_style_limit(),
        }

    @app.put("/api/style", dependencies=[Depends(require_auth)])
    def save_style(body: StyleSavePayload):
        cleaned: list[dict[str, str]] = []
        for entry in body.listings:
            title = (entry.title or "").strip()
            description = (entry.description or "").strip()
            if not title and not description:
                continue
            cleaned.append(
                {
                    "title": title,
                    "description": description,
                    "price": (entry.price or "").strip(),
                    "brand": (entry.brand or "").strip(),
                    "size": (entry.size or "").strip(),
                    "category": (entry.category or "").strip(),
                }
            )
            if len(cleaned) >= 50:
                break
        state = get_state()
        state.set_style_cache(cleaned)
        meta = state.get_style_meta()
        return {
            "saved": len(cleaned),
            "listings": meta["listings"],
            "fetched_at": meta["fetched_at"],
            "sample_size": get_style_limit(),
        }

    @app.get("/api/templates", dependencies=[Depends(require_auth)])
    def get_templates():
        return {"templates": get_state().get_templates()}

    @app.put("/api/templates", dependencies=[Depends(require_auth)])
    def save_templates(body: TemplatesPayload):
        saved = get_state().set_templates(body.model_dump())
        return {"templates": saved}

    @app.post("/api/templates/reset", dependencies=[Depends(require_auth)])
    def reset_templates():
        saved = get_state().set_templates(DEFAULT_TEMPLATES)
        return {"templates": saved}

    # --- Syncthing Auto-Watcher ---

    @app.get("/api/watcher/status", dependencies=[Depends(require_auth)])
    def watcher_status():
        return {"watcher": watcher.status()}

    @app.post("/api/watcher/toggle", dependencies=[Depends(require_auth)])
    def watcher_toggle(body: WatcherToggleRequest):
        return {"watcher": watcher.set_enabled(body.enabled)}

    # --- Barcode Research Action ---

    @app.post("/api/items/{folder}/barcode", dependencies=[Depends(require_auth)])
    def item_barcode_research(folder: str, body: BarcodeActionRequest):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        raw_input = (body.query or body.barcode or "").strip()
        classified = classify_lookup_query(raw_input, allow_generic=True)
        if not classified:
            raise HTTPException(
                status_code=400,
                detail="Inserisci un codice a barre, un contenuto QR/link oppure il nome del prodotto (almeno 2 caratteri).",
            )
        query_str, query_kind = classified
        if body.reanalyze:
            try:
                job = jobs.start_scan(
                    [folder],
                    barcode_overrides={folder: query_str},
                    product_type=body.product_type,
                )
                return {"barcode": query_str, "query": query_str, "kind": query_kind, "job": job}
            except JobBusyError as e:
                raise HTTPException(status_code=409, detail=str(e))
        # Save lookup reference without regenerating yet
        state = get_state()
        existing = state.get_processed(folder) or {}
        info = dict(existing.get("barcode_info") or {})
        info.update({"barcode": query_str, "query": query_str, "kind": query_kind})
        updated = state.update(folder, barcode_info=info)
        return {
            "barcode": query_str,
            "query": query_str,
            "kind": query_kind,
            "item": _serialize_item(folder, updated, get_sync_dir()),
        }

    # --- Zero-Token Visual Photo Search & Link Importer ---

    @app.post("/api/items/{folder}/photos/{filename}/visual-search", dependencies=[Depends(require_auth)])
    def visual_search_photo(
        folder: str,
        filename: str,
        request: Request,
        body: VisualSearchRequest | None = None,
    ):
        try:
            folder = validate_segment(folder)
            filename = validate_segment(filename)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        sync = get_sync_dir()
        path = resolve_photo_path(sync, folder, filename)
        if not path or not path.exists():
            raise HTTPException(status_code=404, detail="Foto non trovata.")

        res_id = f"photo:{folder}/{filename}"
        mq = _media_query(res_id, ttl_seconds=900)
        q_str = f"?web=1&{mq}" if mq else "?web=1"
        origin = _resolve_public_origin(request)
        image_url = (
            f"{origin}/api/media/photo/{folder}/{filename}{q_str}"
            if origin
            else f"/api/media/photo/{folder}/{filename}{q_str}"
        )
        external_urls = build_external_lens_urls(image_url)

        available = configured_visual_providers()
        requested_provider = (body.provider if body else None) or ""
        if not available and not requested_provider.strip():
            return {
                "configured": False,
                "available_providers": [],
                "provider": None,
                "best_guesses": [],
                "entities": [],
                "matches": [],
                "external_urls": external_urls,
                "image_url": image_url,
                "hint": (
                    "Nessuna chiave API per ricerca in-app configurata: usa 'Apri su Google Lens' "
                    "oppure aggiungi GOOGLE_VISION_API_KEY (1.000/mese gratis) o SERPAPI_API_KEY in .env su Oracle."
                ),
            }

        try:
            res = search_photo_visually(
                path,
                public_image_url=image_url,
                provider=requested_provider.strip() or None,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Errore ricerca visiva: {e}")

        return {
            "configured": True,
            "available_providers": available,
            "provider": res["provider"],
            "best_guesses": res.get("best_guesses", []),
            "entities": res.get("entities", []),
            "matches": res.get("matches", []),
            "external_urls": external_urls,
            "image_url": image_url,
        }

    @app.post("/api/items/{folder}/import-url", dependencies=[Depends(require_auth)])
    def import_item_from_url(folder: str, body: ImportUrlRequest):
        try:
            folder = validate_segment(folder)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        sync = get_sync_dir()
        state = get_state()
        existing = state.get_processed(folder)
        photos = resolve_folder_photos(sync, folder)
        if existing is None and not photos:
            raise HTTPException(status_code=404, detail="Articolo non trovato.")

        raw_input = (body.url or "").strip()
        if not raw_input:
            raise HTTPException(status_code=400, detail="Inserisci un link prodotto o un codice a barre.")

        report = fetch_product_metadata_zero_token(raw_input)
        title_hint = (body.title_hint or "").strip()
        if not report.get("found") and title_hint:
            report["product_name"] = title_hint
            report["found"] = True
            if raw_input.lower().startswith(("http://", "https://")):
                sources = list(report.get("sources") or [])
                if not any(s.get("url") == raw_input for s in sources):
                    from urllib.parse import urlparse as _up
                    sources.append({"title": _up(raw_input).netloc or "Link", "url": raw_input})
                report["sources"] = sources
            hits = list(report.get("providers_hit") or [])
            if "visual_match_title" not in hits:
                hits.append("visual_match_title")
            report["providers_hit"] = hits

        if not report.get("found"):
            raise HTTPException(
                status_code=422,
                detail="Impossibile estrarre i dati da questo link o codice (il sito potrebbe bloccare la lettura automatica). Prova un altro risultato o inserisci il nome prodotto.",
            )

        existing_ld = (
            ListingData.from_dict(existing["listing_data"])
            if existing and existing.get("listing_data")
            else None
        )
        new_ld = build_listing_from_report(
            report,
            templates=state.get_templates(),
            existing=existing_ld,
            forced_product_type=body.product_type,
            overwrite=body.overwrite_fields,
        )
        cur_status = existing.get("status") if existing else "new"
        next_status: Status | None = Status.ANALYZED if cur_status in ("new", Status.PENDING.value, None, "") else None

        updated = state.update(
            folder,
            status=next_status,
            listing_data=new_ld,
            barcode_info=report,
        )
        return {
            "imported": True,
            "tokens_used": 0,
            "report": report,
            "item": _serialize_item(folder, updated, sync),
        }

    # --- Jobs & SSE ---

    @app.get("/api/jobs/current", dependencies=[Depends(require_auth)])
    def jobs_current():
        return jobs.snapshot()

    @app.get("/api/jobs/stream", dependencies=[Depends(require_auth)])
    async def jobs_stream(request: Request):
        loop = asyncio.get_running_loop()
        job, replay, q = jobs.subscribe(loop)

        async def event_gen():
            try:
                init_payload = {
                    "job": job,
                    "events": replay,
                    "last_dry_run": jobs.last_dry_run,
                    "last_dry_run_at": jobs.last_dry_run_at,
                }
                yield f"event: snapshot\ndata: {json.dumps(init_payload, ensure_ascii=False)}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield f"event: message\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                jobs.unsubscribe(loop, q)

        return StreamingResponse(
            event_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.post("/api/jobs/scan", dependencies=[Depends(require_auth)])
    def run_scan_job(body: ScanJobRequest):
        try:
            job = jobs.start_scan(
                body.folders,
                barcode_overrides=body.barcode_overrides,
                product_type=body.product_type,
            )
            return {"job": job}
        except JobBusyError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/jobs/publish", dependencies=[Depends(require_auth)])
    def run_publish_job(body: PublishJobRequest):
        folders = body.folders
        if not folders:
            # Default: all currently approved items
            state = get_state()
            folders = [
                k for k, v in state.all_processed().items() if v.get("status") == Status.APPROVED.value
            ]
        if not folders:
            raise HTTPException(status_code=400, detail="Nessun articolo selezionato o approvato.")
        try:
            job = jobs.start_publish(folders, draft=body.draft)
            return {"job": job}
        except JobBusyError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/jobs/republish", dependencies=[Depends(require_auth)])
    def run_republish_job(body: RepublishJobRequest):
        only_clean = [str(i).strip() for i in (body.only or []) if str(i).strip().isdigit()]
        try:
            job = jobs.start_republish(
                dry_run=body.dry_run,
                limit=body.limit,
                only=only_clean or None,
            )
            return {"job": job}
        except JobBusyError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/jobs/fetch-style", dependencies=[Depends(require_auth)])
    def run_fetch_style_job(body: FetchStyleRequest):
        try:
            job = jobs.start_fetch_style(body.limit)
            return {"job": job}
        except JobBusyError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/jobs/stop", dependencies=[Depends(require_auth)])
    def stop_job():
        stopped = jobs.stop()
        return {"stopped": stopped}

    # --- Session & Oracle Remote Login ---

    @app.get("/api/session/status", dependencies=[Depends(require_auth)])
    def session_status():
        return {
            "session": jobs.last_session,
            "remote_login": remote_login.status(),
            "busy": jobs.is_running(),
        }

    @app.post("/api/session/check", dependencies=[Depends(require_auth)])
    def session_check():
        try:
            job = jobs.start_session_check()
            return {"job": job}
        except JobBusyError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/session/login/start", dependencies=[Depends(require_auth)])
    def login_start():
        try:
            st = remote_login.start(get_domain())
            return {"remote_login": st}
        except RuntimeError as e:
            raise HTTPException(status_code=409, detail=str(e))

    @app.post("/api/session/login/complete", dependencies=[Depends(require_auth)])
    def login_complete():
        res = remote_login.complete()
        jobs.last_session = res
        return {"session": res, "remote_login": remote_login.status()}

    @app.post("/api/session/login/stop", dependencies=[Depends(require_auth)])
    def login_stop():
        st = remote_login.stop()
        return {"remote_login": st}

    # --- Optional Local Static Frontend Fallback ---

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Endpoint non trovato.")
        index_html = frontend_dist / "index.html"
        if index_html.exists():
            if full_path:
                candidate = (frontend_dist / full_path).resolve()
                try:
                    candidate.relative_to(frontend_dist.resolve())
                    if candidate.is_file():
                        return FileResponse(candidate)
                except ValueError:
                    pass
            return FileResponse(index_html)
        if LEGACY_HTML_PATH.exists():
            return HTMLResponse(LEGACY_HTML_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>Vinted Publisher API attivo</h1><p>Apri la PWA su GitHub Pages o esegui npm run build in frontend/.</p>")

    return app


def serve(port: int = 8765, host: str = "127.0.0.1"):
    """Start the FastAPI web server (used by `vinted web`)."""
    print(f"Vinted Publisher API attiva su http://{host}:{port}  (Ctrl+C per chiudere)")
    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        log_level="info",
        timeout_graceful_shutdown=3,
    )
