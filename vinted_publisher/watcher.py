"""Background Syncthing folder watcher: detects settled new product folders and triggers barcode + AI analysis."""
from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from .jobs import JobBusyError, JobManager
from .media import HINT_EXTS, IMAGE_EXTS
from .models import StateStore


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
    """Polls SYNC_DIR and automatically runs barcode lookup + Gemini draft generation for new settled folders."""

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
        self._enabled = env_enabled if enabled is None else enabled
        self._poll_interval = float(os.getenv("WATCH_INTERVAL_SECONDS", "8")) if poll_interval is None else poll_interval
        self._settle_seconds = float(os.getenv("WATCH_SETTLE_SECONDS", "12")) if settle_seconds is None else settle_seconds

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        # folder -> (signature, first_seen_stable_monotonic)
        self._pending: dict[str, tuple[tuple[int, float], float]] = {}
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

        if not self._api_key_fn():
            return []

        state = self._state_fn()
        state.reload()
        state.prune_missing(sync)

        ready: list[str] = []
        seen_now: set[str] = set()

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
            if state.is_processed(folder):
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
