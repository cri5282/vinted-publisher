"""Tests for Option A + 2 automatic visual search cascade, 0-token compilation, and UI/API persistence."""
from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from vinted_publisher import ai as ai_mod
from vinted_publisher import barcode as barcode_mod
from vinted_publisher import visual_search as vs_mod
from vinted_publisher.jobs import JobManager
from vinted_publisher.models import ListingData, StateStore, Status
from vinted_publisher.web import create_app


def _make_photo(path: Path, color=(90, 120, 150)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (300, 360), color=color)
    img.save(path, format="JPEG", quality=85)
    return path


def _clear_visual_env(monkeypatch):
    for var in (
        "GOOGLE_VISION_API_KEY",
        "SERPAPI_API_KEY",
        "SEARCHAPI_API_KEY",
        "AUTO_VISUAL_SEARCH",
        "PUBLIC_API_BASE_URL",
        "NOVNC_PUBLIC_URL",
    ):
        monkeypatch.delenv(var, raising=False)


def test_rank_low_value_and_parse_price_eur():
    assert vs_mod.parse_price_eur("€ 120,00") == 120.0
    assert vs_mod.parse_price_eur("89,90 €") == 89.9
    assert vs_mod.parse_price_eur("1.250,00 EUR") == 1250.0
    assert vs_mod.parse_price_eur("89.90") == 89.9
    assert vs_mod.parse_price_eur({"value": "55,00 €"}) == 55.0
    assert vs_mod.parse_price_eur("n/a") is None

    assert vs_mod.is_low_value_match({"url": "https://www.pinterest.it/pin/12345/"}) is True
    assert vs_mod.is_low_value_match({"url": "https://cdn.example.com/photo.jpg?w=800"}) is True
    assert vs_mod.is_low_value_match({"url": "https://www.zalando.it/nike-air-123.html"}) is False

    raw = [
        {"title": "Pin bella maglia", "url": "https://www.pinterest.com/pin/999", "source": "pinterest.com"},
        {"title": "Foto diretta", "url": "https://img.example.com/pic.png", "source": "img.example.com"},
        {"title": "Store generico EU", "url": "https://shop.example.com/item-1", "source": "shop.example.com"},
        {
            "title": "T-shirt Stone Island Marina celeste",
            "url": "https://www.zalando.it/stone-island-t-shirt.html",
            "source": "zalando.it",
            "price": "165,00 €",
        },
    ]
    ranked = vs_mod.rank_visual_matches(raw)
    assert ranked[0]["source"] == "zalando.it"
    assert ranked[1]["source"] == "shop.example.com"
    assert ranked[-1]["url"].startswith("https://") and vs_mod.is_low_value_match(ranked[-1])


def test_auto_visual_search_cascade_option_a(monkeypatch, tmp_path: Path):
    _clear_visual_env(monkeypatch)
    monkeypatch.setenv("GOOGLE_VISION_API_KEY", "g-key")
    monkeypatch.setenv("SERPAPI_API_KEY", "s-key")
    photo = _make_photo(tmp_path / "front.jpg")

    called: list[str] = []

    # 1) Vision returns usable product -> stops immediately without touching SerpApi quota
    def fake_usable(_photo_path, *, public_image_url=None, provider=None):
        called.append(str(provider))
        assert provider == "google_vision"
        return {
            "provider": "google_vision",
            "best_guesses": ["Nike Air Max 90"],
            "entities": [{"description": "Nike", "score": 0.9}],
            "matches": [
                {"title": "Nike Air Max 90", "url": "https://www.zalando.it/nike-90.html", "source": "zalando.it"}
            ],
        }

    monkeypatch.setattr(vs_mod, "search_photo_visually", fake_usable)
    res1 = vs_mod.auto_visual_search_photo(
        photo,
        public_image_url="https://telegram-bots.tail594c6e.ts.net/api/media/photo/a/front.jpg",
    )
    assert called == ["google_vision"]
    assert res1["provider"] == "google_vision"
    assert res1["providers_tried"] == ["google_vision"]
    assert vs_mod.has_usable_product_matches(res1)

    # 2) Vision returns only Pinterest -> falls back to SerpApi
    called.clear()

    def fake_pinterest_then_serp(_photo_path, *, public_image_url=None, provider=None):
        called.append(str(provider))
        if provider == "google_vision":
            return {
                "provider": "google_vision",
                "best_guesses": ["Giacca vintage"],
                "entities": [],
                "matches": [{"title": "Pin", "url": "https://www.pinterest.it/pin/11", "source": "pinterest.it"}],
            }
        return {
            "provider": "serpapi",
            "best_guesses": ["Carhartt Detroit Jacket"],
            "entities": [],
            "matches": [
                {
                    "title": "Carhartt WIP Detroit Jacket",
                    "url": "https://www.yoox.com/it/carhartt-detroit",
                    "source": "yoox.com",
                    "price": "229,00 €",
                }
            ],
        }

    monkeypatch.setattr(vs_mod, "search_photo_visually", fake_pinterest_then_serp)
    res2 = vs_mod.auto_visual_search_photo(
        photo,
        public_image_url="https://telegram-bots.tail594c6e.ts.net/api/media/photo/a/front.jpg",
    )
    assert called == ["google_vision", "serpapi"]
    assert res2["provider"] == "serpapi"
    assert res2["providers_tried"] == ["google_vision", "serpapi"]
    assert res2["matches"][0]["source"] == "yoox.com"

    # 3) Vision raises error -> falls back cleanly to SerpApi
    called.clear()

    def fake_vision_err_then_serp(_photo_path, *, public_image_url=None, provider=None):
        called.append(str(provider))
        if provider == "google_vision":
            raise RuntimeError("HTTP 500")
        return {
            "provider": "serpapi",
            "best_guesses": ["Giacca"],
            "entities": [],
            "matches": [{"title": "Store", "url": "https://shop.example.it/p/1", "source": "shop.example.it"}],
        }

    monkeypatch.setattr(vs_mod, "search_photo_visually", fake_vision_err_then_serp)
    res3 = vs_mod.auto_visual_search_photo(
        photo,
        public_image_url="https://telegram-bots.tail594c6e.ts.net/api/media/photo/a/front.jpg",
    )
    assert called == ["google_vision", "serpapi"]
    assert res3["provider"] == "serpapi"

    # 4) SerpApi skipped cleanly when URL is localhost or missing
    called.clear()
    res4 = vs_mod.auto_visual_search_photo(
        photo,
        public_image_url="http://127.0.0.1:8765/api/media/photo/a/front.jpg",
        providers=["serpapi"],
    )
    assert called == []
    assert res4["matches"] == []
    assert res4["attempts"][0]["provider"] == "serpapi"
    assert res4["attempts"][0]["ok"] is False


def test_build_report_from_visual_search(monkeypatch):
    # 1) Page fetch returns metadata without retail price -> inherits match price
    def fake_meta(url: str):
        return {
            "barcode": url,
            "query": url,
            "kind": "QR_URL",
            "found": True,
            "product_name": "Stone Island Maglia Celeste",
            "brand": "Stone Island",
            "model": "SS24",
            "category_hint": "Magliette",
            "retail_price_eur": None,
            "specs": ["Colore: Azzurro"],
            "summary": "T-shirt in cotone con patch logo sulla manica.",
            "sources": [{"title": "store.example.it", "url": url}],
            "providers_hit": ["qr_page"],
            "searched_at": "2026-12-14T10:00:00",
        }

    monkeypatch.setattr(vs_mod, "fetch_product_metadata_zero_token", fake_meta)
    rep1, url1 = vs_mod.build_report_from_visual_search(
        {
            "provider": "serpapi",
            "matches": [
                {
                    "title": "Stone Island T-shirt celeste",
                    "url": "https://store.example.it/p/1",
                    "source": "store.example.it",
                    "price": "150,00 €",
                }
            ],
        }
    )
    assert rep1 is not None
    assert url1 == "https://store.example.it/p/1"
    assert rep1["kind"] == "VISUAL_MATCH"
    assert rep1["retail_price_eur"] == 150.0
    assert "visual_serpapi" in rep1["providers_hit"]

    # 2) All fetches blocked (found=False) -> falls back to top usable match title & price
    monkeypatch.setattr(
        vs_mod,
        "fetch_product_metadata_zero_token",
        lambda u: {"found": False, "barcode": u, "query": u, "kind": "QR_URL"},
    )
    rep2, url2 = vs_mod.build_report_from_visual_search(
        {
            "provider": "google_vision",
            "matches": [
                {
                    "title": "Felpa Carhartt Chase Grigia",
                    "url": "https://blocked.example.it/carhartt",
                    "source": "blocked.example.it",
                    "price": "95,00 €",
                }
            ],
        }
    )
    assert rep2 is not None
    assert url2 == "https://blocked.example.it/carhartt"
    assert rep2["found"] is True
    assert rep2["product_name"] == "Felpa Carhartt Chase Grigia"
    assert rep2["retail_price_eur"] == 95.0
    assert "visual_match_title" in rep2["providers_hit"]

    # 3) Only social/low-value matches -> (None, None)
    rep3, url3 = vs_mod.build_report_from_visual_search(
        {
            "provider": "google_vision",
            "matches": [{"title": "Pin", "url": "https://www.instagram.com/p/abc/", "source": "instagram.com"}],
        }
    )
    assert rep3 is None and url3 is None


def test_job_manager_run_scan_option_a_plus_2(monkeypatch, tmp_path: Path):
    _clear_visual_env(monkeypatch)
    monkeypatch.setenv("GOOGLE_VISION_API_KEY", "g-key")
    monkeypatch.setenv("SERPAPI_API_KEY", "s-key")

    sync_dir = tmp_path / "sync"
    state_path = tmp_path / "state.json"

    def make_jobs(gemini_key: str = ""):
        return JobManager(
            sync_dir_fn=lambda: sync_dir,
            state_fn=lambda: StateStore(state_path),
            domain_fn=lambda: "vinted.it",
            api_key_fn=lambda: gemini_key,
            style_limit_fn=lambda: 10,
            photo_public_url_fn=lambda folder, fn: f"https://oracle.example.ts.net/api/media/photo/{folder}/{fn}?web=1",
        )

    # Case A: Unlabeled item resolved in 0 Gemini tokens (even with GEMINI_API_KEY="")
    f1 = sync_dir / "senza-etichetta-01"
    _make_photo(f1 / "01-cover.jpg")
    _make_photo(f1 / "02-detail.jpg")

    ai_calls: list[str] = []

    def fake_ai(*_args, **_kwargs):
        ai_calls.append("called")
        return ListingData(title="AI Fallback Item", price=25.0, condition="Ottime condizioni")

    monkeypatch.setattr(ai_mod, "analyze_and_generate", fake_ai)
    monkeypatch.setattr(vs_mod, "detect_best_code_in_photos", lambda *_a, **_k: None, raising=False)

    # Mock vision returning usable e-commerce match & metadata lookup
    monkeypatch.setattr(
        vs_mod,
        "auto_visual_search_photo",
        lambda p, **_kw: {
            "configured": True,
            "provider": "google_vision",
            "providers_tried": ["google_vision"],
            "best_guesses": ["Lattafa Khamrah"],
            "entities": [{"description": "Lattafa", "score": 0.9}],
            "matches": [
                {
                    "title": "Lattafa Khamrah EDP 100ml",
                    "url": "https://notino.example.it/lattafa-khamrah",
                    "source": "notino.example.it",
                    "price": "40,00 €",
                    "thumbnail": None,
                },
                {
                    "title": "Alternativa Store",
                    "url": "https://alt.example.it/lattafa",
                    "source": "alt.example.it",
                    "price": "42,00 €",
                    "thumbnail": None,
                },
            ],
            "searched_at": "2026-12-14T13:00:00",
        },
    )
    monkeypatch.setattr(
        vs_mod,
        "fetch_product_metadata_zero_token",
        lambda u: {
            "barcode": u,
            "query": u,
            "kind": "QR_URL",
            "found": True,
            "product_name": "Khamrah Eau de Parfum 100 ml",
            "brand": "Lattafa",
            "model": "",
            "category_hint": "Profumi",
            "retail_price_eur": 40.0,
            "specs": ["Formato/Taglia: 100 ml"],
            "summary": "Profumo arabo unisex caldo e speziato.",
            "sources": [{"title": "notino.example.it", "url": u}],
            "providers_hit": ["qr_page"],
            "searched_at": "2026-12-14T13:00:00",
        },
    )

    jm_no_gemini = make_jobs(gemini_key="")
    res_a = jm_no_gemini._run_scan(["senza-etichetta-01"])
    assert res_a == {"total": 1, "ok": 1, "errors": 0}
    assert ai_calls == []

    st = StateStore(state_path)
    rec_a = st.get_processed("senza-etichetta-01")
    assert rec_a is not None
    assert rec_a["status"] == Status.ANALYZED.value
    assert rec_a["listing_data"]["brand"] == "Lattafa"
    assert rec_a["listing_data"]["price"] == 24.0  # 40.0 * 0.60
    assert rec_a["barcode_info"]["kind"] == "VISUAL_MATCH"
    assert rec_a["visual_search"]["photo_filename"] == "01-cover.jpg"
    assert rec_a["visual_search"]["selected_url"] == "https://notino.example.it/lattafa-khamrah"
    assert len(rec_a["visual_search"]["matches"]) == 2

    # Case B: force_ai=True bypasses 0-token visual auto-compilation and invokes Gemini
    jm_with_gemini = make_jobs(gemini_key="fake-gemini")
    res_b = jm_with_gemini._run_scan(["senza-etichetta-01"], force_ai=True)
    assert res_b == {"total": 1, "ok": 1, "errors": 0}
    assert ai_calls == ["called"]
    st.reload()
    rec_b = st.get_processed("senza-etichetta-01")
    assert rec_b["listing_data"]["title"] == "AI Fallback Item"

    # Case C: Unlabeled item with NO usable visual matches falls back to Gemini & keeps partial visual_search
    ai_calls.clear()
    f2 = sync_dir / "senza-etichetta-02"
    _make_photo(f2 / "01.jpg")
    monkeypatch.setattr(
        vs_mod,
        "auto_visual_search_photo",
        lambda *_a, **_kw: {
            "configured": True,
            "provider": "google_vision",
            "providers_tried": ["google_vision", "serpapi"],
            "best_guesses": ["Maglia vintage"],
            "entities": [],
            "matches": [{"title": "Pin", "url": "https://pinterest.com/pin/1", "source": "pinterest.com"}],
            "searched_at": "2026-12-14T13:01:00",
        },
    )
    res_c = jm_with_gemini._run_scan(["senza-etichetta-02"])
    assert res_c == {"total": 1, "ok": 1, "errors": 0}
    assert ai_calls == ["called"]
    st.reload()
    rec_c = st.get_processed("senza-etichetta-02")
    assert rec_c["visual_search"]["best_guesses"] == ["Maglia vintage"]

    # Case D: Barcode photo fails DB lookup (found=False) -> visual search skips barcode photo!
    ai_calls.clear()
    f3 = sync_dir / "capo-con-barcode-sconosciuto"
    p_front = _make_photo(f3 / "01-front.jpg")
    p_code = _make_photo(f3 / "02-barcode.jpg")
    picked_paths: list[str] = []

    monkeypatch.setattr(
        "vinted_publisher.jobs.detect_best_code_in_photos",
        lambda _photos: {"query": "8000000000007", "kind": "EAN13", "priority": 0, "filename": p_code.name},
    )
    monkeypatch.setattr(
        barcode_mod,
        "research_product",
        lambda q, **_kw: {"barcode": q, "query": q, "kind": "EAN13", "found": False, "specs": []},
    )

    def fake_visual_skip(photo_path: Path, **_kw):
        picked_paths.append(photo_path.name)
        return {
            "configured": True,
            "provider": "serpapi",
            "providers_tried": ["google_vision", "serpapi"],
            "best_guesses": [],
            "entities": [],
            "matches": [
                {
                    "title": "Felpa Champion Blu",
                    "url": "https://shop.example.it/champion-blu",
                    "source": "shop.example.it",
                    "price": "70,00 €",
                }
            ],
            "searched_at": "2026-12-14T13:02:00",
        }

    monkeypatch.setattr(vs_mod, "auto_visual_search_photo", fake_visual_skip)
    res_d = jm_with_gemini._run_scan(["capo-con-barcode-sconosciuto"])
    assert res_d == {"total": 1, "ok": 1, "errors": 0}
    assert picked_paths == [p_front.name]  # Skipped 02-barcode.jpg!
    assert ai_calls == []


def test_api_visual_search_persistence_and_background_origin(monkeypatch, tmp_path: Path):
    _clear_visual_env(monkeypatch)
    monkeypatch.setenv("NOVNC_PUBLIC_URL", "https://telegram-bots.tail594c6e.ts.net:6080/vnc.html?autoconnect=1")
    monkeypatch.setenv("GOOGLE_VISION_API_KEY", "fake-gv")

    sync_dir = tmp_path / "sync"
    state_path = tmp_path / "state.json"
    folder_new = "new-item"
    folder_proc = "processed-item"
    _make_photo(sync_dir / folder_new / "cover.jpg")
    _make_photo(sync_dir / folder_proc / "cover.jpg")

    store = StateStore(state_path)
    store.mark(
        folder_proc,
        Status.ANALYZED,
        listing_data=ListingData(title="Vecchio titolo", price=10.0),
        visual_search={
            "provider": "google_vision",
            "photo_filename": "cover.jpg",
            "best_guesses": ["Prodotto Test"],
            "entities": [],
            "matches": [
                {"title": "Prodotto A", "url": "https://shop.example.it/a", "source": "shop.example.it", "price": "50,00 €", "thumbnail": None},
                {"title": "Prodotto B", "url": "https://shop.example.it/b", "source": "shop.example.it", "price": "60,00 €", "thumbnail": None},
            ],
            "selected_url": "https://shop.example.it/a",
            "searched_at": "2026-12-14T12:00:00",
        },
    )

    app = create_app(sync_dir=sync_dir, state_path=state_path, api_token="tok-auto")
    assert app.state.resolve_background_public_origin() == "https://telegram-bots.tail594c6e.ts.net"

    client = TestClient(app)
    hdr = {"Authorization": "Bearer tok-auto"}

    # GET /api/items exposes persisted visual_search
    items = client.get("/api/items", headers=hdr).json()["items"]
    by_folder = {it["folder"]: it for it in items}
    assert by_folder[folder_proc]["visual_search"]["selected_url"] == "https://shop.example.it/a"
    assert len(by_folder[folder_proc]["visual_search"]["matches"]) == 2
    assert by_folder[folder_new]["visual_search"] is None

    # import-url updates visual_search.selected_url on existing item
    monkeypatch.setattr(
        vs_mod,
        "fetch_product_metadata_zero_token",
        lambda u: {
            "barcode": u,
            "query": u,
            "kind": "QR_URL",
            "found": True,
            "product_name": "Prodotto B Aggiornato",
            "brand": "BrandB",
            "model": "",
            "category_hint": "",
            "retail_price_eur": 60.0,
            "specs": [],
            "summary": "Descrizione Prodotto B",
            "sources": [{"title": "shop.example.it", "url": u}],
            "providers_hit": ["qr_page"],
            "searched_at": "2026-12-14T13:05:00",
        },
    )
    # Note: web.py imported fetch_product_metadata_zero_token directly, patch it too
    monkeypatch.setattr(
        "vinted_publisher.web.fetch_product_metadata_zero_token",
        vs_mod.fetch_product_metadata_zero_token,
    )

    imp = client.post(
        f"/api/items/{folder_proc}/import-url",
        headers=hdr,
        json={"url": "https://shop.example.it/b"},
    )
    assert imp.status_code == 200
    imp_item = imp.json()["item"]
    assert imp_item["listing_data"]["brand"] == "BrandB"
    assert imp_item["visual_search"]["selected_url"] == "https://shop.example.it/b"

    # Manual visual-search persists visual_search onto processed item without changing status,
    # and does NOT turn a "new" item into "pending"
    monkeypatch.setattr(
        "vinted_publisher.web.auto_visual_search_photo",
        lambda *_a, **_kw: {
            "configured": True,
            "provider": "google_vision",
            "providers_tried": ["google_vision"],
            "attempts": [{"provider": "google_vision", "ok": True, "match_count": 1, "usable_count": 1, "error": None}],
            "best_guesses": ["Nuova Ipotesi"],
            "entities": [],
            "matches": [
                {"title": "Match X", "url": "https://shop.example.it/x", "source": "shop.example.it", "price": "30,00 €", "thumbnail": None}
            ],
            "searched_at": "2026-12-14T13:06:00",
        },
    )

    vs_proc = client.post(f"/api/items/{folder_proc}/photos/cover.jpg/visual-search", headers=hdr)
    assert vs_proc.status_code == 200
    assert vs_proc.json()["visual_search"]["best_guesses"] == ["Nuova Ipotesi"]

    refreshed_proc = client.get(f"/api/items/{folder_proc}", headers=hdr).json()
    assert refreshed_proc["status"] == "analyzed"
    assert refreshed_proc["visual_search"]["best_guesses"] == ["Nuova Ipotesi"]

    vs_new = client.post(f"/api/items/{folder_new}/photos/cover.jpg/visual-search", headers=hdr)
    assert vs_new.status_code == 200
    refreshed_new = client.get(f"/api/items/{folder_new}", headers=hdr).json()
    assert refreshed_new["status"] == "new"
