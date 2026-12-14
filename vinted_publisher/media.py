"""Media utilities: safe SYNC_DIR access, photo uploads, HEIC conversion, thumbnails, signed URLs."""
from __future__ import annotations

import hashlib
import hmac
import io
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageOps

try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_SUPPORTED = True
except Exception:
    HEIF_SUPPORTED = False

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
CONVERT_TO_JPEG_EXTS = {".heic", ".heif"}
HINT_EXTS = {".txt", ".url"}
HINT_PRIORITY = ("qr.txt", "link.txt", "info.txt", "prodotto.txt")

APP_DATA_DIR = Path.home() / ".vinted-publisher"
THUMBS_DIR = APP_DATA_DIR / "thumbs"
DRAFT_SCREENSHOTS_DIR = APP_DATA_DIR / "draft-screenshots"
VINTED_READY_DIR = APP_DATA_DIR / "vinted-ready"

VINTED_TRIGGER_BYTES = 7 * 1024 * 1024
VINTED_TARGET_BYTES = int(4.5 * 1024 * 1024)
VINTED_TRIGGER_SIDE = 4096
VINTED_TARGET_SIDE = 2560
VINTED_DIRECT_UPLOAD_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def sanitize_folder_name(raw: str) -> str:
    """Turn a user-provided folder name into a safe single path segment."""
    cleaned = raw.strip().lower()
    cleaned = re.sub(r"[^a-z0-9àèéìòù_\-\s]+", "", cleaned)
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-_.")
    if not cleaned or cleaned in {".", ".."}:
        return ""
    return cleaned[:80]


def suggest_folder_slug(raw: str) -> str:
    """Turn a URL, QR payload, or product name into a clean folder name."""
    stripped = raw.strip()
    if stripped.lower().startswith(("http://", "https://")):
        try:
            parsed = urlparse(stripped)
            host = (parsed.hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            host_label = host.split(".")[0] if host else ""
            segs = [s for s in parsed.path.split("/") if s]
            last_seg = ""
            if segs:
                last_seg = re.sub(r"\.(?:html?|php|aspx?)$", "", segs[-1], flags=re.IGNORECASE)
            joined = "-".join(p for p in (host_label, last_seg) if p)
            slug = sanitize_folder_name(joined)
            if slug:
                return slug
        except Exception:
            pass
        return f"qr-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    return sanitize_folder_name(stripped)


def validate_segment(segment: str) -> str:
    """Validate an existing path segment (folder or filename) against traversal."""
    if not segment or "/" in segment or "\\" in segment or segment in {".", ".."}:
        raise ValueError(f"Nome non valido: {segment!r}")
    return segment


def read_folder_hint(sync_dir: Path, folder: str) -> str | None:
    """Read optional sidecar hint file (qr.txt, link.txt, info.txt, prodotto.txt, or *.url) in a folder."""
    folder = validate_segment(folder)
    if not sync_dir.exists():
        return None
    sub = sync_dir / folder
    if not sub.is_dir():
        return None

    candidates: list[Path] = []
    seen: set[Path] = set()
    for name in HINT_PRIORITY:
        p = sub / name
        if p.is_file():
            candidates.append(p)
            seen.add(p)
    try:
        others = sorted(
            (p for p in sub.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in HINT_EXTS and p not in seen),
            key=lambda p: p.name.lower(),
        )
        candidates.extend(others)
    except OSError:
        pass

    for p in candidates:
        try:
            with p.open("rb") as fh:
                raw = fh.read(4096).decode("utf-8", errors="ignore")
        except OSError:
            continue
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            continue
        if p.suffix.lower() == ".url":
            for ln in lines:
                if ln.lower().startswith("url="):
                    val = ln.split("=", 1)[1].strip()
                    if val:
                        return val[:500]
            continue
        return lines[0][:500]
    return None


def resolve_folder_photos(sync_dir: Path, folder: str) -> list[Path]:
    """Return sorted photo paths for a product folder (or legacy root single-file item)."""
    folder = validate_segment(folder)
    if not sync_dir.exists():
        return []
    sub = sync_dir / folder
    if sub.is_dir():
        return sorted(
            (p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS),
            key=lambda p: p.name.lower(),
        )
    # Legacy single-photo root file convention from scanner.py
    matches = sorted(
        (
            p
            for p in sync_dir.iterdir()
            if p.is_file() and p.stem == folder and p.suffix.lower() in IMAGE_EXTS
        ),
        key=lambda p: p.name.lower(),
    )
    return matches


def resolve_photo_path(sync_dir: Path, folder: str, filename: str) -> Path | None:
    """Safely resolve a single photo inside a folder."""
    folder = validate_segment(folder)
    filename = validate_segment(filename)
    for p in resolve_folder_photos(sync_dir, folder):
        if p.name == filename:
            return p
    return None


def ordered_photos(photos: list[Path], photo_order: list[int] | None) -> list[Path]:
    """Apply ListingData.photo_order safely even if photos were added/removed."""
    if not photo_order:
        return list(photos)
    valid = [i for i in photo_order if isinstance(i, int) and 0 <= i < len(photos)]
    seen: set[int] = set()
    result: list[Path] = []
    for i in valid:
        if i not in seen:
            seen.add(i)
            result.append(photos[i])
    for i, p in enumerate(photos):
        if i not in seen:
            result.append(p)
    return result


def _to_rgb_oriented(img: Image.Image) -> Image.Image:
    """Apply EXIF orientation and convert to opaque RGB (compositing alpha over white)."""
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return img.convert("RGB") if img.mode != "RGB" else img


def _save_jpeg_under_limit(
    img: Image.Image,
    target: Path,
    *,
    target_bytes: int = VINTED_TARGET_BYTES,
) -> None:
    """Atomically save `img` as JPEG, stepping quality/size down until <= `target_bytes`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.tmp")
    try:
        for q in (88, 82, 75, 68, 60):
            img.save(tmp, format="JPEG", quality=q, optimize=True)
            if tmp.stat().st_size <= target_bytes:
                tmp.replace(target)
                return
        work = img.copy()
        for _ in range(3):
            if max(work.size) <= 640:
                break
            work = work.resize(
                (max(1, int(work.width * 0.75)), max(1, int(work.height * 0.75))),
                Image.Resampling.LANCZOS,
            )
            for q in (75, 65):
                work.save(tmp, format="JPEG", quality=q, optimize=True)
                if tmp.stat().st_size <= target_bytes:
                    tmp.replace(target)
                    return
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def ensure_jpeg_compatible(path: Path) -> Path:
    """Convert HEIC/HEIF file to JPEG in-place alongside original if needed for AI/Vinted."""
    if path.suffix.lower() not in CONVERT_TO_JPEG_EXTS:
        return path
    target = path.with_suffix(".jpg")
    if target.exists() and target.stat().st_mtime >= path.stat().st_mtime:
        return target
    with Image.open(path) as img:
        out_img = _to_rgb_oriented(img)
    out_img.save(target, format="JPEG", quality=92, optimize=True)
    return target


def prepare_vinted_photo(
    path: Path,
    *,
    cache_dir: Path | None = None,
    trigger_bytes: int = VINTED_TRIGGER_BYTES,
    target_bytes: int = VINTED_TARGET_BYTES,
    trigger_side: int = VINTED_TRIGGER_SIDE,
    target_side: int = VINTED_TARGET_SIDE,
) -> Path:
    """Return a Vinted-ready image path (cached JPEG if oversized/HEIC), leaving original untouched."""
    st = path.stat()
    try:
        with Image.open(path) as raw:
            w, h = raw.size
    except OSError:
        return ensure_jpeg_compatible(path)

    needs_convert = path.suffix.lower() not in VINTED_DIRECT_UPLOAD_EXTS
    if not needs_convert and st.st_size <= trigger_bytes and max(w, h) <= trigger_side:
        return path

    out_dir = cache_dir or VINTED_READY_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    key = f"{path.resolve()}:{target_side}:{target_bytes}"
    cached = out_dir / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()[:16]}.jpg"
    if (
        cached.exists()
        and cached.stat().st_mtime >= st.st_mtime
        and 0 < cached.stat().st_size <= target_bytes
    ):
        return cached

    with Image.open(path) as raw:
        im = _to_rgb_oriented(raw)
    if max(im.size) > target_side:
        im.thumbnail((target_side, target_side), Image.Resampling.LANCZOS)
    _save_jpeg_under_limit(im, cached, target_bytes=target_bytes)
    return cached


def save_uploaded_photos(
    sync_dir: Path,
    folder_name: str | None,
    files: list[tuple[str, bytes]],
) -> tuple[str, list[Path]]:
    """Save uploaded images into SYNC_DIR/<folder>/, converting HEIC/oversized files and fixing EXIF orientation."""
    if not files:
        raise ValueError("Nessuna foto caricata.")

    sync_dir.mkdir(parents=True, exist_ok=True)
    safe = suggest_folder_slug(folder_name or "")
    if not safe:
        safe = f"capo-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    target_dir = sync_dir / safe
    # If creating a brand new auto-named folder that already exists, append suffix
    if not folder_name and target_dir.exists():
        n = 2
        while (sync_dir / f"{safe}-{n}").exists():
            n += 1
        safe = f"{safe}-{n}"
        target_dir = sync_dir / safe

    target_dir.mkdir(parents=True, exist_ok=True)
    if folder_name:
        raw_clean = folder_name.strip()
        if "://" in raw_clean or any(ch in raw_clean for ch in "/?=&:|{}"):
            try:
                (target_dir / "qr.txt").write_text(raw_clean + "\n", encoding="utf-8")
            except OSError:
                pass
    saved: list[Path] = []

    for idx, (orig_name, raw_bytes) in enumerate(files, 1):
        if not raw_bytes:
            continue
        orig_path = Path(orig_name or f"foto-{idx}.jpg")
        ext = orig_path.suffix.lower()
        if ext not in IMAGE_EXTS:
            # Try opening with Pillow to verify it's an image
            ext = ".jpg"
        stem = sanitize_folder_name(orig_path.stem) or f"foto-{idx:02d}"

        if ext in CONVERT_TO_JPEG_EXTS or ext in {".jpg", ".jpeg", ".png", ".webp"}:
            try:
                with Image.open(io.BytesIO(raw_bytes)) as img:
                    needs_opt = (
                        ext in CONVERT_TO_JPEG_EXTS
                        or len(raw_bytes) > VINTED_TRIGGER_BYTES
                        or max(img.size) > VINTED_TRIGGER_SIDE
                    )
                    if needs_opt:
                        im = _to_rgb_oriented(img)
                        if max(im.size) > VINTED_TARGET_SIDE:
                            im.thumbnail((VINTED_TARGET_SIDE, VINTED_TARGET_SIDE), Image.Resampling.LANCZOS)
                        out_path = _unique_path(target_dir, stem, ".jpg")
                        _save_jpeg_under_limit(im, out_path, target_bytes=VINTED_TARGET_BYTES)
                        saved.append(out_path)
                        continue

                    img = ImageOps.exif_transpose(img)
                    if ext in {".jpg", ".jpeg"}:
                        out_ext = ".jpg"
                        out_fmt = "JPEG"
                        img = _to_rgb_oriented(img)
                    elif ext == ".png":
                        out_ext = ".png"
                        out_fmt = "PNG"
                    else:
                        out_ext = ".webp"
                        out_fmt = "WEBP"

                    out_path = _unique_path(target_dir, stem, out_ext)
                    save_kwargs = {"quality": 92, "optimize": True} if out_fmt in {"JPEG", "WEBP"} else {}
                    img.save(out_path, format=out_fmt, **save_kwargs)
                    if out_path.stat().st_size > VINTED_TRIGGER_BYTES:
                        im = _to_rgb_oriented(img)
                        if max(im.size) > VINTED_TARGET_SIDE:
                            im.thumbnail((VINTED_TARGET_SIDE, VINTED_TARGET_SIDE), Image.Resampling.LANCZOS)
                        jpg_path = _unique_path(target_dir, stem, ".jpg") if out_ext != ".jpg" else out_path
                        _save_jpeg_under_limit(im, jpg_path, target_bytes=VINTED_TARGET_BYTES)
                        if jpg_path != out_path:
                            out_path.unlink(missing_ok=True)
                            out_path = jpg_path
                    saved.append(out_path)
                    continue
            except Exception as e:
                if ext in CONVERT_TO_JPEG_EXTS:
                    raise ValueError(f"Impossibile convertire {orig_name} (HEIC): {e}") from e
                raise ValueError(f"File immagine non valido ({orig_name}): {e}") from e

    if not saved:
        raise ValueError("Nessuna immagine valida trovata nei file caricati.")

    return safe, saved


def optimize_sync_dir_photos(
    sync_dir: Path,
    *,
    dry_run: bool = False,
    trigger_bytes: int = VINTED_TRIGGER_BYTES,
    target_bytes: int = VINTED_TARGET_BYTES,
    trigger_side: int = VINTED_TRIGGER_SIDE,
    target_side: int = VINTED_TARGET_SIDE,
) -> dict[str, Any]:
    """Optimize oversized/HEIC photos inside SYNC_DIR in place (skipping hidden/.trash dirs)."""
    if not sync_dir.exists() or not sync_dir.is_dir():
        return {
            "checked": 0,
            "oversized": 0,
            "optimized": 0,
            "saved_bytes": 0,
            "dry_run": dry_run,
            "items": [],
            "errors": [],
        }

    checked = 0
    oversized = 0
    optimized = 0
    saved_bytes = 0
    items: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for p in sorted(sync_dir.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
            continue
        rel_path = p.relative_to(sync_dir)
        if any(part.startswith(".") for part in rel_path.parts):
            continue
        rel = str(rel_path)
        checked += 1
        try:
            size = p.stat().st_size
            with Image.open(p) as raw:
                w, h = raw.size
        except Exception as e:
            errors.append({"path": rel, "error": str(e)})
            continue

        is_heif = p.suffix.lower() in CONVERT_TO_JPEG_EXTS
        if size <= trigger_bytes and max(w, h) <= trigger_side and not is_heif:
            continue

        oversized += 1
        if dry_run:
            items.append(
                {
                    "path": rel,
                    "before_bytes": size,
                    "after_bytes": size,
                    "width": w,
                    "height": h,
                    "converted_to": None,
                }
            )
            continue

        try:
            with Image.open(p) as raw:
                im = _to_rgb_oriented(raw)
            if max(im.size) > target_side:
                im.thumbnail((target_side, target_side), Image.Resampling.LANCZOS)

            if p.suffix.lower() in {".jpg", ".jpeg"}:
                out = p
            else:
                out = p.with_suffix(".jpg")
                if out != p and out.exists():
                    out = p.with_name(f"{p.stem}_resized.jpg")
                    n = 2
                    while out.exists():
                        out = p.with_name(f"{p.stem}_resized-{n}.jpg")
                        n += 1

            _save_jpeg_under_limit(im, out, target_bytes=target_bytes)
            if out != p:
                p.unlink(missing_ok=True)
            after_size = out.stat().st_size
            with Image.open(out) as final_im:
                final_w, final_h = final_im.size
            optimized += 1
            saved_bytes += max(0, size - after_size)
            items.append(
                {
                    "path": rel,
                    "before_bytes": size,
                    "after_bytes": after_size,
                    "width": final_w,
                    "height": final_h,
                    "converted_to": str(out.relative_to(sync_dir)) if out != p else None,
                }
            )
        except Exception as e:
            errors.append({"path": rel, "error": str(e)})

    return {
        "checked": checked,
        "oversized": oversized,
        "optimized": optimized,
        "saved_bytes": saved_bytes,
        "dry_run": dry_run,
        "items": items,
        "errors": errors,
    }


def _unique_path(directory: Path, stem: str, ext: str) -> Path:
    candidate = directory / f"{stem}{ext}"
    n = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{n}{ext}"
        n += 1
    return candidate


def ensure_thumbnail(src: Path, folder: str, max_size: int = 640) -> Path:
    """Create or return a cached JPEG thumbnail for fast mobile browsing."""
    folder = validate_segment(folder)
    thumb_folder = THUMBS_DIR / folder
    thumb_folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(src.name.encode("utf-8")).hexdigest()[:12]
    thumb_path = thumb_folder / f"{digest}_{max_size}.jpg"

    if thumb_path.exists() and thumb_path.stat().st_mtime >= src.stat().st_mtime:
        return thumb_path

    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        elif img.mode == "L":
            img = img.convert("RGB")
        img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
        img.save(thumb_path, format="JPEG", quality=82, optimize=True)
    return thumb_path


def draft_screenshot_path(folder: str) -> Path:
    """Return per-item draft screenshot path under ~/.vinted-publisher/draft-screenshots/."""
    safe = validate_segment(folder)
    DRAFT_SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    return DRAFT_SCREENSHOTS_DIR / f"{safe}.png"


def sign_media_token(secret: str, resource: str, ttl_seconds: int = 3600) -> str:
    """Generate a short-lived HMAC token so <img> elements can load protected media cross-origin."""
    exp = int(time.time()) + ttl_seconds
    msg = f"{resource}:{exp}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_media_token(secret: str, resource: str, token: str | None) -> bool:
    """Verify a short-lived HMAC media token."""
    if not token or "." not in token:
        return False
    exp_s, sig = token.split(".", 1)
    if not exp_s.isdigit():
        return False
    if int(exp_s) < int(time.time()):
        return False
    msg = f"{resource}:{exp_s}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)
