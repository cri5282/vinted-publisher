"""Tests for automatic Vinted photo optimization (prepare_vinted_photo, uploads, SYNC_DIR batch, API)."""
from __future__ import annotations

import io
import os
import time
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from vinted_publisher.media import (
    VINTED_TARGET_SIDE,
    optimize_sync_dir_photos,
    prepare_vinted_photo,
    save_uploaded_photos,
)
from vinted_publisher.web import create_app


def _make_compressible_rgb(size: tuple[int, int]) -> Image.Image:
    """Create a striped image that exceeds trigger_bytes at high JPEG quality and shrinks <= 15 KB."""
    w, h = size
    img = Image.new("RGB", (w, h), (245, 245, 245))
    draw = ImageDraw.Draw(img)
    for y in range(0, h, 48):
        draw.line([(0, y), (w, y)], fill=((y * 3) % 255, (y * 5) % 255, (y * 7) % 255), width=2)
    return img


def _image_bytes(img: Image.Image, fmt: str = "JPEG", **kwargs) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def test_prepare_vinted_photo_returns_original_when_within_limits(tmp_path: Path):
    src = tmp_path / "small.jpg"
    Image.new("RGB", (1200, 900), (80, 120, 160)).save(src, format="JPEG", quality=85)
    cache_dir = tmp_path / "cache"

    res = prepare_vinted_photo(src, cache_dir=cache_dir)

    assert res == src
    assert not cache_dir.exists()


def test_prepare_vinted_photo_downscales_and_caches_without_mutating_original(tmp_path: Path):
    src = tmp_path / "oversized.jpg"
    Image.new("RGB", (4500, 3000), (100, 140, 180)).save(src, format="JPEG", quality=90)
    past = time.time() - 30
    os.utime(src, (past, past))
    orig_bytes = src.read_bytes()
    cache_dir = tmp_path / "cache"

    first = prepare_vinted_photo(src, cache_dir=cache_dir)

    assert first != src
    assert first.parent == cache_dir
    assert first.suffix == ".jpg"
    assert src.read_bytes() == orig_bytes  # Original left untouched

    with Image.open(first) as out_im:
        assert max(out_im.size) <= VINTED_TARGET_SIDE
        assert out_im.size == (2560, 1707)

    # Repeated call hits cache
    cached_stat = first.stat()
    second = prepare_vinted_photo(src, cache_dir=cache_dir)
    assert second == first
    assert second.stat().st_ino == cached_stat.st_ino
    assert second.stat().st_mtime == cached_stat.st_mtime

    # Source edited more recently than cached artifact forces regeneration
    os.utime(first, (past + 10, past + 10))
    os.utime(src, (past + 20, past + 20))
    third = prepare_vinted_photo(src, cache_dir=cache_dir)
    assert third == first
    assert third.stat().st_ino != cached_stat.st_ino
    assert third.stat().st_mtime > past + 20


def test_prepare_vinted_photo_compresses_under_target_bytes(tmp_path: Path):
    src = tmp_path / "heavy.jpg"
    textured = _make_compressible_rgb((900, 700))
    textured.save(src, format="JPEG", quality=95)
    assert src.stat().st_size > 25_000
    cache_dir = tmp_path / "cache"

    out = prepare_vinted_photo(
        src,
        cache_dir=cache_dir,
        trigger_bytes=25_000,
        target_bytes=15_000,
    )

    assert out != src
    assert out.exists()
    assert out.stat().st_size <= 15_000


def test_prepare_vinted_photo_applies_exif_orientation(tmp_path: Path):
    src = tmp_path / "rotated.jpg"
    img = Image.new("RGB", (4500, 3000), (90, 130, 170))
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotate 90 CW for upright display -> portrait (3000x4500)
    img.save(src, format="JPEG", quality=85, exif=exif)
    cache_dir = tmp_path / "cache"

    out = prepare_vinted_photo(src, cache_dir=cache_dir)

    with Image.open(out) as out_im:
        w, h = out_im.size
        assert h > w
        assert max(w, h) <= VINTED_TARGET_SIDE
        assert (w, h) == (1707, 2560)


def test_prepare_vinted_photo_composites_transparent_rgba_onto_white(tmp_path: Path):
    src = tmp_path / "transparent.png"
    img = Image.new("RGBA", (4500, 3000), (0, 0, 0, 0))
    # Paint opaque dark square in the center, transparent corners
    for x in range(1800, 2700):
        for y in range(1200, 1800):
            img.putpixel((x, y), (30, 40, 50, 255))
    img.save(src, format="PNG")
    cache_dir = tmp_path / "cache"

    out = prepare_vinted_photo(src, cache_dir=cache_dir)

    with Image.open(out) as out_im:
        assert out_im.mode == "RGB"
        corner = out_im.getpixel((5, 5))
        assert all(c >= 245 for c in corner), f"Expected white background, got {corner}"


def test_save_uploaded_photos_optimizes_oversized_png_and_preserves_small_png(tmp_path: Path):
    sync_dir = tmp_path / "sync"
    large_png = _image_bytes(Image.new("RGBA", (4500, 3000), (200, 50, 60, 255)), fmt="PNG")
    small_png = _image_bytes(Image.new("RGB", (240, 320), (50, 100, 200)), fmt="PNG")

    folder, saved = save_uploaded_photos(
        sync_dir,
        "Giacca Test",
        [
            ("big-shot.png", large_png),
            ("small-tag.png", small_png),
        ],
    )

    assert folder == "giacca-test"
    assert len(saved) == 2
    assert saved[0].suffix == ".jpg"
    assert saved[1].suffix == ".png"

    with Image.open(saved[0]) as out_big:
        assert max(out_big.size) <= VINTED_TARGET_SIDE
        assert out_big.mode == "RGB"
    with Image.open(saved[1]) as out_small:
        assert out_small.size == (240, 320)


def test_optimize_sync_dir_photos_dry_run_trash_skip_and_no_clobber(tmp_path: Path):
    sync_dir = tmp_path / "sync"
    item_dir = sync_dir / "capo-1"
    trash_dir = sync_dir / ".trash"
    hidden_dir = sync_dir / ".stfolder"
    item_dir.mkdir(parents=True)
    trash_dir.mkdir(parents=True)
    hidden_dir.mkdir(parents=True)

    # Normal small JPEG (within limits)
    small_jpg = item_dir / "cover.jpg"
    Image.new("RGB", (800, 600), (70, 90, 110)).save(small_jpg, format="JPEG")

    # Oversized PNG sharing stem with existing cover.jpg (must not clobber cover.jpg)
    big_png = item_dir / "cover.png"
    Image.new("RGB", (4500, 3000), (140, 80, 60)).save(big_png, format="PNG")

    # Oversized JPEG inside .trash and .stfolder must be ignored
    trash_big = trash_dir / "trashed.jpg"
    Image.new("RGB", (4500, 3000), (20, 20, 20)).save(trash_big, format="JPEG")
    hidden_big = hidden_dir / "internal.jpg"
    Image.new("RGB", (4500, 3000), (30, 30, 30)).save(hidden_big, format="JPEG")

    # 1) Dry run reports oversized photo without modifying disk
    dry = optimize_sync_dir_photos(sync_dir, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["checked"] == 2
    assert dry["oversized"] == 1
    assert dry["optimized"] == 0
    assert len(dry["items"]) == 1
    assert dry["items"][0]["path"] == str(Path("capo-1") / "cover.png")
    assert big_png.exists()

    # 2) Real run converts cover.png without overwriting existing cover.jpg
    real = optimize_sync_dir_photos(sync_dir, dry_run=False)
    assert real["dry_run"] is False
    assert real["checked"] == 2
    assert real["oversized"] == 1
    assert real["optimized"] == 1
    assert real["errors"] == []
    assert not big_png.exists()
    assert small_jpg.exists()
    with Image.open(small_jpg) as orig_im:
        assert orig_im.size == (800, 600)

    converted = item_dir / "cover_resized.jpg"
    assert converted.exists()
    assert real["items"][0]["converted_to"] == str(Path("capo-1") / "cover_resized.jpg")
    with Image.open(converted) as conv_im:
        assert max(conv_im.size) <= VINTED_TARGET_SIDE

    # .trash and .stfolder untouched
    with Image.open(trash_big) as tr_im:
        assert tr_im.size == (4500, 3000)
    with Image.open(hidden_big) as hid_im:
        assert hid_im.size == (4500, 3000)


def test_api_media_optimize_endpoint(tmp_path: Path):
    sync_dir = tmp_path / "sync"
    item_dir = sync_dir / "maglione"
    item_dir.mkdir(parents=True)
    big_jpg = item_dir / "front.jpg"
    Image.new("RGB", (4500, 3000), (110, 120, 130)).save(big_jpg, format="JPEG", quality=92)

    app = create_app(sync_dir=sync_dir, state_path=tmp_path / "state.json", api_token="tok-opt")
    client = TestClient(app)
    hdr = {"Authorization": "Bearer tok-opt"}

    # Auth required
    assert client.post("/api/media/optimize").status_code == 401

    # Dry run via API
    r_dry = client.post("/api/media/optimize", headers=hdr, json={"dry_run": True})
    assert r_dry.status_code == 200
    d_body = r_dry.json()
    assert d_body["checked"] == 1
    assert d_body["oversized"] == 1
    assert d_body["optimized"] == 0
    with Image.open(big_jpg) as im:
        assert im.size == (4500, 3000)

    # Execute via API
    r_run = client.post("/api/media/optimize", headers=hdr, json={"dry_run": False})
    assert r_run.status_code == 200
    b_run = r_run.json()
    assert b_run["checked"] == 1
    assert b_run["oversized"] == 1
    assert b_run["optimized"] == 1
    assert b_run["errors"] == []
    with Image.open(big_jpg) as im:
        assert max(im.size) <= VINTED_TARGET_SIDE
