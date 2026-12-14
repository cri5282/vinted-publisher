"""Flat-folder photo inbox auto-grouping using 0-token local barcode/QR and covered-lens detection.

Workflow:
- The user drops all photos directly into `SYNC_DIR` root (no subfolders needed).
- Photos are sorted chronologically (EXIF DateTimeOriginal -> filename timestamp -> mtime -> name).
- Delimiter 1 (Product WITH label): the last photo of an item contains a barcode (EAN/ISBN/UPC/GS1)
  or QR code, decoded locally on CPU with `zxing-cpp` (0 Gemini tokens). All preceding loose photos
  plus the barcode photo are grouped into a product folder.
- Delimiter 2 (Product WITHOUT label): the last photo is a dark / covered-lens shot ("dito
  sull'obiettivo"). Detected locally via luminance + edge statistics (0 Gemini tokens); all
  preceding loose photos are grouped into a `senza-etichetta-<ts>` folder and the dark separator
  shot is automatically deleted so it never appears on Vinted.
- Any trailing loose photos without a delimiter stay untouched in `SYNC_DIR` root waiting for the
  final delimiter (or manual flush from the PWA).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import shutil
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageStat

from .barcode import BARCODE_KINDS, classify_lookup_query
from .media import IMAGE_EXTS, suggest_folder_slug, validate_segment

try:
    import zxingcpp  # type: ignore

    ZXING_AVAILABLE = True
except Exception:  # pragma: no cover - optional runtime fallback
    zxingcpp = None
    ZXING_AVAILABLE = False

_FILENAME_TS_RE = re.compile(
    r"(?:^|[^0-9])(20\d{2})[-_]?([01]\d)[-_]?([0-3]\d)[-_T ]?([0-2]\d)[-_]?([0-5]\d)[-_]?([0-5]\d)(?:$|[^0-9])"
)
_EXIF_DATE_TAGS = (36867, 36868, 306)  # DateTimeOriginal, DateTimeDigitized, DateTime


def has_root_syncthing_temp(sync_dir: Path) -> bool:
    """Return True if Syncthing is currently transferring any file in SYNC_DIR root."""
    if not sync_dir.exists() or not sync_dir.is_dir():
        return False
    try:
        for p in sync_dir.iterdir():
            if not p.is_file():
                continue
            name = p.name.lower()
            if name.startswith(".syncthing.") or name.endswith(".tmp"):
                return True
    except OSError:
        return True
    return False


def _extract_exif_timestamp(path: Path) -> float | None:
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if not exif:
                return None
            # Check top-level and ExifIFD (0x8769)
            candidates: list[str] = []
            for tag in _EXIF_DATE_TAGS:
                val = exif.get(tag)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())
            try:
                sub = exif.get_ifd(0x8769)
                for tag in _EXIF_DATE_TAGS:
                    val = sub.get(tag)
                    if isinstance(val, str) and val.strip():
                        candidates.append(val.strip())
            except Exception:
                pass
            for raw in candidates:
                # Standard EXIF format: "YYYY:MM:DD HH:MM:SS"
                try:
                    dt = datetime.strptime(raw[:19], "%Y:%m:%d %H:%M:%S")
                    return dt.timestamp()
                except ValueError:
                    continue
    except Exception:
        return None
    return None


def _extract_filename_timestamp(name: str) -> float | None:
    m = _FILENAME_TS_RE.search(name)
    if not m:
        return None
    try:
        dt = datetime(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            int(m.group(6)),
        )
        return dt.timestamp()
    except ValueError:
        return None


def photo_sort_key(path: Path) -> tuple[float, str]:
    """Chronological sort key immune to Syncthing transfer order."""
    ts = _extract_exif_timestamp(path)
    if ts is None:
        ts = _extract_filename_timestamp(path.name)
    if ts is None:
        try:
            ts = round(path.stat().st_mtime, 2)
        except OSError:
            ts = 0.0
    return (ts, path.name.lower())


def list_inbox_photos(sync_dir: Path) -> list[Path]:
    """Return loose image files in SYNC_DIR root sorted chronologically."""
    if not sync_dir.exists() or not sync_dir.is_dir():
        return []
    loose: list[Path] = []
    try:
        for p in sync_dir.iterdir():
            if not p.is_file():
                continue
            if p.name.startswith(".") or p.name.startswith("~"):
                continue
            if p.suffix.lower() in IMAGE_EXTS:
                loose.append(p)
    except OSError:
        return []
    loose.sort(key=photo_sort_key)
    return loose


def root_inbox_signature(sync_dir: Path) -> tuple[int, float, int]:
    """Return (file_count, newest_mtime, total_bytes) of loose root images for settle detection."""
    photos = list_inbox_photos(sync_dir)
    if not photos:
        return (0, 0.0, 0)
    newest = 0.0
    total_size = 0
    for p in photos:
        try:
            st = p.stat()
            newest = max(newest, st.st_mtime)
            total_size += st.st_size
        except OSError:
            continue
    return (len(photos), newest, total_size)


_LINEAR_FORMAT_TOKENS = (
    "ean",
    "upc",
    "isbn",
    "code128",
    "code 128",
    "code39",
    "code 39",
    "code93",
    "code 93",
    "itf",
    "codabar",
    "databar",
)
_RETAIL_LINEAR_TOKENS = ("ean", "upc", "isbn")


def _is_linear_format(fmt: str) -> bool:
    low = (fmt or "").lower()
    return any(tok in low for tok in _LINEAR_FORMAT_TOKENS)


def _code_priority(kind: str, query: str, *, is_linear: bool = False, fmt: str = "") -> int:
    """Lower number = higher priority. Real 1D barcodes ALWAYS beat any 2D QR code."""
    low_fmt = (fmt or "").lower()
    if is_linear:
        if kind in BARCODE_KINDS or any(tok in low_fmt for tok in _RETAIL_LINEAR_TOKENS):
            return 0  # Highest: real 1D retail barcode (EAN-13 / ISBN / UPC / EAN-8)
        return 1  # Other 1D linear barcode (Code128 / Code39 / ITF)

    # 2D QR / DataMatrix codes always rank strictly below any 1D barcode
    if kind in BARCODE_KINDS:
        return 2  # QR/GS1 carrying a verified GTIN/EAN/ISBN
    if kind == "QR_URL":
        parsed = urlparse(query)
        path = (parsed.path or "").strip("/")
        if path or parsed.query:
            return 3  # Specific product QR URL
        return 4  # Generic brand homepage QR URL
    if kind == "QR_CODE":
        if re.fullmatch(r"(?:www\.)?[a-z0-9\-]+\.[a-z]{2,6}", query.strip(), re.IGNORECASE):
            return 4
        return 3
    return 5


def _collect_zxing_results(raw_results: list[Any], seen: set[str], decoded: list[dict[str, Any]]) -> bool:
    """Append classified zxing results into `decoded`. Returns True if any 1D linear barcode was found."""
    found_linear = False
    for r in raw_results:
        if not getattr(r, "valid", True):
            continue
        text = (getattr(r, "text", "") or "").strip()
        if not text:
            continue
        fmt = str(getattr(r, "format", ""))
        is_linear = _is_linear_format(fmt)

        if is_linear:
            classified = classify_lookup_query(text, allow_generic=False)
            if not classified:
                # Preserve valid 1D linear barcode even if unusual length
                classified = (text, "BARCODE")
        else:
            # For 2D QR / DataMatrix: keep as QR_URL / QR_CODE unless it's a pure barcode/GS1 payload
            classified = classify_lookup_query(text, allow_generic=False)
            if not classified:
                continue

        norm_query, kind = classified
        # Never let a 2D QR code impersonate a 1D retail barcode if it was just a lot/batch string
        if not is_linear and kind in BARCODE_KINDS and not re.fullmatch(r"[\d\s\-_()]+", text):
            norm_query, kind = text, "QR_CODE"

        if is_linear:
            found_linear = True

        key = f"{'1d' if is_linear else '2d'}:{kind}:{norm_query}"
        if key in seen:
            continue
        seen.add(key)
        decoded.append(
            {
                "raw": text,
                "query": norm_query,
                "kind": kind,
                "format": fmt,
                "is_linear": is_linear,
                "priority": _code_priority(kind, norm_query, is_linear=is_linear, fmt=fmt),
            }
        )
    return found_linear


def detect_codes_in_image(path: Path) -> list[dict[str, Any]]:
    """Decode 1D barcodes and 2D QR codes locally (0 tokens), strictly prioritizing 1D barcodes over QR codes."""
    if not ZXING_AVAILABLE or zxingcpp is None:
        return []

    try:
        with Image.open(path) as raw_img:
            orig = ImageOps.exif_transpose(raw_img).convert("RGB")
    except Exception:
        return []

    seen: set[str] = set()
    decoded: list[dict[str, Any]] = []

    # Pass 1: fast high-res scan (up to 2400px) for both 1D barcodes & 2D QR codes
    pass1_img = orig
    if max(orig.size) > 2400:
        pass1_img = orig.copy()
        pass1_img.thumbnail((2400, 2400), Image.Resampling.LANCZOS)

    found_linear = False
    try:
        r1 = zxingcpp.read_barcodes(
            pass1_img,
            try_rotate=True,
            try_downscale=True,
            try_invert=True,
        )
        found_linear = _collect_zxing_results(r1, seen, decoded)
    except Exception:
        pass

    # Pass 2: if NO 1D linear barcode was found yet (even if QR codes were found!),
    # run a dedicated sharpened grayscale 1D-only scan at up to 3200px so a real barcode always beats a QR code.
    if not found_linear:
        try:
            lin_img = orig
            if max(orig.size) > 3200:
                lin_img = orig.copy()
                lin_img.thumbnail((3200, 3200), Image.Resampling.LANCZOS)
            gray_sharp = ImageEnhance.Sharpness(ImageOps.autocontrast(lin_img.convert("L"))).enhance(1.8)
            linear_fmt = getattr(zxingcpp.BarcodeFormat, "AllLinear", zxingcpp.BarcodeFormat.All)
            r2 = zxingcpp.read_barcodes(
                gray_sharp,
                formats=linear_fmt,
                try_rotate=True,
                try_downscale=True,
                try_invert=True,
            )
            found_linear = _collect_zxing_results(r2, seen, decoded)
            # Pass 3: if nothing at all found yet (neither 1D nor 2D), try sharpened grayscale for QR too
            if not decoded and linear_fmt != zxingcpp.BarcodeFormat.All:
                r3 = zxingcpp.read_barcodes(
                    gray_sharp,
                    try_rotate=True,
                    try_downscale=True,
                    try_invert=True,
                )
                _collect_zxing_results(r3, seen, decoded)
        except Exception:
            pass

    decoded.sort(key=lambda item: (item["priority"], not item.get("is_linear", False), item["query"]))
    return decoded


def detect_best_code_in_photos(photos: list[Path]) -> dict[str, Any] | None:
    """Scan a product's photos (last photo first) and return the highest-priority code (1D barcode > QR)."""
    best: dict[str, Any] | None = None
    for p in reversed(photos):
        codes = detect_codes_in_image(p)
        if not codes:
            continue
        top = {**codes[0], "filename": p.name}
        if best is None or top["priority"] < best["priority"]:
            best = top
        if best["priority"] == 0:
            # Found a real 1D retail barcode (EAN/UPC/ISBN): no need to scan further
            break
    return best


def is_covered_lens_separator(path: Path) -> bool:
    """Detect a dark / covered-lens ('dito sull'obiettivo') separator shot locally (0 tokens)."""
    try:
        with Image.open(path) as raw_img:
            small = raw_img.convert("RGB").resize((160, 160), Image.Resampling.BILINEAR)
            gray = small.convert("L")
            st_g = ImageStat.Stat(gray)
            st_rgb = ImageStat.Stat(small)
            mean_l = float(st_g.mean[0])
            std_l = float(st_g.stddev[0])
            edges = gray.filter(ImageFilter.FIND_EDGES).crop((6, 6, 154, 154))
            edge_mean = float(ImageStat.Stat(edges).mean[0])
            r_mean, g_mean, b_mean = (float(x) for x in st_rgb.mean[:3])
    except Exception:
        return False

    # Case 1: Pitch-dark / phone face-down / finger in normal light
    if mean_l < 28.0 and std_l < 20.0 and edge_mean < 12.0:
        return True

    # Case 2: Backlit finger over lens under bright room light (uniform dark-red/orange blur)
    if (
        mean_l < 95.0
        and std_l < 22.0
        and edge_mean < 8.5
        and r_mean > g_mean * 1.45
        and r_mean > b_mean * 1.45
    ):
        return True

    # Case 3: Completely featureless dark-grey/covered frame (palm/fabric directly on lens)
    if mean_l < 65.0 and std_l < 11.0 and edge_mean < 6.0:
        return True

    return False


def _unique_folder_name(sync_dir: Path, base: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9._\-]+", "-", (base or "").strip()).strip("-._")
    if not clean:
        clean = f"senza-etichetta-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    clean = clean[:72]
    candidate = clean
    idx = 2
    while (sync_dir / candidate).exists():
        candidate = f"{clean[:64]}-{idx}"
        idx += 1
    return candidate


def _inspect_photo_cached(path: Path, cache: dict[str, tuple[tuple[int, int], dict[str, Any]]] | None) -> dict[str, Any]:
    try:
        st = path.stat()
        sig = (st.st_size, st.st_mtime_ns)
    except OSError:
        sig = (0, 0)

    key = str(path)
    if cache is not None:
        cached = cache.get(key)
        if cached and cached[0] == sig:
            return cached[1]

    codes = detect_codes_in_image(path)
    is_dark = False if codes else is_covered_lens_separator(path)
    result = {"codes": codes, "is_dark": is_dark}
    if cache is not None:
        cache[key] = (sig, result)
    return result


def _move_group_to_folder(sync_dir: Path, photos: list[Path], folder_name: str, *, qr_hint: str | None = None) -> str:
    target_folder = _unique_folder_name(sync_dir, folder_name)
    target_dir = sync_dir / target_folder
    target_dir.mkdir(parents=True, exist_ok=True)
    for idx, src in enumerate(photos, 1):
        if not src.exists():
            continue
        dest = target_dir / src.name
        if dest.exists():
            dest = target_dir / f"{idx:02d}_{src.name}"
        shutil.move(str(src), str(dest))
    if qr_hint:
        (target_dir / "qr.txt").write_text(qr_hint.strip() + "\n", encoding="utf-8")
    return target_folder


def process_inbox(
    sync_dir: Path,
    *,
    cache: dict[str, tuple[tuple[int, int], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Scan loose root photos in SYNC_DIR and group completed items delimited by barcode/QR or dark shot."""
    if not sync_dir.exists() or not sync_dir.is_dir():
        return {"created": [], "waiting": [], "deleted_separators": [], "syncing": False}

    if has_root_syncthing_temp(sync_dir):
        return {
            "created": [],
            "waiting": [p.name for p in list_inbox_photos(sync_dir)],
            "deleted_separators": [],
            "syncing": True,
        }

    loose = list_inbox_photos(sync_dir)
    if not loose:
        return {"created": [], "waiting": [], "deleted_separators": [], "syncing": False}

    completed: list[dict[str, Any]] = []
    current_photos: list[Path] = []
    stray_separators: list[Path] = []

    for p in loose:
        info = _inspect_photo_cached(p, cache)
        codes: list[dict[str, Any]] = info["codes"]
        is_dark: bool = info["is_dark"]

        if is_dark:
            if current_photos:
                completed.append(
                    {
                        "photos": list(current_photos),
                        "separators": [p],
                        "has_label": False,
                        "code": None,
                        "kind": "NO_LABEL",
                        "priority": 99,
                        "all_codes": set(),
                    }
                )
                current_photos = []
            else:
                # Accidental double dark shot or leading dark shot: discard cleanly
                stray_separators.append(p)
            continue

        if codes:
            best = codes[0]
            code_set = {c["query"] for c in codes}
            # Merge consecutive photos sharing a code (e.g. back-of-box + close-up of same barcode)
            if (
                not current_photos
                and completed
                and completed[-1]["has_label"]
                and (code_set & completed[-1]["all_codes"])
            ):
                prev_grp = completed[-1]
                prev_grp["photos"].append(p)
                prev_grp["all_codes"] |= code_set
                if best["priority"] < prev_grp["priority"]:
                    prev_grp["code"] = best["query"]
                    prev_grp["kind"] = best["kind"]
                    prev_grp["priority"] = best["priority"]
                continue

            current_photos.append(p)
            completed.append(
                {
                    "photos": list(current_photos),
                    "separators": [],
                    "has_label": True,
                    "code": best["query"],
                    "kind": best["kind"],
                    "priority": best["priority"],
                    "all_codes": code_set,
                }
            )
            current_photos = []
            continue

        current_photos.append(p)

    created: list[dict[str, Any]] = []
    deleted_separators: list[str] = []

    for grp in completed:
        if grp["has_label"] and grp["code"]:
            code = str(grp["code"])
            kind = str(grp["kind"])
            if kind in BARCODE_KINDS:
                folder_name = _move_group_to_folder(sync_dir, grp["photos"], code)
            else:
                slug = suggest_folder_slug(code)
                folder_name = _move_group_to_folder(sync_dir, grp["photos"], slug, qr_hint=code)
            created.append(
                {
                    "folder": folder_name,
                    "photo_count": len(grp["photos"]),
                    "has_label": True,
                    "code": code,
                    "kind": kind,
                }
            )
        else:
            ts_slug = f"senza-etichetta-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            folder_name = _move_group_to_folder(sync_dir, grp["photos"], ts_slug)
            for sep in grp["separators"]:
                sep.unlink(missing_ok=True)
                deleted_separators.append(sep.name)
            created.append(
                {
                    "folder": folder_name,
                    "photo_count": len(grp["photos"]),
                    "has_label": False,
                    "code": None,
                    "kind": "NO_LABEL",
                }
            )

    for sep in stray_separators:
        sep.unlink(missing_ok=True)
        deleted_separators.append(sep.name)

    # Prune moved/deleted keys from cache
    if cache is not None:
        alive_keys = {str(p) for p in current_photos}
        for k in list(cache.keys()):
            if k not in alive_keys:
                cache.pop(k, None)

    return {
        "created": created,
        "waiting": [p.name for p in current_photos],
        "deleted_separators": deleted_separators,
        "syncing": False,
    }


def flush_waiting_inbox(
    sync_dir: Path,
    *,
    name: str | None = None,
    filenames: list[str] | None = None,
) -> dict[str, Any]:
    """Group waiting loose root photos (all or selected `filenames`) into a single product folder.

    If `name` is omitted, scans all selected photos locally with `zxing-cpp` (0 tokens) so
    barcodes/QRs in ANY position (first, middle, or last) are detected automatically.
    """
    if has_root_syncthing_temp(sync_dir):
        raise ValueError("Syncthing sta ancora sincronizzando foto nella cartella principale. Riprova tra qualche secondo.")

    loose = list_inbox_photos(sync_dir)
    if not loose:
        raise ValueError("Nessuna foto sciolta in attesa nella cartella principale.")

    if filenames:
        wanted: set[str] = set()
        for fn in filenames:
            wanted.add(validate_segment(fn))
        selected = [p for p in loose if p.name in wanted]
        if not selected:
            raise ValueError("Nessuna delle foto selezionate è presente nella coda.")
    else:
        selected = loose

    raw_name = (name or "").strip()
    qr_hint: str | None = None
    has_label = False
    detected_code: str | None = None
    detected_kind = "NO_LABEL"

    if raw_name:
        classified = classify_lookup_query(raw_name, allow_generic=True)
        if classified:
            detected_code, detected_kind = classified
            has_label = detected_kind in BARCODE_KINDS or detected_kind in ("QR_URL", "QR_CODE")
            if detected_kind in BARCODE_KINDS:
                base_folder = detected_code
            elif detected_kind in ("QR_URL", "QR_CODE"):
                base_folder = suggest_folder_slug(raw_name)
                qr_hint = raw_name
            else:
                base_folder = suggest_folder_slug(raw_name)
        else:
            base_folder = suggest_folder_slug(raw_name)
    else:
        # 0-token local scan across ALL selected photos (strictly prioritizing 1D barcode over QR in any position)
        best = detect_best_code_in_photos(selected)
        if best:
            detected_code = str(best["query"])
            detected_kind = str(best["kind"])
            has_label = True
            if detected_kind in BARCODE_KINDS:
                base_folder = detected_code
            else:
                base_folder = suggest_folder_slug(detected_code)
                qr_hint = detected_code
        else:
            base_folder = f"senza-etichetta-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    folder = _move_group_to_folder(sync_dir, selected, base_folder, qr_hint=qr_hint)
    return {
        "folder": folder,
        "photo_count": len(selected),
        "has_label": has_label,
        "code": detected_code,
        "kind": detected_kind,
    }


def resolve_inbox_photo(sync_dir: Path, filename: str) -> Path | None:
    """Safely resolve a loose image file in SYNC_DIR root."""
    filename = validate_segment(filename)
    candidate = sync_dir / filename
    if candidate.is_file() and candidate.suffix.lower() in IMAGE_EXTS:
        return candidate
    return None
