from __future__ import annotations
from pathlib import Path
from .models import ProductItem

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def scan_directory(sync_dir: Path) -> list[ProductItem]:
    """Find grouped product subfolders in the sync directory.

    Each subfolder = one product with 1-10 photos.
    Loose images placed directly in `sync_dir` root are handled by `inbox.py`
    (auto-grouped using barcode/QR or covered-lens delimiter shots).
    """
    if not sync_dir.exists():
        return []

    items: list[ProductItem] = []
    subdirs = [d for d in sync_dir.iterdir() if d.is_dir() and not d.name.startswith(".") and not d.name.startswith("~")]

    for d in sorted(subdirs):
        photos = sorted(f for f in d.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS)
        if photos:
            items.append(ProductItem(folder=d.name, photos=photos))

    return items
