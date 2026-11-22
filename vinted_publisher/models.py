from __future__ import annotations
from dataclasses import dataclass, field, asdict
from pathlib import Path
from enum import Enum
import json
from datetime import datetime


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
    """JSON file tracking processed items and cached style examples."""

    def __init__(self, path: Path):
        self.path = path
        self._data: dict = {"processed": {}, "style_cache": {"listings": [], "fetched_at": ""}}
        if self.path.exists():
            self._data = json.loads(self.path.read_text())

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False))

    def is_processed(self, folder: str) -> bool:
        return folder in self._data["processed"]

    def get_processed(self, folder: str) -> dict | None:
        return self._data["processed"].get(folder)

    def mark(self, folder: str, status: Status, listing_data: ListingData | None = None, listing_id: str | None = None):
        self._data["processed"][folder] = {
            "status": status.value,
            "listing_data": listing_data.to_dict() if listing_data else None,
            "listing_id": listing_id,
            "processed_at": datetime.now().isoformat(),
        }
        self.save()

    def get_style_cache(self) -> list[dict]:
        return self._data["style_cache"]["listings"]

    def set_style_cache(self, listings: list[dict]):
        self._data["style_cache"] = {"listings": listings, "fetched_at": datetime.now().isoformat()}
        self.save()

    def pending_items(self) -> dict[str, dict]:
        return {k: v for k, v in self._data["processed"].items() if v["status"] in (Status.ANALYZED.value, Status.APPROVED.value)}
