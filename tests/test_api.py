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


def test_product_lookup_classification_gs1_ssrf_and_hints(tmp_path: Path):
    from vinted_publisher.barcode import (
        _is_safe_public_url,
        classify_lookup_query,
        extract_barcode,
    )
    from vinted_publisher.media import read_folder_hint

    # Existing formats + GS1 AI (01) 14-digit GTIN normalization
    assert extract_barcode("(01)08001234567890") == ("8001234567890", "EAN-13")
    assert extract_barcode("0118001234567897") == ("18001234567897", "GTIN-14")
    assert extract_barcode("8001234567890") == ("8001234567890", "EAN-13")
    assert extract_barcode("978-88-04-66823-7") == ("9788804668237", "ISBN-13")
    assert extract_barcode("012345678905") == ("012345678905", "UPC-A")
    assert extract_barcode("giacca-carhartt-nera") is None

    # Classification across barcode, QR URL, QR code/SKU, product name, and generic folders
    assert classify_lookup_query("8001234567890") == ("8001234567890", "EAN-13")
    assert classify_lookup_query("978-88-04-66823-7") == ("9788804668237", "ISBN-13")
    assert classify_lookup_query("https://www.sony.it/electronics/wh-1000xm5") == (
        "https://www.sony.it/electronics/wh-1000xm5",
        "QR_URL",
    )
    assert classify_lookup_query("SKU-AB1234") == ("AB1234", "QR_CODE")
    assert classify_lookup_query("WH-1000XM5") == ("WH-1000XM5", "QR_CODE")
    qr_val, qr_kind = classify_lookup_query("qr:ZX9900-IT") or ("", "")
    assert qr_kind == "QR_CODE"
    assert "ZX9900-IT" in qr_val
    sanitized_val, sanitized_kind = classify_lookup_query("www.example.com") or ("", "")
    assert sanitized_kind in ("QR_CODE", "QR_URL")
    assert "example.com" in sanitized_val

    assert classify_lookup_query("sony_wh-1000xm5_nero") == (
        "sony wh-1000xm5 nero",
        "PRODUCT_NAME",
    )
    assert classify_lookup_query("capo-20261211-103000") is None
    assert classify_lookup_query("nuova-cartella") is None
    assert classify_lookup_query("foto") is None

    # Offline SSRF guard checks
    assert _is_safe_public_url("http://127.0.0.1") is False
    assert _is_safe_public_url("http://169.254.169.254/latest/meta-data") is False
    assert _is_safe_public_url("http://localhost") is False
    assert _is_safe_public_url("ftp://example.com") is False

    # Folder hint reading (qr.txt and .url)
    sync = tmp_path / "sync"
    f1 = sync / "capo-qr"
    f1.mkdir(parents=True)
    (f1 / "qr.txt").write_text("  https://example.com/item/123  \n", encoding="utf-8")
    assert read_folder_hint(sync, "capo-qr") == "https://example.com/item/123"

    f2 = sync / "capo-url"
    f2.mkdir(parents=True)
    (f2 / "prodotto.url").write_text(
        "[InternetShortcut]\nURL=https://example.org/p/999\n",
        encoding="utf-8",
    )
    assert read_folder_hint(sync, "capo-url") == "https://example.org/p/999"


def test_upload_url_hint_and_barcode_endpoint(tmp_path: Path, monkeypatch):
    import vinted_publisher.ai as ai_mod
    import vinted_publisher.barcode as barcode_mod

    sync = tmp_path / "sync"
    state_path = tmp_path / "state.json"
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")

    seen_queries: list[tuple[str, bool]] = []

    def fake_research(query: str, *, allow_generic: bool = False, **_kw):
        seen_queries.append((query, allow_generic))
        q_norm, q_kind = barcode_mod.classify_lookup_query(query, allow_generic=allow_generic) or (query, "PRODUCT_NAME")
        return {
            "barcode": q_norm if q_kind in ("EAN-13", "EAN-8", "UPC-A", "GTIN-14", "ISBN-10", "ISBN-13") else "",
            "query": q_norm,
            "kind": q_kind,
            "found": True,
            "product_name": f"Prodotto {q_norm}",
            "brand": "Sony",
            "category_hint": "Elettronica",
            "specs": {},
            "sources": ["TestSource"],
            "raw_notes": "Ok",
            "suggested_price_eur": 120.0,
        }

    def fake_analyze(*_args, **_kwargs):
        return ListingData(title="Cuffie Sony WH-1000XM5", description="Test", price=120.0)

    monkeypatch.setattr(barcode_mod, "research_product", fake_research)
    monkeypatch.setattr(ai_mod, "analyze_and_generate", fake_analyze)

    app = create_app(sync_dir=sync, state_path=state_path, api_token="", start_watcher=False)
    client = TestClient(app)

    # Upload with a URL in folder creates clean slug + qr.txt + detected_query metadata
    raw_url = "https://shop.example.com/product/wh-1000xm5?ref=qr"
    up = client.post(
        "/api/upload",
        data={"folder": raw_url},
        files=[("files", ("box.jpg", _make_jpeg_bytes(), "image/jpeg"))],
    )
    assert up.status_code == 200
    up_body = up.json()
    slug = up_body["folder"]
    assert "://" not in slug
    assert "?" not in slug
    assert (sync / slug / "qr.txt").read_text(encoding="utf-8").strip() == raw_url
    assert up_body["item"]["detected_query"] == raw_url
    assert up_body["item"]["detected_query_kind"] == "QR_URL"

    # Reject empty and 1-char queries with 400
    assert client.post(f"/api/items/{slug}/barcode", json={"barcode": ""}).status_code == 400
    assert client.post(f"/api/items/{slug}/barcode", json={"barcode": "a"}).status_code == 400

    # Accept product name, QR URL, and SKU
    for idx, q in enumerate(["Sony WH-1000XM5", "https://example.com/p/42", "WH-1000XM5"]):
        # Wait briefly between background scan jobs if one is running
        app.state.jobs.wait_idle(timeout=2.0) if hasattr(app.state.jobs, "wait_idle") else None
        resp = client.post(f"/api/items/{slug}/barcode", json={"barcode": q})
        assert resp.status_code == 200, f"failed on {q}: {resp.text}"
        # Let background job finish so next scan isn't blocked by job lock
        for _ in range(50):
            if not app.state.jobs.is_running():
                break
            import time
            time.sleep(0.02)

    assert len(seen_queries) == 3
    assert [q for q, _ in seen_queries] == [
        "Sony WH-1000XM5",
        "https://example.com/p/42",
        "WH-1000XM5",
    ]
    assert all(allow for _, allow in seen_queries)


def test_prune_deleted_folders_preserves_published_and_retries_pending(tmp_path: Path, monkeypatch):
    import time
    import vinted_publisher.ai as ai_mod
    import vinted_publisher.barcode as barcode_mod

    sync = tmp_path / "sync"
    sync.mkdir(parents=True)
    state_path = tmp_path / "state.json"

    # Existing folder with photos stuck in pending
    alive = sync / "6298042001541"
    alive.mkdir()
    (alive / "01.jpg").write_bytes(_make_jpeg_bytes())

    # Empty leftover folder (no photos, no syncthing tmp)
    empty_dir = sync / "cartella-vuota"
    empty_dir.mkdir()

    store = StateStore(state_path)
    store.mark("6298042001541", Status.PENDING)
    store.mark("cartella-eliminata-pending", Status.PENDING)
    store.mark("cartella-eliminata-analyzed", Status.ANALYZED, ListingData(title="Vecchio", price=20.0))
    store.mark("cartella-vuota", Status.PENDING)
    store.mark("gia-pubblicato", Status.PUBLISHED, ListingData(title="Pubblicato", price=30.0), listing_id="https://www.vinted.it/items/999")
    store.mark("gia-bozza", Status.DRAFT, ListingData(title="Bozza", price=25.0))

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(barcode_mod, "research_product", lambda *_a, **_kw: {"found": False, "barcode": "", "query": "", "kind": "EAN-13"})
    analyzed_folders: list[str] = []

    def fake_analyze(photos, *_args, **_kwargs):
        analyzed_folders.append(photos[0].parent.name)
        return ListingData(title="Profumo Lattafa", description="Nuovo sigillato", price=35.0)

    monkeypatch.setattr(ai_mod, "analyze_and_generate", fake_analyze)

    app = create_app(sync_dir=sync, state_path=state_path, api_token="", start_watcher=False)
    client = TestClient(app)

    res = client.get("/api/items")
    assert res.status_code == 200
    folders = {it["folder"] for it in res.json()["items"]}
    # Deleted unpublished folders & empty leftover are automatically pruned
    assert "cartella-eliminata-pending" not in folders
    assert "cartella-eliminata-analyzed" not in folders
    assert "cartella-vuota" not in folders
    # Alive pending folder + published/draft history are kept
    assert "6298042001541" in folders
    assert "gia-pubblicato" in folders
    assert "gia-bozza" in folders

    # Bulk scan without explicit folder list retries the pending folder
    scan_res = client.post("/api/jobs/scan", json={})
    assert scan_res.status_code == 200
    for _ in range(50):
        if not app.state.jobs.is_running():
            break
        time.sleep(0.02)
    assert analyzed_folders == ["6298042001541"]
    updated = client.get("/api/items/6298042001541").json()
    assert updated["status"] == "analyzed"


def _make_patterned_jpeg(seed: int = 1, size=(400, 500)) -> bytes:
    """Create a realistic high-contrast patterned image (never mistaken for covered lens)."""
    from PIL import ImageDraw

    img = Image.new("RGB", size, color=(215, 200, 180))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 60, size[0] - 40, size[1] - 60], fill=(35 + seed * 15, 55, 85), outline=(240, 220, 190), width=6)
    for y in range(90, size[1] - 80, 28):
        draw.line([(60, y), (size[0] - 60, y + 10)], fill=(230, 230, 230), width=3)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _make_ean13_jpeg(code: str = "6298042001534") -> bytes:
    import zxingcpp

    bc = zxingcpp.create_barcode(code, zxingcpp.BarcodeFormat.EAN13)
    raw = Image.fromarray(bc.to_image(scale=4)).convert("RGB")
    canvas = Image.new("RGB", (raw.width + 80, raw.height + 80), (255, 255, 255))
    canvas.paste(raw, (40, 40))
    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def test_flat_inbox_barcode_dark_separator_and_low_token_pipeline(tmp_path: Path, monkeypatch):
    import time
    import vinted_publisher.ai as ai_mod
    import vinted_publisher.barcode as barcode_mod
    from vinted_publisher.inbox import (
        detect_codes_in_image,
        is_covered_lens_separator,
        process_inbox,
    )

    sync = tmp_path / "sync"
    sync.mkdir(parents=True)
    state_path = tmp_path / "state.json"

    # 1. Verify covered-lens detector separates dark/red-finger shots from normal photos
    normal_p = tmp_path / "normal.jpg"
    normal_p.write_bytes(_make_patterned_jpeg(1))
    dark_p = tmp_path / "dark.jpg"
    dark_p.write_bytes(_make_jpeg_bytes(color=(7, 6, 8), size=(320, 400)))
    red_finger_p = tmp_path / "finger.jpg"
    red_finger_p.write_bytes(_make_jpeg_bytes(color=(92, 20, 16), size=(320, 400)))
    assert is_covered_lens_separator(normal_p) is False
    assert is_covered_lens_separator(dark_p) is True
    assert is_covered_lens_separator(red_finger_p) is True

    # 2. Verify real 0-token zxing-cpp barcode decoding
    bc_p = tmp_path / "ean.jpg"
    bc_p.write_bytes(_make_ean13_jpeg("6298042001534"))
    decoded = detect_codes_in_image(bc_p)
    assert decoded and decoded[0]["query"] == "6298042001534"
    assert decoded[0]["kind"] == "EAN-13"

    # 3. Verify AI image downscaling & photo sampling (token optimization)
    big_p = tmp_path / "big.jpg"
    big_p.write_bytes(_make_patterned_jpeg(2, size=(2400, 1800)))
    small_bytes, small_mime = ai_mod._prepare_ai_jpeg(big_p, max_side=768)
    assert small_mime == "image/jpeg"
    with Image.open(io.BytesIO(small_bytes)) as resized:
        assert max(resized.size) <= 768
    assert ai_mod._sample_photo_indices(8, 4) == [0, 2, 5, 7]

    # 4. Drop flat photos into SYNC_DIR root:
    #    Product A (2 photos ending with EAN-13)
    #    Product B (2 photos ending with covered-lens dark shot -> deleted)
    #    Product C (1 trailing photo waiting for delimiter)
    (sync / "20261211_160001.jpg").write_bytes(_make_patterned_jpeg(1))
    (sync / "20261211_160005.jpg").write_bytes(_make_ean13_jpeg("6298042001534"))
    (sync / "20261211_160101.jpg").write_bytes(_make_patterned_jpeg(2))
    (sync / "20261211_160104.jpg").write_bytes(_make_patterned_jpeg(3))
    (sync / "20261211_160108.jpg").write_bytes(_make_jpeg_bytes(color=(6, 6, 7), size=(320, 400)))
    (sync / "20261211_160201.jpg").write_bytes(_make_patterned_jpeg(4))

    # Syncthing temp file in root must pause grouping cleanly
    tmp_sync = sync / ".syncthing.20261211_160202.jpg.tmp"
    tmp_sync.write_bytes(b"partial")
    blocked = process_inbox(sync)
    assert blocked["syncing"] is True
    assert blocked["created"] == []
    tmp_sync.unlink()

    # Process flat inbox
    res = process_inbox(sync)
    assert res["syncing"] is False
    assert len(res["created"]) == 2
    assert res["created"][0]["folder"] == "6298042001534"
    assert res["created"][0]["has_label"] is True
    assert res["created"][0]["photo_count"] == 2
    assert res["created"][1]["folder"].startswith("senza-etichetta-")
    assert res["created"][1]["has_label"] is False
    assert res["created"][1]["photo_count"] == 2
    assert res["deleted_separators"] == ["20261211_160108.jpg"]
    assert res["waiting"] == ["20261211_160201.jpg"]
    assert not (sync / "20261211_160108.jpg").exists()

    no_label_folder = res["created"][1]["folder"]

    # 5. Verify API: overview inbox, signed inbox thumb, single-call web search for no-label, and label_status
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    research_calls: list[str] = []
    ai_calls: list[tuple[str, bool]] = []

    def fake_research(query: str, **_kw):
        research_calls.append(query)
        return {
            "barcode": query,
            "query": query,
            "kind": "EAN-13",
            "found": True,
            "product_name": "French Avenue Perfume 100ml",
            "brand": "French Avenue",
            "specs": ["100 ml"],
            "sources": [],
            "providers_hit": ["openbeautyfacts"],
        }

    def fake_analyze(photos, *_args, enable_web_search: bool = False, web_sources_out=None, **_kwargs):
        ai_calls.append((photos[0].parent.name, enable_web_search))
        if enable_web_search and web_sources_out is not None:
            web_sources_out.append({"title": "Web", "url": "https://example.com"})
        return ListingData(title="Prodotto Test", description="Ok", price=30.0)

    monkeypatch.setattr(barcode_mod, "research_product", fake_research)
    monkeypatch.setattr(ai_mod, "analyze_and_generate", fake_analyze)

    app = create_app(sync_dir=sync, state_path=state_path, api_token="tok", start_watcher=False)
    client = TestClient(app)
    hdr = {"Authorization": "Bearer tok"}

    ov = client.get("/api/overview", headers=hdr)
    assert ov.status_code == 200
    inbox = ov.json()["inbox"]
    assert inbox["waiting_count"] == 1
    assert inbox["photos"][0]["filename"] == "20261211_160201.jpg"
    # Signed inbox thumbnail works without Authorization header
    thumb_resp = client.get(inbox["photos"][0]["thumb_url"])
    assert thumb_resp.status_code == 200

    # Run bulk scan on both grouped products (one with EAN-13, one without label)
    scan_r = client.post("/api/jobs/scan", headers=hdr, json={})
    assert scan_r.status_code == 200
    for _ in range(50):
        if not app.state.jobs.is_running():
            break
        time.sleep(0.02)

    # Barcode item used research_product + enable_web_search=False
    # No-label item skipped research_product and used single-call enable_web_search=True
    assert research_calls == ["6298042001534"]
    ai_map = dict(ai_calls)
    assert ai_map["6298042001534"] is False
    assert ai_map[no_label_folder] is True

    it_bc = client.get("/api/items/6298042001534", headers=hdr).json()
    it_nl = client.get(f"/api/items/{no_label_folder}", headers=hdr).json()
    assert it_bc["label_status"] == "barcode"
    assert it_nl["label_status"] == "none"
    assert it_nl["barcode_info"]["kind"] == "NO_LABEL"
    assert it_nl["barcode_info"]["has_label"] is False

    # Selective flush with barcode in FIRST photo (not last) leaves remaining photo in queue
    (sync / "20261211_160205.jpg").write_bytes(_make_ean13_jpeg("6298042001541"))
    (sync / "20261211_160210.jpg").write_bytes(_make_patterned_jpeg(5))
    sel_r = client.post(
        "/api/inbox/flush",
        headers=hdr,
        json={"name": "", "filenames": ["20261211_160205.jpg", "20261211_160210.jpg"], "auto_scan": False},
    )
    assert sel_r.status_code == 200
    assert sel_r.json()["created"]["folder"] == "6298042001541"
    assert sel_r.json()["created"]["has_label"] is True
    assert sel_r.json()["created"]["photo_count"] == 2
    assert sel_r.json()["inbox"]["waiting_count"] == 1

    # Flush remaining trailing waiting photo from PWA
    flush_r = client.post("/api/inbox/flush", headers=hdr, json={"name": "", "auto_scan": False})
    assert flush_r.status_code == 200
    assert flush_r.json()["item"]["label_status"] == "none"
    assert flush_r.json()["inbox"]["waiting_count"] == 0


def test_photo_trash_soft_delete_restore_and_empty(tmp_path: Path):
    sync = tmp_path / "sync"
    sync.mkdir(parents=True)
    state_path = tmp_path / "state.json"

    # 1 photo in flat inbox + 2 photos in an item folder
    (sync / "coda_1.jpg").write_bytes(_make_patterned_jpeg(1))
    item_dir = sync / "maglia-verde"
    item_dir.mkdir()
    (item_dir / "front.jpg").write_bytes(_make_patterned_jpeg(2))
    (item_dir / "back.jpg").write_bytes(_make_patterned_jpeg(3))

    app = create_app(sync_dir=sync, state_path=state_path, api_token="tok", start_watcher=False)
    client = TestClient(app)
    hdr = {"Authorization": "Bearer tok"}

    # X on inbox photo moves it to .trash (soft-delete)
    r1 = client.delete("/api/inbox/coda_1.jpg", headers=hdr)
    assert r1.status_code == 200
    assert r1.json()["trashed"] is True
    assert not (sync / "coda_1.jpg").exists()
    assert (sync / ".trash" / "coda_1.jpg").exists()

    # Trash on item photo moves it to .trash recording origin_folder
    r2 = client.delete("/api/items/maglia-verde/photos/back.jpg", headers=hdr)
    assert r2.status_code == 200
    assert r2.json()["trashed"] is True
    assert not (item_dir / "back.jpg").exists()
    assert (sync / ".trash" / "back.jpg").exists()

    # Overview exposes both trashed photos with working signed thumbnail URLs
    ov = client.get("/api/overview", headers=hdr).json()
    assert ov["trash"]["count"] == 2
    assert ov["inbox"]["waiting_count"] == 0
    thumb_url = ov["trash"]["photos"][0]["thumb_url"]
    assert client.get(thumb_url).status_code == 200

    # Restore item photo -> goes back into maglia-verde/
    res_item = client.post("/api/trash/back.jpg/restore", headers=hdr)
    assert res_item.status_code == 200
    assert res_item.json()["restored"]["restored_to"] == "maglia-verde"
    assert (item_dir / "back.jpg").exists()
    assert res_item.json()["trash"]["count"] == 1

    # Restore inbox photo -> goes back into sync root queue
    res_inbox = client.post("/api/trash/coda_1.jpg/restore", headers=hdr)
    assert res_inbox.status_code == 200
    assert res_inbox.json()["restored"]["restored_to"] is None
    assert (sync / "coda_1.jpg").exists()
    assert res_inbox.json()["trash"]["count"] == 0

    # Trash again and empty trash permanently
    assert client.delete("/api/inbox/coda_1.jpg", headers=hdr).status_code == 200
    emp = client.post("/api/trash/empty", headers=hdr)
    assert emp.status_code == 200
    assert emp.json()["deleted_count"] == 1
    assert emp.json()["trash"]["count"] == 0
    assert not (sync / ".trash").exists()


def test_barcode_strict_priority_over_qr_and_lot_strings(tmp_path: Path):
    import zxingcpp
    from vinted_publisher.barcode import extract_barcode
    from vinted_publisher.inbox import detect_best_code_in_photos, detect_codes_in_image

    # Timestamp/lot QR string must NOT falsely extract as UPC-A
    assert extract_barcode("C-202510241003-186354") is None
    # Valid embedded EAN-13 with valid check digit still works
    assert extract_barcode("profumo-6298042001725") == ("6298042001725", "EAN-13")

    # Single photo containing BOTH a QR code (lot/URL) AND a 1D EAN-13 barcode -> 1D EAN-13 wins
    qr_bc = zxingcpp.create_barcode("https://shop.example.com/item/42", zxingcpp.BarcodeFormat.QRCode)
    ean_bc = zxingcpp.create_barcode("6298042001725", zxingcpp.BarcodeFormat.EAN13)
    qr_img = Image.fromarray(qr_bc.to_image(scale=4)).convert("RGB")
    ean_img = Image.fromarray(ean_bc.to_image(scale=4)).convert("RGB")

    combo = Image.new("RGB", (max(qr_img.width, ean_img.width) + 120, qr_img.height + ean_img.height + 160), (255, 255, 255))
    combo.paste(qr_img, (60, 40))
    combo.paste(ean_img, (60, qr_img.height + 100))
    combo_path = tmp_path / "combo.jpg"
    combo.save(combo_path, format="JPEG", quality=92)

    found = detect_codes_in_image(combo_path)
    assert len(found) >= 2
    assert found[0]["query"] == "6298042001725"
    assert found[0]["kind"] == "EAN-13"
    assert found[0]["is_linear"] is True
    assert found[0]["priority"] < found[1]["priority"]

    # Multi-photo: photo 1 has EAN-13, photo 2 (last) has QR -> EAN-13 still wins!
    p1 = tmp_path / "01_ean.jpg"
    p1.write_bytes(_make_ean13_jpeg("6298042001725"))
    p2 = tmp_path / "02_qr.jpg"
    qr_only = Image.new("RGB", (qr_img.width + 80, qr_img.height + 80), (255, 255, 255))
    qr_only.paste(qr_img, (40, 40))
    qr_only.save(p2, format="JPEG", quality=92)

    best = detect_best_code_in_photos([p1, p2])
    assert best is not None
    assert best["query"] == "6298042001725"
    assert best["kind"] == "EAN-13"

    # When ONLY a QR code exists (no barcode), QR is cleanly returned
    best_qr = detect_best_code_in_photos([p2])
    assert best_qr is not None
    assert best_qr["kind"] == "QR_URL"
    assert "shop.example.com/item/42" in best_qr["query"]






