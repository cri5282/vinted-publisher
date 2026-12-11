"""Soft-delete photo trash stored inside SYNC_DIR/.trash so Syncthing syncs permanent deletion on empty.

Why SYNC_DIR/.trash:
- Hidden dot-folder is ignored by scanner.py, watcher.py, inbox.py, and Android Gallery.
- While in .trash, photos remain safely backed up on both Oracle and the phone.
- Restoring moves the photo back to its original folder (or flat inbox queue).
- Emptying the trash (or permanent single delete) unlinks files inside SYNC_DIR/.trash,
  which Syncthing propagates to permanently delete them from the phone too.
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
from typing import Any

from .media import IMAGE_EXTS, validate_segment

TRASH_DIRNAME = ".trash"
MANIFEST_NAME = "manifest.json"


def trash_dir(sync_dir: Path) -> Path:
    return sync_dir / TRASH_DIRNAME


def _manifest_path(sync_dir: Path) -> Path:
    return trash_dir(sync_dir) / MANIFEST_NAME


def _load_manifest(sync_dir: Path) -> dict[str, dict[str, Any]]:
    mp = _manifest_path(sync_dir)
    if not mp.is_file():
        return {}
    try:
        data = json.loads(mp.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_manifest(sync_dir: Path, data: dict[str, dict[str, Any]]) -> None:
    tdir = trash_dir(sync_dir)
    mp = _manifest_path(sync_dir)
    if not data:
        mp.unlink(missing_ok=True)
        _cleanup_empty_trash_dir(tdir)
        return
    tdir.mkdir(parents=True, exist_ok=True)
    tmp = mp.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(mp)


def _cleanup_empty_trash_dir(tdir: Path) -> None:
    if not tdir.is_dir():
        return
    try:
        remaining = [p for p in tdir.iterdir() if p.name != MANIFEST_NAME]
        if not remaining:
            (tdir / MANIFEST_NAME).unlink(missing_ok=True)
            tdir.rmdir()
    except OSError:
        pass


def _unique_dest(directory: Path, desired_name: str) -> Path:
    p = directory / desired_name
    if not p.exists():
        return p
    stem = Path(desired_name).stem
    suffix = Path(desired_name).suffix
    idx = 2
    while True:
        cand = directory / f"{stem}_{idx}{suffix}"
        if not cand.exists():
            return cand
        idx += 1


def move_to_trash(
    sync_dir: Path,
    photo_path: Path,
    *,
    origin_folder: str | None = None,
) -> dict[str, Any]:
    """Move a photo file into SYNC_DIR/.trash and record its origin metadata."""
    tdir = trash_dir(sync_dir)
    tdir.mkdir(parents=True, exist_ok=True)
    dest = _unique_dest(tdir, photo_path.name)
    shutil.move(str(photo_path), str(dest))

    manifest = _load_manifest(sync_dir)
    entry = {
        "filename": dest.name,
        "original_name": photo_path.name,
        "origin_folder": origin_folder,
        "trashed_at": datetime.now().isoformat(),
    }
    manifest[dest.name] = entry
    _save_manifest(sync_dir, manifest)
    return entry


def list_trash(sync_dir: Path) -> list[dict[str, Any]]:
    """Return all trashed photo entries sorted newest-trashed first."""
    tdir = trash_dir(sync_dir)
    if not tdir.is_dir():
        return []

    manifest = _load_manifest(sync_dir)
    entries: list[dict[str, Any]] = []
    present: set[str] = set()

    try:
        files = [
            p
            for p in tdir.iterdir()
            if p.is_file()
            and not p.name.startswith(".")
            and p.name != MANIFEST_NAME
            and p.suffix.lower() in IMAGE_EXTS
        ]
    except OSError:
        return []

    for p in files:
        present.add(p.name)
        meta = manifest.get(p.name) or {}
        trashed_at = str(meta.get("trashed_at") or "")
        if not trashed_at:
            try:
                trashed_at = datetime.fromtimestamp(p.stat().st_mtime).isoformat()
            except OSError:
                trashed_at = ""
        entries.append(
            {
                "filename": p.name,
                "original_name": str(meta.get("original_name") or p.name),
                "origin_folder": meta.get("origin_folder"),
                "trashed_at": trashed_at,
                "path": p,
            }
        )

    # Prune stale manifest records if files were removed externally
    stale = [k for k in manifest if k not in present]
    if stale:
        for k in stale:
            manifest.pop(k, None)
        _save_manifest(sync_dir, manifest)

    entries.sort(key=lambda e: (e["trashed_at"], e["filename"]), reverse=True)
    return entries


def resolve_trash_photo(sync_dir: Path, filename: str) -> Path | None:
    filename = validate_segment(filename)
    candidate = trash_dir(sync_dir) / filename
    if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTS:
        return candidate
    return None


def restore_from_trash(sync_dir: Path, filename: str) -> dict[str, Any]:
    """Restore a trashed photo back to its original folder (or flat inbox queue)."""
    target = resolve_trash_photo(sync_dir, filename)
    if not target:
        raise FileNotFoundError("Foto nel cestino non trovata.")

    manifest = _load_manifest(sync_dir)
    meta = manifest.pop(target.name, {}) or {}
    origin_folder = meta.get("origin_folder")
    original_name = str(meta.get("original_name") or target.name)

    if origin_folder and (sync_dir / origin_folder).is_dir():
        dest_dir = sync_dir / origin_folder
        restored_to = origin_folder
    else:
        dest_dir = sync_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        restored_to = None

    dest = _unique_dest(dest_dir, original_name)
    shutil.move(str(target), str(dest))
    _save_manifest(sync_dir, manifest)
    _cleanup_empty_trash_dir(trash_dir(sync_dir))

    return {
        "filename": dest.name,
        "restored_to": restored_to,
    }


def delete_from_trash(sync_dir: Path, filename: str) -> bool:
    """Permanently delete a single photo from SYNC_DIR/.trash (propagates via Syncthing)."""
    target = resolve_trash_photo(sync_dir, filename)
    if not target:
        return False
    target.unlink(missing_ok=True)
    manifest = _load_manifest(sync_dir)
    manifest.pop(target.name, None)
    _save_manifest(sync_dir, manifest)
    _cleanup_empty_trash_dir(trash_dir(sync_dir))
    return True


def empty_trash(sync_dir: Path) -> int:
    """Permanently delete all photos in SYNC_DIR/.trash (propagates via Syncthing to phone)."""
    entries = list_trash(sync_dir)
    count = 0
    for e in entries:
        p: Path = e["path"]
        try:
            p.unlink(missing_ok=True)
            count += 1
        except OSError:
            pass
    _save_manifest(sync_dir, {})
    _cleanup_empty_trash_dir(trash_dir(sync_dir))
    return count
