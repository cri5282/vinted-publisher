"""API & media tests for the FastAPI backend."""
from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from vinted_publisher.models import ListingData, StateStore, Status
from vinted_publisher.web import create_app


def _make_jpeg_bytes(color=(120, 140, 160), size=(240, 320)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def test_health_auth_cors_and_pna(tmp_path: Path):
    app = create_app(
        sync_dir=tmp_path / "sync",
        state_path=tmp_path / "state.json",
        api_token="super-secret-token",
        allowed_origins=["https://cri5282.github.io"],
    )
    client = TestClient(app)

    # Health is public
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["auth_required"] is True

    # Protected endpoint rejects missing/wrong token
    assert client.get("/api/items").status_code == 401
    assert client.get("/api/items", headers={"Authorization": "Bearer wrong"}).status_code == 401

    # Valid token works
    ok = client.get("/api/items", headers={"Authorization": "Bearer super-secret-token"})
    assert ok.status_code == 200
    assert ok.json()["items"] == []

    # CORS + Private Network Access preflight
    pre = client.options(
        "/api/items",
        headers={
            "Origin": "https://cri5282.github.io",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Authorization",
            "Access-Control-Request-Private-Network": "true",
        },
    )
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-origin") == "https://cri5282.github.io"
    assert pre.headers.get("access-control-allow-private-network") == "true"


def test_upload_edit_photo_order_and_signed_media(tmp_path: Path):
    sync = tmp_path / "sync"
    state_path = tmp_path / "state.json"
    app = create_app(sync_dir=sync, state_path=state_path, api_token="tok123")
    client = TestClient(app)
    hdr = {"Authorization": "Bearer tok123"}

    # Upload 2 photos into a new folder
    res = client.post(
        "/api/upload",
        headers=hdr,
        data={"folder": "Giacca Carhartt Vintage"},
        files=[
            ("files", ("front.jpg", _make_jpeg_bytes((40, 60, 80)), "image/jpeg")),
            ("files", ("tag.jpg", _make_jpeg_bytes((180, 120, 90)), "image/jpeg")),
        ],
    )
    assert res.status_code == 200
    body = res.json()
    folder = body["folder"]
    assert folder == "giacca-carhartt-vintage"
    assert body["uploaded"] == 2
    item = body["item"]
    assert item["status"] == "new"
    assert len(item["photos"]) == 2

    # Signed thumbnail URL works WITHOUT Authorization header
    thumb_url = item["photos"][0]["thumb_url"]
    img_resp = client.get(thumb_url)
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"] == "image/jpeg"

    # Unsigned media request is rejected
    bare_url = thumb_url.split("?")[0]
    assert client.get(bare_url).status_code == 401

    # Patch listing data & approve
    patch_res = client.patch(
        f"/api/items/{folder}",
        headers=hdr,
        json={
            "status": "approved",
            "listing_data": {
                "title": "Giacca Carhartt Detroit vintage",
                "description": "Tenuta benissimo, cotone pesante.",
                "category_path": ["Uomo", "Capispalla", "Giacche"],
                "brand": "Carhartt",
                "size": "L",
                "condition": "Ottime condizioni",
                "color": "Blu",
                "material": "Cotone",
                "gender": "Uomo",
                "price": 85.0,
                "photo_order": [1, 0],
            },
        },
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["status"] == "approved"
    assert patched["listing_data"]["price"] == 85.0
    assert patched["listing_data"]["photo_order"] == [1, 0]

    # Reset brings it back to 'new' while keeping files on disk
    reset_res = client.post(f"/api/items/{folder}/reset", headers=hdr)
    assert reset_res.status_code == 200
    assert reset_res.json()["reset"] is True
    assert reset_res.json()["item"]["status"] == "new"
    assert reset_res.json()["item"]["photo_count"] == 2


def test_overview_counts_and_style(tmp_path: Path):
    sync = tmp_path / "sync"
    state_path = tmp_path / "state.json"
    store = StateStore(state_path)
    store.mark("maglione-lana", Status.ANALYZED, ListingData(title="Maglione lana merino", price=28.0))
    store.mark("jeans-levis", Status.PUBLISHED, ListingData(title="Jeans Levi's 501", price=35.0), listing_id="https://www.vinted.it/items/12345")
    store.set_style_cache([{"title": "Camicia lino", "price": "18,00 €", "description": "Usata pochissimo"}])

    app = create_app(sync_dir=sync, state_path=state_path, api_token="")
    client = TestClient(app)

    ov = client.get("/api/overview")
    assert ov.status_code == 200
    data = ov.json()
    assert data["counts"]["analyzed"] == 1
    assert data["counts"]["published"] == 1
    assert data["style"]["count"] == 1
    assert "watcher" in data


def test_barcode_extraction_and_templates_api(tmp_path: Path):
    from vinted_publisher.barcode import extract_barcode
    from vinted_publisher.templates import build_template_prompt_block

    assert extract_barcode("8001234567890") == ("8001234567890", "EAN-13")
    assert extract_barcode("978-88-04-66823-7") == ("9788804668237", "ISBN-13")
    assert extract_barcode("012345678905") == ("012345678905", "UPC-A")
    assert extract_barcode("giacca-carhartt-nera") is None

    app = create_app(
        sync_dir=tmp_path / "sync",
        state_path=tmp_path / "state.json",
        api_token="",
        start_watcher=False,
    )
    client = TestClient(app)

    r = client.get("/api/templates")
    assert r.status_code == 200
    tpl = r.json()["templates"]
    assert tpl["tone"] == "diretto"
    assert len(tpl["product_types"]) >= 5

    tpl["tone"] = "dettagliato"
    tpl["footer"] = "Consegna veloce in 24h."
    put = client.put("/api/templates", json=tpl)
    assert put.status_code == 200
    assert put.json()["templates"]["tone"] == "dettagliato"
    assert "Consegna veloce in 24h." in build_template_prompt_block(put.json()["templates"], forced_product_type="libri")

    # Reset restores defaults
    rst = client.post("/api/templates/reset")
    assert rst.status_code == 200
    assert rst.json()["templates"]["tone"] == "diretto"


def test_sync_watcher_waits_for_syncthing_and_settle(tmp_path: Path):
    from vinted_publisher.watcher import SyncWatcher

    sync = tmp_path / "sync"
    folder = sync / "8001234567890"
    folder.mkdir(parents=True)
    (folder / "01.jpg").write_bytes(_make_jpeg_bytes())
    tmp_file = folder / ".syncthing.02.jpg.tmp"
    tmp_file.write_bytes(b"partial")

    triggered: list[list[str]] = []

    class DummyJobs:
        def is_running(self):
            return False

        def start_scan(self, folders, **_kw):
            triggered.append(folders)
            return {"id": 1}

    watcher = SyncWatcher(
        sync_dir_fn=lambda: sync,
        state_fn=lambda: StateStore(tmp_path / "state.json"),
        api_key_fn=lambda: "fake-key",
        jobs=DummyJobs(),  # type: ignore[arg-type]
        enabled=True,
        poll_interval=1.0,
        settle_seconds=0.0,
    )

    # While .syncthing.*.tmp exists, must NOT trigger
    assert watcher.scan_once() == []
    assert triggered == []

    # Once Syncthing finishes removing temp file, first scan records signature, second triggers
    tmp_file.unlink()
    assert watcher.scan_once() == []
    assert watcher.scan_once() == ["8001234567890"]
    assert triggered == [["8001234567890"]]

