"""Background Syncthing folder watcher: detects settled new product folders and triggers barcode + AI analysis."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from .inbox import has_root_syncthing_temp, process_inbox, root_inbox_signature
from .jobs import JobBusyError, JobManager
from .media import HINT_EXTS, IMAGE_EXTS
from .models import StateStore
from .visual_search import auto_visual_search_enabled


def _has_syncthing_temp_files(folder_path: Path) -> bool:
    """Return True if Syncthing is still transferring files into this folder."""
    try:
        for entry in folder_path.iterdir():
            name = entry.name
            if name.startswith(".syncthing.") or name.startswith("~syncthing~") or name.endswith(".tmp"):
                return True
    except OSError:
        return True
    return False


def _folder_signature(folder_path: Path) -> tuple[int, float]:
    """Return (image_count, latest_mtime) for stability detection."""
    count = 0
    latest = 0.0
    try:
        for entry in folder_path.iterdir():
            if not entry.is_file() or entry.name.startswith("."):
                continue
            suf = entry.suffix.lower()
            if suf in IMAGE_EXTS:
                count += 1
                try:
                    latest = max(latest, entry.stat().st_mtime)
                except OSError:
                    pass
            elif suf in HINT_EXTS:
                try:
                    latest = max(latest, entry.stat().st_mtime)
                except OSError:
                    pass
    except OSError:
        return 0, 0.0
    return count, latest


class SyncWatcher:
    """Polls SYNC_DIR, auto-groups flat inbox photos by barcode/QR or covered-lens delimiter, and triggers analysis."""

    def __init__(
        self,
        *,
        sync_dir_fn: Callable[[], Path],
        state_fn: Callable[[], StateStore],
        api_key_fn: Callable[[], str],
        jobs: JobManager,
        enabled: bool | None = None,
        poll_interval: float | None = None,
        settle_seconds: float | None = None,
    ):
        self._sync_dir_fn = sync_dir_fn
        self._state_fn = state_fn
        self._api_key_fn = api_key_fn
        self._jobs = jobs

        env_enabled = (os.getenv("AUTO_WATCH_SYNC", "true").strip().lower() in {"1", "true", "yes", "on"})
        if enabled is None:
            saved_enabled = self._state_fn().get_watcher_enabled()
            self._enabled = env_enabled if saved_enabled is None else saved_enabled
        else:
            self._enabled = enabled
        self._poll_interval = float(os.getenv("WATCH_INTERVAL_SECONDS", "8")) if poll_interval is None else poll_interval
        self._settle_seconds = float(os.getenv("WATCH_SETTLE_SECONDS", "12")) if settle_seconds is None else settle_seconds
        self._inbox_settle_seconds = (
            float(os.getenv("WATCH_INBOX_SETTLE_SECONDS", "45")) if settle_seconds is None else settle_seconds
        )

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        # folder -> (signature, first_seen_stable_monotonic)
        self._pending: dict[str, tuple[tuple[int, float], float]] = {}
        # flat root inbox settle state: (signature, first_seen_stable_monotonic)
        self._root_pending: tuple[tuple[int, float, int], float] | None = None
        self._decode_cache: dict[str, tuple[tuple[int, int], dict[str, Any]]] = {}
        self._last_check_at: str | None = None
        self._last_triggered: dict[str, str] | None = None
        self._last_error: str | None = None

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._loop, name="sync-watcher", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop_event.set()

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        with self._lock:
            self._enabled = enabled
            if not enabled:
                self._pending.clear()
                self._root_pending = None
        try:
            st = self._state_fn()
            st.reload()
            st.set_watcher_enabled(enabled)
        except Exception:
            pass
        return self.status()

    def status(self) -> dict[str, Any]:
        sync = self._sync_dir_fn()
        with self._lock:
            return {
                "enabled": self._enabled,
                "sync_dir": str(sync),
                "sync_dir_exists": sync.exists(),
                "gemini_configured": bool(self._api_key_fn()),
                "poll_interval": self._poll_interval,
                "settle_seconds": self._settle_seconds,
                "inbox_settle_seconds": self._inbox_settle_seconds,
                "settling_folders": sorted(self._pending.keys()),
                "last_check_at": self._last_check_at,
                "last_triggered": dict(self._last_triggered) if self._last_triggered else None,
                "last_error": self._last_error,
            }

    def scan_once(self) -> list[str]:
        """Run one poll tick (also usable directly in unit tests). Returns folders triggered."""
        now_mono = time.monotonic()
        with self._lock:
            self._last_check_at = datetime.now().isoformat()
            if not self._enabled:
                return []

        sync = self._sync_dir_fn()
        if not sync.exists() or not sync.is_dir():
            return []

        ready: list[str] = []

        # 1. Flat inbox in SYNC_DIR root: settle first, then split by barcode/QR or dark shot (0 tokens)
        if has_root_syncthing_temp(sync):
            with self._lock:
                self._root_pending = None
        else:
            root_sig = root_inbox_signature(sync)
            if root_sig[0] > 0:
                should_process_root = False
                with self._lock:
                    if self._root_pending is None or self._root_pending[0] != root_sig:
                        self._root_pending = (root_sig, now_mono)
                    elif now_mono - self._root_pending[1] >= self._inbox_settle_seconds:
                        should_process_root = True
                if should_process_root:
                    try:
                        res = process_inbox(sync, cache=self._decode_cache)
                        for item in res.get("created") or []:
                            ready.append(item["folder"])
                        # Refresh root signature after moving completed groups
                        after_sig = root_inbox_signature(sync)
                        with self._lock:
                            self._root_pending = (after_sig, now_mono) if after_sig[0] > 0 else None
                    except Exception as e:
                        with self._lock:
                            self._last_error = str(e)
            else:
                with self._lock:
                    self._root_pending = None

        if not self._api_key_fn() and not auto_visual_search_enabled():
            return []

        state = self._state_fn()
        state.reload()
        state.prune_missing(sync)

        seen_now: set[str] = set()
        ready_set = set(ready)

        try:
            subdirs = sorted(
                d for d in sync.iterdir()
                if d.is_dir() and not d.name.startswith(".") and not d.name.startswith("~")
            )
        except OSError as e:
            with self._lock:
                self._last_error = str(e)
            return []

        for d in subdirs:
            folder = d.name
            if folder in ready_set or state.is_processed(folder):
                continue
            if _has_syncthing_temp_files(d):
                # Still syncing from phone: reset settle timer
                seen_now.add(folder)
                with self._lock:
                    self._pending[folder] = ((0, 0.0), now_mono)
                continue

            sig = _folder_signature(d)
            if sig[0] == 0:
                continue

            seen_now.add(folder)
            with self._lock:
                prev = self._pending.get(folder)
                if prev is None or prev[0] != sig:
                    self._pending[folder] = (sig, now_mono)
                elif now_mono - prev[1] >= self._settle_seconds:
                    ready.append(folder)
                    ready_set.add(folder)

        with self._lock:
            for stale in list(self._pending.keys()):
                if stale not in seen_now:
                    self._pending.pop(stale, None)

        if not ready or self._jobs.is_running():
            return []

        # Trigger analysis in a single batch (never auto-publishes; saves as 'analyzed')
        try:
            self._jobs.start_scan(ready, source="auto-watch")
            with self._lock:
                for f in ready:
                    self._pending.pop(f, None)
                self._last_triggered = {
                    "folders": ", ".join(ready),
                    "at": datetime.now().isoformat(),
                }
                self._last_error = None
            return ready
        except JobBusyError:
            return []
        except Exception as e:
            with self._lock:
                self._last_error = str(e)
            return []

    def _loop(self):
        while not self._stop_event.is_set():
            try:
                self.scan_once()
            except Exception as e:
                with self._lock:
                    self._last_error = str(e)
            self._stop_event.wait(self._poll_interval)
