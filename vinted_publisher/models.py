from __future__ import annotations
from dataclasses import dataclass, field, asdict
from pathlib import Path
from enum import Enum
import json
from datetime import datetime
from typing import Any

from .templates import merge_templates


class Status(str, Enum):
    PENDING = "pending"
    ANALYZED = "analyzed"
    APPROVED = "approved"
    PUBLISHED = "published"
    DRAFT = "draft"
    SKIPPED = "skipped"


@dataclass
class ProductItem:
    folder: str
    photos: list[Path] = field(default_factory=list)


@dataclass
class ListingData:
    title: str = ""
    description: str = ""
    category_path: list[str] = field(default_factory=list)
    brand: str = ""
    size: str = ""
    condition: str = ""
    color: str = ""
    material: str = ""
    gender: str = ""
    price: float = 0.0
    photo_order: list[int] = field(default_factory=list)
    product_type: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> ListingData:
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class ProcessedItem:
    folder: str
    status: Status
    listing_data: ListingData | None = None
    listing_id: str | None = None
    processed_at: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.listing_data:
            d["listing_data"] = self.listing_data.to_dict()
        return d


class StateStore:
    """JSON file tracking processed items, barcode research reports, templates, and cached style examples."""

    def __init__(self, path: Path):
        self.path = path
        self._data: dict = {
            "processed": {},
            "style_cache": {"listings": [], "fetched_at": ""},
            "templates": merge_templates(None),
        }
        self.reload()

    def reload(self):
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    loaded.setdefault("processed", {})
                    loaded.setdefault("style_cache", {"listings": [], "fetched_at": ""})
                    loaded["templates"] = merge_templates(loaded.get("templates"))
                    self._data = loaded
            except json.JSONDecodeError:
                pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def is_processed(self, folder: str) -> bool:
        return folder in self._data["processed"]

    def get_processed(self, folder: str) -> dict | None:
        return self._data["processed"].get(folder)

    def all_processed(self) -> dict[str, dict]:
        return dict(self._data["processed"])

    def mark(
        self,
        folder: str,
        status: Status,
        listing_data: ListingData | None = None,
        listing_id: str | None = None,
        barcode_info: dict[str, Any] | None = None,
    ):
        prev = self._data["processed"].get(folder) or {}
        record = {
            "status": status.value,
            "listing_data": listing_data.to_dict() if listing_data else None,
            "listing_id": listing_id,
            "processed_at": datetime.now().isoformat(),
        }
        effective_barcode = barcode_info if barcode_info is not None else prev.get("barcode_info")
        if effective_barcode is not None:
            record["barcode_info"] = effective_barcode
        self._data["processed"][folder] = record
        self.save()

    def update(
        self,
        folder: str,
        *,
        status: Status | None = None,
        listing_data: ListingData | None = None,
        listing_id: str | None = None,
        barcode_info: dict[str, Any] | None = None,
    ) -> dict:
        existing = self._data["processed"].get(folder) or {
            "status": Status.PENDING.value,
            "listing_data": None,
            "listing_id": None,
            "processed_at": "",
        }
        if status is not None:
            existing["status"] = status.value
        if listing_data is not None:
            existing["listing_data"] = listing_data.to_dict()
        if listing_id is not None:
            existing["listing_id"] = listing_id
        if barcode_info is not None:
            existing["barcode_info"] = barcode_info
        existing["processed_at"] = datetime.now().isoformat()
        self._data["processed"][folder] = existing
        self.save()
        return existing

    def batch_update_listing_data(self, updates: dict[str, dict[str, Any]]) -> int:
        """Atomically update listing_data for multiple already-tracked folders in a single save."""
        count = 0
        now = datetime.now().isoformat()
        for folder, ld_dict in updates.items():
            rec = self._data["processed"].get(folder)
            if not isinstance(rec, dict):
                continue
            rec["listing_data"] = ld_dict
            rec["processed_at"] = now
            count += 1
        if count:
            self.save()
        return count

    def remove(self, folder: str) -> bool:
        if folder in self._data["processed"]:
            del self._data["processed"][folder]
            self.save()
            return True
        return False

    def prune_missing(self, sync_dir: Path, scanned_folders: set[str] | None = None) -> list[str]:
        """Remove unpublished state entries whose folder/files no longer exist in sync_dir.

        Published and draft items are always preserved as history even if local photos are deleted.
        """
        if not sync_dir.exists() or not sync_dir.is_dir():
            return []

        keep_statuses = {Status.PUBLISHED.value, Status.DRAFT.value}
        removed: list[str] = []

        for folder, rec in list(self._data["processed"].items()):
            status = (rec or {}).get("status", "")
            if status in keep_statuses:
                continue
            if scanned_folders is not None and folder in scanned_folders:
                continue

            sub = sync_dir / folder
            if sub.is_dir():
                try:
                    # Keep non-empty directories (e.g. mid-sync .syncthing.*.tmp or photos)
                    if any(sub.iterdir()):
                        continue
                except OSError:
                    continue
            elif scanned_folders is None:
                # Fallback check for root-level single photo matching folder stem
                try:
                    if any(f.is_file() and f.stem == folder for f in sync_dir.iterdir()):
                        continue
                except OSError:
                    continue

            del self._data["processed"][folder]
            removed.append(folder)

        if removed:
            self.save()
        return removed

    def get_style_cache(self) -> list[dict]:
        return self._data["style_cache"].get("listings", [])

    def get_style_meta(self) -> dict:
        sc = self._data.get("style_cache") or {}
        return {
            "listings": sc.get("listings", []),
            "fetched_at": sc.get("fetched_at", ""),
        }

    def set_style_cache(self, listings: list[dict]):
        self._data["style_cache"] = {"listings": listings, "fetched_at": datetime.now().isoformat()}
        self.save()

    def get_templates(self) -> dict[str, Any]:
        return merge_templates(self._data.get("templates"))

    def set_templates(self, templates: dict[str, Any]) -> dict[str, Any]:
        merged = merge_templates(templates)
        self._data["templates"] = merged
        self.save()
        return merged

    def get_watcher_enabled(self) -> bool | None:
        val = self._data.get("watcher_enabled")
        return val if isinstance(val, bool) else None

    def set_watcher_enabled(self, enabled: bool) -> bool:
        self._data["watcher_enabled"] = bool(enabled)
        self.save()
        return bool(enabled)

    def pending_items(self) -> dict[str, dict]:
        return {k: v for k, v in self._data["processed"].items() if v["status"] in (Status.ANALYZED.value, Status.APPROVED.value)}
