from __future__ import annotations
from pathlib import Path
from .models import ProductItem

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}


def scan_directory(sync_dir: Path) -> list[ProductItem]:
    """Find product items in the sync directory.

    Convention: each subfolder = one product with 1-10 photos.
    If no subfolders, each image in root = one single-photo listing.
    """
    if not sync_dir.exists():
        return []

    items: list[ProductItem] = []
    subdirs = [d for d in sync_dir.iterdir() if d.is_dir() and not d.name.startswith(".")]

    if subdirs:
        for d in sorted(subdirs):
            photos = sorted(f for f in d.iterdir() if f.suffix.lower() in IMAGE_EXTS)
            if photos:
                items.append(ProductItem(folder=d.name, photos=photos))
    else:
        for f in sorted(sync_dir.iterdir()):
            if f.suffix.lower() in IMAGE_EXTS:
                items.append(ProductItem(folder=f.stem, photos=[f]))

    return items
