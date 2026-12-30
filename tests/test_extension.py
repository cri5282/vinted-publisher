"""Tests for the MV3 Chrome/Edge extension (manifest integrity, JS port parity, Playwright E2E)."""
from __future__ import annotations

import base64
import io
import json
import subprocess
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from test_vinted_form import _build_unmounting_vinted_html

EXT_DIR = Path(__file__).resolve().parent.parent / "extension"


def test_extension_manifest_and_referenced_files():
    manifest_path = EXT_DIR / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert "storage" in manifest["permissions"]
    assert "tabs" in manifest["permissions"]

    refs: list[str] = []
    refs.extend(manifest.get("icons", {}).values())
    action = manifest.get("action", {})
    if action.get("default_popup"):
        refs.append(action["default_popup"])
    refs.extend(action.get("default_icon", {}).values())
    if manifest.get("background", {}).get("service_worker"):
        refs.append(manifest["background"]["service_worker"])
    for cs in manifest.get("content_scripts", []):
        refs.extend(cs.get("js", []))
        refs.extend(cs.get("css", []))
    for war in manifest.get("web_accessible_resources", []):
        refs.extend(war.get("resources", []))

    assert refs, "Manifest should reference extension assets"
    for rel in refs:
        target = EXT_DIR / rel
        assert target.is_file(), f"Missing extension asset referenced in manifest.json: {rel}"


def test_extension_vinted_form_js_parity():
    js_path = EXT_DIR / "vinted_form.js"
    script = f"""
const assert = require('assert');
const F = require({json.dumps(str(js_path))});

assert.ok(F.conditionPattern('Ottime condizioni').test('Ottime'));
assert.ok(F.conditionPattern('Nuovo senza cartellino').test('Nuovo senza cartellino'));
assert.ok(!F.conditionPattern('Nuovo senza cartellino').test('Nuovo con cartellino'));
assert.strictEqual(F.conditionPattern(''), null);

const palette = ['Nero', 'Bianco', 'Grigio', 'Blu', 'Azzurro', 'Blu marino', 'Panna', 'Bordeaux', 'Rosso'];
assert.deepStrictEqual(F.resolveColors('celeste', palette), ['Azzurro']);
assert.deepStrictEqual(F.resolveColors('Blu navy e bianco', palette), ['Blu marino', 'Bianco']);
assert.deepStrictEqual(F.resolveColors('crema', palette), ['Panna']);
assert.deepStrictEqual(F.resolveColors('bordò', palette), ['Bordeaux']);

assert.deepStrictEqual(F.resolveOptions('100% cotone', ['Cotone', 'Lana', 'Poliestere']), ['Cotone']);
assert.deepStrictEqual(F.resolveOptions('cotone, poliestere', ['Cotone', 'Lana', 'Poliestere']), ['Cotone', 'Poliestere']);

assert.strictEqual(F.cleanSize('Taglia L'), 'L');
assert.deepStrictEqual(F.sizeCandidates('M / IT 42 / EU 38').slice(0, 2), ['M / IT 42 / EU 38', 'M']);
assert.ok(F.sizeCandidates('EU 43').includes('43'));

const path = ['Uomo', 'Abbigliamento', 'Magliette', 'T-shirt'];
const men = F.scoreCategory('Uomo > Abbigliamento > Magliette e t-shirt > T-shirt', path, 'Uomo');
const women = F.scoreCategory('Donna > Abbigliamento > Magliette e top > T-shirt', path, 'Uomo');
assert.ok(men > women);
assert.strictEqual(F.categoryQueries(path, 'T-shirt Stone Island')[0], 'T-shirt');

assert.deepStrictEqual(F.orderedPhotos(['a', 'b', 'c'], [2, 0]), ['c', 'a', 'b']);
assert.strictEqual(F.preflightErrors({{ title: '', description: '', category_path: [], condition: '', price: 0 }}, 0).length, 6);
console.log('OK');
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "OK" in proc.stdout


def _make_sample_jpeg_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (96, 120), (45, 75, 130)).save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_extension_content_script_autofill_and_post_publish():
    vinted_form_js = (EXT_DIR / "vinted_form.js").read_text(encoding="utf-8")
    content_vinted_js = (EXT_DIR / "content_vinted.js").read_text(encoding="utf-8")
    widget_css = (EXT_DIR / "widget.css").read_text(encoding="utf-8")
    sample_b64 = _make_sample_jpeg_b64()

    # Suggestion is a weak match (< 3.5), search query returns nothing and unmounts suggestion ->
    # content_vinted.js must reset dropdown to restore suggestion & click it without failing!
    html = _build_unmounting_vinted_html(
        suggestions={"701": "Uomo > Abbigliamento > Maglioni e pullover"},
        search_db={"Maglioni girocollo": {}, "girocollo": {}, "Abbigliamento": {}},
        include_fashion_fields=True,
    )

    sample_item = {
        "folder": "test-formy",
        "status": "approved",
        "photo_count": 1,
        "photos": [
            {
                "index": 0,
                "filename": "front.jpg",
                "url": "/api/media/photo/test-formy/front.jpg",
                "vinted_url": "/api/media/photo/test-formy/front.jpg?vinted=1",
            }
        ],
        "listing_data": {
            "title": "Formy Studio - Maglione Pugnale Snow Effect",
            "description": "Maglione girocollo effetto neve in ottime condizioni.",
            "category_path": ["Uomo", "Abbigliamento", "Maglioni girocollo"],
            "brand": "Formy Studio",
            "size": "M",
            "condition": "Ottime condizioni",
            "color": "Blu",
            "material": "",
            "gender": "Uomo",
            "price": 45.5,
            "photo_order": [0],
        },
    }

    mock_chrome_script = f"""
(() => {{
  window.__VP_FAST_TIMINGS = true;
  window.__vpMessages = window.__vpMessages || [];
  window.__vpActiveFill = window.__vpActiveFill || null;
  const ITEM = {json.dumps(sample_item, ensure_ascii=False)};
  const SAMPLE_B64 = {json.dumps(sample_b64)};
  const WIDGET_CSS = {json.dumps(widget_css)};

  window.chrome = {{
    runtime: {{
      lastError: null,
      getURL: (p) => (p === 'widget.css' ? 'data:text/css;base64,' + btoa(unescape(encodeURIComponent(WIDGET_CSS))) : p),
      onMessage: {{ addListener: () => {{}} }},
      sendMessage: (msg, cb) => {{
        window.__vpMessages.push(msg);
        setTimeout(() => {{
          const a = msg && msg.action;
          if (a === 'GET_CONFIG') cb({{ ok: true, config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }} }});
          else if (a === 'FETCH_ITEMS') cb({{ ok: true, items: [ITEM] }});
          else if (a === 'FETCH_ITEM') cb({{ ok: true, item: ITEM }});
          else if (a === 'FETCH_PHOTO_BASE64') cb({{ ok: true, base64: SAMPLE_B64, contentType: 'image/jpeg' }});
          else if (a === 'SET_ACTIVE_FILL') {{
            window.__vpActiveFill = {{ folder: msg.folder, title: msg.title, startedAt: msg.startedAt }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'GET_ACTIVE_FILL') cb({{ ok: true, activeFill: window.__vpActiveFill }});
          else if (a === 'MARK_PUBLISHED') {{
            window.__vpActiveFill = null;
            cb({{ ok: true, item: {{ ...ITEM, status: 'published', listing_id: msg.listing_id || null }} }});
          }}
          else cb({{ ok: true }});
        }}, 5);
      }},
    }},
  }};
}})();
"""

    saved_active_fill: dict | None = None
    recorded_mark_published: list[dict] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context()
            page = ctx.new_page()

            def handle_route(route):
                url = route.request.url
                if url.startswith("https://www.vinted.it/items/new"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                elif url.startswith("https://www.vinted.it/items/999-test"):
                    route.fulfill(
                        status=200,
                        content_type="text/html; charset=utf-8",
                        body="<!doctype html><html><body><h1>Annuncio pubblicato</h1></body></html>",
                    )
                else:
                    route.abort()

            page.route("https://www.vinted.it/**", handle_route)
            page.goto("https://www.vinted.it/items/new", wait_until="domcontentloaded")
            page.add_script_tag(content=mock_chrome_script)
            page.add_script_tag(content=vinted_form_js)
            page.add_script_tag(content=content_vinted_js)

            # Wait for widget & approved item button inside Shadow DOM
            page.wait_for_function(
                """() => {
                    const h = document.getElementById('vp-vinted-host');
                    return h && h.shadowRoot && h.shadowRoot.querySelector('.vp-fill-btn');
                }""",
                timeout=5000,
            )

            # Click "Compila" inside Shadow DOM
            page.evaluate(
                """() => {
                    const btn = document.getElementById('vp-vinted-host').shadowRoot.querySelector('.vp-fill-btn');
                    btn.click();
                }"""
            )

            # Wait until autofill finishes and shows green confirmation banner
            page.wait_for_function(
                """() => {
                    const sr = document.getElementById('vp-vinted-host').shadowRoot;
                    const ok = sr.querySelector('.vp-banner.vp-ok');
                    return ok && ok.textContent.includes('Modulo compilato');
                }""",
                timeout=10000,
            )

            # Verify every field and attached photo; verify submit button was NOT clicked!
            snap = page.evaluate(
                """() => {
                    const inp = document.querySelector('[data-testid="add-photos-input"]');
                    return {
                        url: location.href,
                        fileCount: inp && inp.files ? inp.files.length : 0,
                        fileType: inp && inp.files && inp.files[0] ? inp.files[0].type : '',
                        title: document.querySelector('#title').value,
                        description: document.querySelector('#description').value,
                        category: document.querySelector('#category').value,
                        brand: document.querySelector('#brand').value,
                        size: document.querySelector('#size').value,
                        condition: document.querySelector('#condition').value,
                        color: document.querySelector('#color').value,
                        price: document.querySelector('[data-testid="price-input--input"]').value,
                        activeFill: window.__vpActiveFill,
                    };
                }"""
            )

            assert snap["url"].startswith("https://www.vinted.it/items/new"), "Extension must NEVER click Carica/submit!"
            assert snap["fileCount"] == 1
            assert snap["fileType"] == "image/jpeg"
            assert snap["title"] == "Formy Studio - Maglione Pugnale Snow Effect"
            assert "effetto neve" in snap["description"]
            assert snap["category"] == "Maglioni e pullover"
            assert snap["brand"] == "Formy Studio"
            assert snap["size"] == "M"
            assert snap["condition"] == "Ottime"
            assert snap["color"] == "Blu"
            assert snap["price"] == "45,50"
            assert snap["activeFill"] is not None
            assert snap["activeFill"]["folder"] == "test-formy"
            saved_active_fill = snap["activeFill"]

            # Simulate user manually clicking Vinted's "Carica" submit button -> lands on /items/999-test
            with page.expect_navigation(url="https://www.vinted.it/items/999-test", timeout=5000):
                page.click('[data-testid="upload-form-save-button"]')

            # Re-inject mocked chrome carrying persisted activeFill across navigation + content scripts
            post_mock = mock_chrome_script.replace(
                "window.__vpActiveFill = window.__vpActiveFill || null;",
                f"window.__vpActiveFill = {json.dumps(saved_active_fill, ensure_ascii=False)};",
            )
            page.add_script_tag(content=post_mock)
            page.add_script_tag(content=vinted_form_js)
            page.add_script_tag(content=content_vinted_js)

            page.wait_for_function(
                """() => window.__vpMessages.some(m => m && m.action === 'MARK_PUBLISHED')""",
                timeout=5000,
            )
            recorded_mark_published = page.evaluate(
                """() => window.__vpMessages.filter(m => m && m.action === 'MARK_PUBLISHED')"""
            )
            assert len(recorded_mark_published) == 1
            assert recorded_mark_published[0]["folder"] == "test-formy"
            assert "999-test" in recorded_mark_published[0]["listing_id"]

            # Confirmation card rendered inside Shadow DOM
            post_text = page.evaluate(
                """() => document.getElementById('vp-vinted-host').shadowRoot.textContent"""
            )
            assert "Pubblicato e salvato" in post_text
        finally:
            browser.close()
