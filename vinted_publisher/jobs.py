"""Single-lock background job runner with structured JSON events and multi-client SSE replay."""
from __future__ import annotations

import asyncio
from datetime import datetime
import os
from pathlib import Path
import random
import threading
import time
from typing import Any, Callable

from . import ai, barcode, browser, visual_search
from .inbox import detect_best_code_in_photos, process_inbox
from .media import draft_screenshot_path, ordered_photos, read_folder_hint, resolve_folder_photos
from .models import ListingData, StateStore, Status
from .scanner import scan_directory


class JobBusyError(RuntimeError):
    """Raised when a job is requested while another browser/AI job is running."""


class JobManager:
    """Runs one Playwright/AI job at a time and streams structured events to any connected SSE clients."""

    def __init__(
        self,
        *,
        sync_dir_fn: Callable[[], Path],
        state_fn: Callable[[], StateStore],
        domain_fn: Callable[[], str],
        api_key_fn: Callable[[], str],
        style_limit_fn: Callable[[], int],
        photo_public_url_fn: Callable[[str, str], str | None] | None = None,
    ):
        self._sync_dir_fn = sync_dir_fn
        self._state_fn = state_fn
        self._domain_fn = domain_fn
        self._api_key_fn = api_key_fn
        self._style_limit_fn = style_limit_fn
        self._photo_public_url_fn = photo_public_url_fn

        self.browser_lock = threading.Lock()
        self._meta_lock = threading.Lock()
        self._job_seq = 0
        self._current: dict[str, Any] | None = None
        self._events: list[dict[str, Any]] = []
        self._cancel_event = threading.Event()
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()

        self.last_dry_run: list[dict[str, Any]] = []
        self.last_dry_run_at: str | None = None
        self.last_session: dict[str, Any] | None = None

    def is_running(self) -> bool:
        with self._meta_lock:
            return self._current is not None and self._current["status"] == "running"

    def snapshot(self) -> dict[str, Any]:
        with self._meta_lock:
            return {
                "job": dict(self._current) if self._current else None,
                "events": list(self._events),
                "last_dry_run": list(self.last_dry_run),
                "last_dry_run_at": self.last_dry_run_at,
                "last_session": dict(self.last_session) if self.last_session else None,
            }

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> tuple[dict[str, Any] | None, list[dict[str, Any]], asyncio.Queue]:
        q: asyncio.Queue = asyncio.Queue(maxsize=512)
        with self._meta_lock:
            job = dict(self._current) if self._current else None
            replay = list(self._events)
            self._subscribers.add((loop, q))
        return job, replay, q

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, q: asyncio.Queue):
        with self._meta_lock:
            self._subscribers.discard((loop, q))

    def stop(self) -> bool:
        if not self.is_running():
            return False
        self._cancel_event.set()
        self._emit("log", message="Interruzione richiesta...")
        return True

    def _emit(self, event_type: str, **payload: Any):
        event = {
            "id": len(self._events) + 1,
            "ts": datetime.now().isoformat(),
            "type": event_type,
            "payload": payload,
        }
        with self._meta_lock:
            if self._current:
                event["job_id"] = self._current["id"]
                event["job_kind"] = self._current["kind"]
            self._events.append(event)
            # Keep bounded memory even for huge runs
            if len(self._events) > 2000:
                self._events = self._events[-1500:]
            subs = list(self._subscribers)

        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(self._safe_put, q, event)
            except RuntimeError:
                pass

    @staticmethod
    def _safe_put(q: asyncio.Queue, item: dict[str, Any]):
        try:
            q.put_nowait(item)
        except asyncio.QueueFull:
            pass

    def _launch(self, kind: str, params: dict[str, Any], worker: Callable[[], dict[str, Any]]) -> dict[str, Any]:
        if not self.browser_lock.acquire(blocking=False):
            raise JobBusyError("Un'operazione è già in corso. Attendi il completamento o interrompila.")

        self._cancel_event.clear()
        with self._meta_lock:
            self._job_seq += 1
            job = {
                "id": self._job_seq,
                "kind": kind,
                "params": params,
                "status": "running",
                "started_at": datetime.now().isoformat(),
                "finished_at": None,
                "summary": None,
                "error": None,
                "cancelled": False,
            }
            self._current = job
            self._events = []

        self._emit("job_started", job=dict(job))

        def _runner():
            try:
                summary = worker()
                cancelled = self._cancel_event.is_set()
                with self._meta_lock:
                    assert self._current is not None
                    self._current["status"] = "cancelled" if cancelled else "completed"
                    self._current["cancelled"] = cancelled
                    self._current["finished_at"] = datetime.now().isoformat()
                    self._current["summary"] = summary
                    final_job = dict(self._current)
                self._emit("job_finished", job=final_job)
            except Exception as e:
                with self._meta_lock:
                    assert self._current is not None
                    self._current["status"] = "failed"
                    self._current["finished_at"] = datetime.now().isoformat()
                    self._current["error"] = str(e)
                    final_job = dict(self._current)
                self._emit("job_finished", job=final_job)
            finally:
                try:
                    self.browser_lock.release()
                except RuntimeError:
                    pass

        threading.Thread(target=_runner, daemon=True).start()
        return dict(job)

    # --- Job Starters ---

    def start_scan(
        self,
        folders: list[str] | None = None,
        *,
        barcode_overrides: dict[str, str] | None = None,
        product_type: str | None = None,
        force_ai: bool = False,
        source: str = "manual",
    ) -> dict[str, Any]:
        return self._launch(
            "scan",
            {
                "folders": folders,
                "product_type": product_type,
                "force_ai": force_ai,
                "source": source,
            },
            lambda: self._run_scan(
                folders,
                barcode_overrides=barcode_overrides,
                product_type=product_type,
                force_ai=force_ai,
            ),
        )

    def start_publish(self, folders: list[str], draft: bool = True) -> dict[str, Any]:
        return self._launch("publish", {"folders": folders, "draft": draft}, lambda: self._run_publish(folders, draft))

    def start_republish(
        self,
        *,
        dry_run: bool = True,
        limit: int | None = None,
        only: list[str] | None = None,
    ) -> dict[str, Any]:
        return self._launch(
            "republish",
            {"dry_run": dry_run, "limit": limit, "only": only},
            lambda: self._run_republish(dry_run=dry_run, limit=limit, only=only),
        )

    def start_fetch_style(self, limit: int | None = None) -> dict[str, Any]:
        return self._launch("fetch-style", {"limit": limit}, lambda: self._run_fetch_style(limit))

    def start_session_check(self) -> dict[str, Any]:
        return self._launch("session-check", {}, self._run_session_check)

    # --- Job Implementations ---

    def _run_scan(
        self,
        folders: list[str] | None,
        *,
        barcode_overrides: dict[str, str] | None = None,
        product_type: str | None = None,
        force_ai: bool = False,
    ) -> dict[str, Any]:
        sync_dir = self._sync_dir_fn()
        if not sync_dir.exists():
            raise RuntimeError(f"Cartella SYNC_DIR non trovata: {sync_dir}")

        api_key = self._api_key_fn()
        if not api_key and not visual_search.auto_visual_search_enabled():
            raise RuntimeError("GEMINI_API_KEY non configurata in .env sul server Oracle.")

        state = self._state_fn()
        state.reload()
        style = state.get_style_cache()
        templates = state.get_templates()
        overrides = barcode_overrides or {}

        if folders:
            targets = []
            for f in folders:
                photos = resolve_folder_photos(sync_dir, f)
                if photos:
                    targets.append((f, photos))
        else:
            if state.get_watcher_enabled() is not False:
                inbox_res = process_inbox(sync_dir)
                if inbox_res.get("created"):
                    self._emit(
                        "log",
                        message=f"Raggruppati automaticamente {len(inbox_res['created'])} articoli dalla cartella principale.",
                    )
            scanned = scan_directory(sync_dir)
            targets = [
                (it.folder, it.photos)
                for it in scanned
                if not state.is_processed(it.folder)
                or (state.get_processed(it.folder) or {}).get("status") == Status.PENDING.value
            ]

        total = len(targets)
        self._emit("scan_total", total=total, has_style=bool(style))
        if total == 0:
            self._emit("log", message="Nessun nuovo capo da analizzare.")
            return {"total": 0, "ok": 0, "errors": 0}

        ok = 0
        errors = 0
        model_name = ai.default_gemini_model()

        for idx, (folder, photos) in enumerate(targets, 1):
            if self._cancel_event.is_set():
                break

            state.reload()
            prev_rec = state.get_processed(folder) or {}
            prev_info = prev_rec.get("barcode_info") or {}
            prev_query = prev_info.get("query") or prev_info.get("barcode")
            folder_hint = read_folder_hint(sync_dir, folder)
            if overrides.get(folder):
                candidate_raw, is_explicit = overrides[folder], True
            elif prev_query:
                candidate_raw, is_explicit = prev_query, True
            elif folder_hint:
                candidate_raw, is_explicit = folder_hint, True
            else:
                candidate_raw, is_explicit = folder, False

            classified = barcode.classify_lookup_query(candidate_raw, allow_generic=is_explicit)
            barcode_info = prev_rec.get("barcode_info")
            best_local: dict[str, Any] | None = None

            # 0-token local barcode/QR check inside folder photos (strictly prioritizing 1D barcode > QR)
            if not classified and not folder.lower().startswith(("senza-etichetta", "no-code")):
                best_local = detect_best_code_in_photos(photos)
                if best_local:
                    classified = (best_local["query"], best_local["kind"])

            query_str = classified[0] if classified else None
            query_kind = classified[1] if classified else None

            if classified and query_str and query_kind:
                if query_kind == "QR_URL":
                    stage_msg = "Analisi link QR e ricerca web..."
                elif query_kind == "QR_CODE":
                    stage_msg = f"Ricerca codice / QR {query_str}..."
                elif query_kind == "PRODUCT_NAME":
                    stage_msg = f'Ricerca web prodotto "{query_str}"...'
                else:
                    stage_msg = f"Ricerca approfondita {query_kind} {query_str}..."

                self._emit(
                    "scan_item",
                    index=idx,
                    total=total,
                    folder=folder,
                    state="work",
                    stage="barcode",
                    barcode=query_str,
                    query=query_str,
                    query_kind=query_kind,
                    message=stage_msg,
                )
                try:
                    barcode_info = barcode.research_product(
                        query_str,
                        api_key=api_key,
                        model=model_name,
                        allow_generic=True,
                        force_web=bool(overrides.get(folder)),
                    )
                    if barcode_info is not None:
                        barcode_info["has_label"] = query_kind in barcode.BARCODE_KINDS or query_kind in ("QR_URL", "QR_CODE")
                except Exception:
                    pass

            barcode_found = bool(barcode_info and barcode_info.get("found"))
            should_auto_visual = (
                (not force_ai)
                and visual_search.auto_visual_search_enabled()
                and (not classified or not barcode_found)
            )
            visual_record: dict[str, Any] | None = prev_rec.get("visual_search")
            existing_ld = (
                ListingData.from_dict(prev_rec["listing_data"])
                if prev_rec.get("listing_data")
                else None
            )

            if should_auto_visual:
                skip_files = (
                    {best_local["filename"]}
                    if (best_local and best_local.get("filename"))
                    else set()
                )
                chosen_photo = visual_search.pick_product_photo_for_visual(
                    photos,
                    photo_order=existing_ld.photo_order if existing_ld else None,
                    skip_filenames=skip_files,
                )
                if chosen_photo:
                    self._emit(
                        "scan_item",
                        index=idx,
                        total=total,
                        folder=folder,
                        state="work",
                        stage="visual",
                        barcode=query_str,
                        query=query_str,
                        query_kind=query_kind or "NO_LABEL",
                        message="Ricerca visiva automatica (Vision → Lens, 0 token)...",
                    )
                    pub_url = (
                        self._photo_public_url_fn(folder, chosen_photo.name)
                        if self._photo_public_url_fn
                        else None
                    )
                    try:
                        vis_res = visual_search.auto_visual_search_photo(
                            chosen_photo,
                            public_image_url=pub_url,
                        )
                    except Exception:
                        vis_res = None

                    if vis_res:
                        vis_report, selected_url = visual_search.build_report_from_visual_search(vis_res)
                        visual_record = {
                            "provider": vis_res.get("provider"),
                            "providers_tried": vis_res.get("providers_tried", []),
                            "photo_filename": chosen_photo.name,
                            "best_guesses": vis_res.get("best_guesses", []),
                            "entities": vis_res.get("entities", []),
                            "matches": vis_res.get("matches", []),
                            "selected_url": selected_url,
                            "searched_at": vis_res.get("searched_at") or datetime.now().isoformat(),
                        }
                        if vis_report is not None and vis_report.get("found"):
                            listing = visual_search.build_listing_from_report(
                                vis_report,
                                templates=templates,
                                existing=existing_ld,
                                forced_product_type=product_type,
                                overwrite=True,
                            )
                            if existing_ld and existing_ld.photo_order:
                                listing.photo_order = list(existing_ld.photo_order)
                            state.reload()
                            state.mark(
                                folder,
                                Status.ANALYZED,
                                listing_data=listing,
                                barcode_info=vis_report,
                                visual_search=visual_record,
                            )
                            ok += 1
                            prov_label = (
                                "Google Lens"
                                if vis_res.get("provider") in {"serpapi", "searchapi"}
                                else "Google Vision"
                            )
                            self._emit(
                                "scan_item",
                                index=idx,
                                total=total,
                                folder=folder,
                                state="ok",
                                title=listing.title,
                                price=listing.price,
                                product_type=listing.product_type,
                                barcode=vis_report.get("barcode"),
                                query=vis_report.get("query"),
                                query_kind="VISUAL_MATCH",
                                barcode_found=True,
                                tokens_used=0,
                                visual_provider=vis_res.get("provider"),
                                message=f"Identificato via {prov_label} (0 token)",
                            )
                            continue

            no_label = not bool(classified)
            found_label = (
                f" ({barcode_info['product_name'][:40]})"
                if barcode_info and barcode_info.get("found") and barcode_info.get("product_name")
                else ""
            )
            self._emit(
                "scan_item",
                index=idx,
                total=total,
                folder=folder,
                state="work",
                stage="ai",
                barcode=query_str,
                query=query_str,
                query_kind=query_kind or "NO_LABEL",
                message=(
                    f"Senza etichetta: analisi foto + web in chiamata unica ({len(photos)} foto)..."
                    if no_label
                    else f"Generazione bozza AI da {len(photos)} foto{found_label}..."
                ),
            )
            try:
                if not api_key:
                    raise RuntimeError("Ricerca visiva senza riscontro e GEMINI_API_KEY non configurata in .env.")
                web_sources: list[dict[str, str]] = []
                listing = ai.analyze_and_generate(
                    photos,
                    style,
                    api_key,
                    model=model_name,
                    barcode_report=barcode_info,
                    templates=templates,
                    forced_product_type=product_type,
                    enable_web_search=no_label,
                    web_sources_out=web_sources,
                )
                if no_label:
                    barcode_info = {
                        "barcode": "",
                        "query": "",
                        "kind": "NO_LABEL",
                        "found": False,
                        "has_label": False,
                        "sources": web_sources,
                        "providers_hit": ["vision_web_search"] if web_sources else ["vision_only"],
                        "searched_at": datetime.now().isoformat(),
                    }
                state.reload()
                state.mark(
                    folder,
                    Status.ANALYZED,
                    listing_data=listing,
                    barcode_info=barcode_info,
                    visual_search=visual_record,
                )
                ok += 1
                self._emit(
                    "scan_item",
                    index=idx,
                    total=total,
                    folder=folder,
                    state="ok",
                    title=listing.title,
                    price=listing.price,
                    product_type=listing.product_type,
                    barcode=(barcode_info.get("barcode") if barcode_info else None) or query_str,
                    query=(barcode_info.get("query") if barcode_info else None) or query_str,
                    query_kind=(barcode_info.get("kind") if barcode_info else None) or query_kind or "NO_LABEL",
                    barcode_found=bool(barcode_info and barcode_info.get("found")),
                    message="Bozza pronta per revisione",
                )
            except Exception as e:
                errors += 1
                state.reload()
                if not state.is_processed(folder):
                    state.mark(
                        folder,
                        Status.PENDING,
                        barcode_info=barcode_info,
                        visual_search=visual_record,
                    )
                elif visual_record is not None:
                    state.update(
                        folder,
                        barcode_info=barcode_info,
                        visual_search=visual_record,
                    )
                self._emit("scan_item", index=idx, total=total, folder=folder, state="err", message=str(e))

        return {"total": total, "ok": ok, "errors": errors}

    def _run_publish(self, folders: list[str], draft: bool) -> dict[str, Any]:
        sync_dir = self._sync_dir_fn()
        domain = self._domain_fn()
        state = self._state_fn()
        state.reload()

        queue: list[tuple[str, ListingData]] = []
        for folder in folders:
            rec = state.get_processed(folder)
            if rec and rec.get("listing_data"):
                queue.append((folder, ListingData.from_dict(rec["listing_data"])))

        total = len(queue)
        self._emit("publish_total", total=total, draft=draft)
        if total == 0:
            self._emit("log", message="Nessun articolo valido da pubblicare.")
            return {"total": 0, "ok": 0, "errors": 0, "draft": draft}

        ok = 0
        errors = 0
        results: list[dict[str, Any]] = []

        for idx, (folder, ld) in enumerate(queue, 1):
            if self._cancel_event.is_set():
                break
            photos = ordered_photos(resolve_folder_photos(sync_dir, folder), ld.photo_order)
            if not photos:
                errors += 1
                self._emit("publish_item", index=idx, total=total, folder=folder, title=ld.title, state="err", message="Nessuna foto trovata nella cartella")
                results.append({"folder": folder, "status": "error", "error": "Nessuna foto"})
                continue

            self._emit(
                "publish_item",
                index=idx,
                total=total,
                folder=folder,
                title=ld.title,
                price=ld.price,
                state="work",
                message="Compilazione bozza su Vinted..." if draft else "Pubblicazione su Vinted...",
            )
            shot_path = draft_screenshot_path(folder)

            def step_cb(msg: str, _idx=idx, _folder=folder, _ld=ld):
                self._emit(
                    "publish_item",
                    index=_idx,
                    total=total,
                    folder=_folder,
                    title=_ld.title,
                    price=_ld.price,
                    state="work",
                    message=msg,
                )

            try:
                res = browser.create_listing(
                    domain=domain,
                    title=ld.title,
                    description=ld.description,
                    category_path=ld.category_path,
                    brand=ld.brand,
                    size=ld.size,
                    condition=ld.condition,
                    color=ld.color,
                    price=ld.price,
                    photos=photos,
                    draft=draft,
                    headed=browser.default_headed(),
                    screenshot_path=shot_path if draft else None,
                    material=ld.material,
                    gender=ld.gender,
                    error_screenshot_path=shot_path,
                    progress_cb=step_cb,
                )
                if not draft:
                    # Drop stale error/draft screenshots once the listing is really online
                    try:
                        shot_path.unlink(missing_ok=True)
                    except OSError:
                        pass
                new_status = Status.DRAFT if draft else Status.PUBLISHED
                state.reload()
                state.mark(folder, new_status, listing_data=ld, listing_id=res)
                ok += 1
                self._emit(
                    "publish_item",
                    index=idx,
                    total=total,
                    folder=folder,
                    title=ld.title,
                    price=ld.price,
                    state="ok",
                    draft=draft,
                    listing_id=res,
                    has_screenshot=bool(shot_path and shot_path.exists()),
                    message="Screenshot bozza salvato" if draft else "Pubblicato su Vinted",
                )
                results.append({"folder": folder, "status": new_status.value, "listing_id": res})
            except Exception as e:
                errors += 1
                self._emit(
                    "publish_item",
                    index=idx,
                    total=total,
                    folder=folder,
                    title=ld.title,
                    state="err",
                    message=str(e),
                    has_screenshot=shot_path.exists(),
                )
                results.append({"folder": folder, "status": "error", "error": str(e)})

            if idx < total and not self._cancel_event.is_set():
                wait = int(round(random.uniform(15, 45)))
                for remaining in range(wait, 0, -1):
                    if self._cancel_event.is_set():
                        break
                    self._emit("delay", remaining=remaining, total=wait)
                    time.sleep(1)
                self._emit("delay", remaining=0, total=wait)

        return {"total": total, "ok": ok, "errors": errors, "draft": draft, "results": results}

    def _run_republish(self, *, dry_run: bool, limit: int | None, only: list[str] | None) -> dict[str, Any]:
        domain = self._domain_fn()

        def cb(ev: dict[str, Any]):
            ev_type = ev.pop("type", "log")
            self._emit(ev_type, **ev)

        # Headless scraping of the wardrobe returns 0 items on Vinted: always headed
        results = browser.republish(
            domain=domain,
            headed=True,
            dry_run=dry_run,
            limit=limit,
            only=only or None,
            progress_cb=cb,
            cancel_event=self._cancel_event,
        )
        if dry_run:
            with self._meta_lock:
                self.last_dry_run = list(results)
                self.last_dry_run_at = datetime.now().isoformat()

        ok = sum(1 for r in results if r.get("status") in {"ok", "scraped (dry-run)"})
        skipped = sum(1 for r in results if str(r.get("status", "")).startswith("skip"))
        errors = sum(1 for r in results if str(r.get("status", "")).startswith("error"))
        return {
            "total": len(results),
            "ok": ok,
            "skipped": skipped,
            "errors": errors,
            "dry_run": dry_run,
            "results": results,
        }

    def _run_fetch_style(self, limit: int | None) -> dict[str, Any]:
        domain = self._domain_fn()
        n = limit or self._style_limit_fn()

        def cb(ev: dict[str, Any]):
            ev_type = ev.pop("type", "log")
            self._emit(ev_type, **ev)

        listings = browser.fetch_listings(
            domain=domain,
            limit=n,
            headed=browser.default_headed(),
            progress_cb=cb,
            cancel_event=self._cancel_event,
        )
        state = self._state_fn()
        state.reload()
        state.set_style_cache(listings)
        return {"count": len(listings), "fetched_at": state.get_style_meta()["fetched_at"]}

    def _run_session_check(self) -> dict[str, Any]:
        domain = self._domain_fn()
        self._emit("log", message=f"Verifica sessione su {domain}...")
        res = browser.check_session(domain, headed=browser.default_headed())
        with self._meta_lock:
            self.last_session = res
        self._emit("session_result", **res)
        return res
