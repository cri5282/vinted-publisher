"""On-demand remote Vinted login controller (Playwright headed on Xvfb + optional localhost x11vnc/noVNC)."""
from __future__ import annotations

import asyncio
from datetime import datetime
import os
import shutil
import subprocess
import threading
from typing import Any

from playwright.async_api import async_playwright

from . import browser


class RemoteLoginManager:
    """Opens a persistent headed Chromium on DISPLAY for interactive Vinted login, with optional noVNC."""

    def __init__(self, browser_lock: threading.Lock):
        self._lock = browser_lock
        self._state_lock = threading.Lock()
        self._active = False
        self._started_at: str | None = None
        self._domain: str = "vinted.it"
        self._stop_event = threading.Event()
        self._done_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._vnc_proc: subprocess.Popen | None = None
        self._novnc_proc: subprocess.Popen | None = None
        self._last_result: dict[str, Any] | None = None
        self._error: str | None = None

    @property
    def active(self) -> bool:
        with self._state_lock:
            return self._active

    def status(self) -> dict[str, Any]:
        display = os.getenv("DISPLAY", "")
        vnc_port = int(os.getenv("VNC_PORT", "5900"))
        novnc_port = int(os.getenv("NOVNC_PORT", "6080"))
        public_url = (os.getenv("NOVNC_PUBLIC_URL") or "").strip()
        novnc_web = _find_novnc_web_dir()
        missing: list[str] = []
        if not display:
            missing.append("DISPLAY (avvia Xvfb :99)")
        if not shutil.which("x11vnc"):
            missing.append("x11vnc")
        if not shutil.which("websockify"):
            missing.append("websockify")
        if not novnc_web:
            missing.append("novnc")

        with self._state_lock:
            vnc_running = self._vnc_proc is not None and self._vnc_proc.poll() is None
            novnc_running = self._novnc_proc is not None and self._novnc_proc.poll() is None
            novnc_url = None
            if novnc_running:
                if public_url:
                    novnc_url = public_url
                else:
                    novnc_url = f"http://127.0.0.1:{novnc_port}/vnc.html?autoconnect=1&resize=scale"
            return {
                "active": self._active,
                "started_at": self._started_at,
                "display": display or None,
                "vnc_running": vnc_running,
                "novnc_running": novnc_running,
                "vnc_port": vnc_port,
                "novnc_port": novnc_port,
                "novnc_url": novnc_url,
                "tools_missing": missing,
                "error": self._error,
                "last_result": self._last_result,
            }

    def start(self, domain: str) -> dict[str, Any]:
        with self._state_lock:
            if self._active:
                return self.status()

        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Un'altra operazione browser è già in corso. Attendi o interrompila prima del login.")

        display = os.getenv("DISPLAY", "")
        if not display:
            self._lock.release()
            raise RuntimeError("Nessun display X11 disponibile (variabile DISPLAY vuota). Su Oracle avvia Xvfb su :99.")

        self._stop_event.clear()
        self._done_event.clear()
        with self._state_lock:
            self._active = True
            self._domain = domain
            self._started_at = datetime.now().isoformat()
            self._error = None
            self._last_result = None

        self._start_vnc_stack(display)
        self._thread = threading.Thread(target=self._run_browser, args=(domain,), daemon=True)
        self._thread.start()
        return self.status()

    def complete(self) -> dict[str, Any]:
        """Verify login status inside the open browser, close it cleanly, and stop VNC."""
        if not self.active:
            return self._last_result or {"logged_in": False, "member_id": None, "checked_at": datetime.now().isoformat(), "error": "Nessuna sessione di login attiva."}
        self._stop_event.set()
        self._done_event.wait(timeout=20)
        return self._last_result or {
            "logged_in": False,
            "member_id": None,
            "checked_at": datetime.now().isoformat(),
            "error": self._error,
        }

    def stop(self) -> dict[str, Any]:
        """Cancel the login session and clean up processes."""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._done_event.wait(timeout=10)
        self._stop_vnc_stack()
        return self.status()

    def _start_vnc_stack(self, display: str):
        vnc_port = int(os.getenv("VNC_PORT", "5900"))
        novnc_port = int(os.getenv("NOVNC_PORT", "6080"))
        x11vnc_bin = shutil.which("x11vnc")
        websockify_bin = shutil.which("websockify")
        novnc_web = _find_novnc_web_dir()

        if x11vnc_bin:
            try:
                self._vnc_proc = subprocess.Popen(
                    [
                        x11vnc_bin,
                        "-display",
                        display,
                        "-localhost",
                        "-rfbport",
                        str(vnc_port),
                        "-nopw",
                        "-forever",
                        "-shared",
                        "-quiet",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception as e:
                self._error = f"x11vnc non avviato: {e}"

        if websockify_bin and novnc_web and self._vnc_proc is not None:
            try:
                self._novnc_proc = subprocess.Popen(
                    [
                        websockify_bin,
                        f"--web={novnc_web}",
                        f"127.0.0.1:{novnc_port}",
                        f"127.0.0.1:{vnc_port}",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception as e:
                self._error = f"noVNC non avviato: {e}"

    def _stop_vnc_stack(self):
        for proc_attr in ("_novnc_proc", "_vnc_proc"):
            proc = getattr(self, proc_attr, None)
            if proc is not None:
                try:
                    proc.terminate()
                    proc.wait(timeout=4)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                setattr(self, proc_attr, None)

    def _run_browser(self, domain: str):
        try:
            result = asyncio.run(self._browser_coro(domain))
            with self._state_lock:
                self._last_result = result
        except Exception as e:
            with self._state_lock:
                self._error = str(e)
                self._last_result = {
                    "logged_in": False,
                    "member_id": None,
                    "checked_at": datetime.now().isoformat(),
                    "error": str(e),
                }
        finally:
            self._stop_vnc_stack()
            with self._state_lock:
                self._active = False
            self._done_event.set()
            try:
                self._lock.release()
            except RuntimeError:
                pass

    async def _browser_coro(self, domain: str) -> dict[str, Any]:
        async with async_playwright() as pw:
            ctx = await browser._get_context(pw, headed=True)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            await page.goto(f"https://www.{domain}", wait_until="domcontentloaded")
            await browser._accept_cookies(page)

            # Wait until user clicks "Ho completato il login" or closes browser
            while not self._stop_event.is_set():
                if not ctx.pages:
                    break
                await asyncio.sleep(0.4)

            checked_at = datetime.now().isoformat()
            logged = False
            member_id = None
            err = None
            try:
                if ctx.pages:
                    logged = await browser._is_logged_in(ctx.pages[0], domain)
                    member_id = await browser._extract_member_id(ctx.pages[0]) if logged else None
            except Exception as e:
                err = str(e)
            try:
                await ctx.close()
            except Exception:
                pass
            return {
                "logged_in": logged,
                "member_id": member_id,
                "checked_at": checked_at,
                "error": err,
            }


def _find_novnc_web_dir() -> str | None:
    for candidate in ("/usr/share/novnc", "/usr/share/novnc/utils/../", "/opt/novnc"):
        if os.path.isdir(candidate):
            return candidate
    return None
