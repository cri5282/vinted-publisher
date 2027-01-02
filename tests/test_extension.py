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
    assert manifest["version"] == "0.3.1"
    assert "storage" in manifest["permissions"]
    assert "tabs" in manifest["permissions"]
    assert "webRequest" in manifest["permissions"]
    assert "https://*.vinted.net/*" in manifest["host_permissions"]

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
  window.__vpLastPublished = window.__vpLastPublished || null;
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
        if (typeof window.__vpRecordMsg === 'function') {{
          try {{ window.__vpRecordMsg(msg); }} catch {{}}
        }}
        setTimeout(() => {{
          const a = msg && msg.action;
          if (a === 'GET_CONFIG') cb({{ ok: true, config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }} }});
          else if (a === 'FETCH_ITEMS') cb({{ ok: true, items: [ITEM] }});
          else if (a === 'FETCH_ITEM') cb({{ ok: true, item: ITEM }});
          else if (a === 'FETCH_PHOTO_BASE64') cb({{ ok: true, base64: SAMPLE_B64, contentType: 'image/jpeg' }});
          else if (a === 'SET_ACTIVE_FILL') {{
            window.__vpActiveFill = {{
              folder: msg.folder,
              title: msg.title,
              startedAt: msg.startedAt,
              submitClickedAt: null,
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'SET_SUBMIT_CLICKED') {{
            window.__vpActiveFill = {{
              ...(window.__vpActiveFill || {{ folder: msg.folder, title: msg.title, startedAt: Date.now() }}),
              submitClickedAt: msg.submitClickedAt || Date.now(),
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'GET_ACTIVE_FILL') cb({{ ok: true, activeFill: window.__vpActiveFill }});
          else if (a === 'GET_LAST_PUBLISHED') cb({{ ok: true, lastPublished: window.__vpLastPublished }});
          else if (a === 'CLEAR_ACTIVE_FILL') {{
            window.__vpActiveFill = null;
            cb({{ ok: true }});
          }}
          else if (a === 'MARK_PUBLISHED') {{
            window.__vpLastPublished = {{
              folder: msg.folder,
              title: (window.__vpActiveFill && window.__vpActiveFill.title) || msg.folder,
              listingUrl: msg.listing_id || '',
              publishedAt: Date.now(),
            }};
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
    all_messages: list[dict] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context()
            page = ctx.new_page()
            page.expose_function("__vpRecordMsg", lambda m: all_messages.append(m))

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

            # Passive submit observer must have recorded SET_SUBMIT_CLICKED
            submit_msgs = [m for m in all_messages if m and m.get("action") == "SET_SUBMIT_CLICKED"]
            assert len(submit_msgs) >= 1
            assert submit_msgs[0]["folder"] == "test-formy"
            saved_active_fill["submitClickedAt"] = submit_msgs[0]["submitClickedAt"]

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


def test_extension_member_wardrobe_redirect_and_error_retry():
    vinted_form_js = (EXT_DIR / "vinted_form.js").read_text(encoding="utf-8")
    content_vinted_js = (EXT_DIR / "content_vinted.js").read_text(encoding="utf-8")
    widget_css = (EXT_DIR / "widget.css").read_text(encoding="utf-8")
    sample_b64 = _make_sample_jpeg_b64()

    new_html = _build_unmounting_vinted_html(
        suggestions={"701": "Uomo > Abbigliamento > Maglioni e pullover"},
        search_db={},
        include_fashion_fields=True,
    ).replace(
        "https://www.vinted.it/items/999-test",
        "https://www.vinted.it/member/123456",
    )

    member_html = """<!doctype html><html><body>
      <h1>Il mio guardaroba</h1>
      <div class="feed-grid__item">
        <a href="/items/888777-formy-studio">Formy Studio - Maglione Pugnale Snow Effect</a>
      </div>
    </body></html>"""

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
            "category_path": ["Uomo", "Abbigliamento", "Maglioni e pullover"],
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

    def build_mock(initial_active=None, fail_mark_once=False):
        return f"""
(() => {{
  window.__VP_FAST_TIMINGS = true;
  window.__vpMessages = [];
  window.__vpActiveFill = {json.dumps(initial_active, ensure_ascii=False)};
  window.__vpLastPublished = null;
  let failRemaining = {1 if fail_mark_once else 0};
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
        if (typeof window.__vpRecordMsg === 'function') {{
          try {{ window.__vpRecordMsg(msg); }} catch {{}}
        }}
        setTimeout(() => {{
          const a = msg && msg.action;
          if (a === 'GET_CONFIG') cb({{ ok: true, config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }} }});
          else if (a === 'FETCH_ITEMS') cb({{ ok: true, items: [ITEM] }});
          else if (a === 'FETCH_ITEM') cb({{ ok: true, item: ITEM }});
          else if (a === 'FETCH_PHOTO_BASE64') cb({{ ok: true, base64: SAMPLE_B64, contentType: 'image/jpeg' }});
          else if (a === 'SET_ACTIVE_FILL') {{
            window.__vpActiveFill = {{
              folder: msg.folder,
              title: msg.title,
              startedAt: msg.startedAt,
              submitClickedAt: null,
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'SET_SUBMIT_CLICKED') {{
            window.__vpActiveFill = {{
              ...(window.__vpActiveFill || {{ folder: msg.folder, title: msg.title, startedAt: Date.now() }}),
              submitClickedAt: msg.submitClickedAt || Date.now(),
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'GET_ACTIVE_FILL') cb({{ ok: true, activeFill: window.__vpActiveFill }});
          else if (a === 'GET_LAST_PUBLISHED') cb({{ ok: true, lastPublished: window.__vpLastPublished }});
          else if (a === 'MARK_PUBLISHED') {{
            if (failRemaining > 0) {{
              failRemaining -= 1;
              cb({{ ok: false, error: 'Server temporaneamente non disponibile' }});
              return;
            }}
            window.__vpLastPublished = {{
              folder: msg.folder,
              title: (window.__vpActiveFill && window.__vpActiveFill.title) || msg.folder,
              listingUrl: msg.listing_id || '',
              publishedAt: Date.now(),
            }};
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

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # Subcase A: /items/new -> /member/123456 wardrobe redirect auto-matches listing URL and marks published
            ctx_a = browser.new_context()
            page_a = ctx_a.new_page()
            msgs_a: list[dict] = []
            page_a.expose_function("__vpRecordMsg", lambda m: msgs_a.append(m))

            def route_a(route):
                url = route.request.url
                if url.startswith("https://www.vinted.it/items/new"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=new_html)
                elif url.startswith("https://www.vinted.it/member/123456"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=member_html)
                else:
                    route.abort()

            page_a.route("https://www.vinted.it/**", route_a)
            page_a.goto("https://www.vinted.it/items/new", wait_until="domcontentloaded")
            page_a.add_script_tag(content=build_mock())
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)

            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-fill-btn')",
                timeout=5000,
            )
            page_a.evaluate(
                "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('.vp-fill-btn').click()"
            )
            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-banner.vp-ok')?.textContent?.includes('Modulo compilato')",
                timeout=10000,
            )
            active_a = page_a.evaluate("() => window.__vpActiveFill")

            with page_a.expect_navigation(url="https://www.vinted.it/member/123456", timeout=5000):
                page_a.click('[data-testid="upload-form-save-button"]')

            submit_a = [m for m in msgs_a if m and m.get("action") == "SET_SUBMIT_CLICKED"]
            assert len(submit_a) >= 1
            active_a["submitClickedAt"] = submit_a[0]["submitClickedAt"]

            page_a.add_script_tag(content=build_mock(initial_active=active_a))
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)

            page_a.wait_for_function(
                "() => window.__vpMessages.some(m => m && m.action === 'MARK_PUBLISHED')",
                timeout=5000,
            )
            pub_a = page_a.evaluate("() => window.__vpMessages.filter(m => m && m.action === 'MARK_PUBLISHED')")
            assert len(pub_a) == 1
            assert pub_a[0]["folder"] == "test-formy"
            assert pub_a[0]["listing_id"] == "https://www.vinted.it/items/888777-formy-studio"
            text_a = page_a.evaluate("() => document.getElementById('vp-vinted-host').shadowRoot.textContent")
            assert "Pubblicato e salvato" in text_a
            ctx_a.close()

            # Subcase B: MARK_PUBLISHED failure surfaces visible retry card; clicking Riprova succeeds
            ctx_b = browser.new_context()
            page_b = ctx_b.new_page()

            def route_b(route):
                if route.request.url.startswith("https://www.vinted.it/items/999-err"):
                    route.fulfill(
                        status=200,
                        content_type="text/html; charset=utf-8",
                        body="<!doctype html><html><body><h1>Annuncio</h1></body></html>",
                    )
                else:
                    route.abort()

            page_b.route("https://www.vinted.it/**", route_b)
            page_b.goto("https://www.vinted.it/items/999-err", wait_until="domcontentloaded")
            import time

            now_ms = int(time.time() * 1000)
            active_b = {
                "folder": "test-formy",
                "title": "Formy Studio - Maglione Pugnale Snow Effect",
                "startedAt": now_ms - 5000,
                "submitClickedAt": now_ms - 1000,
            }
            page_b.add_script_tag(content=build_mock(initial_active=active_b, fail_mark_once=True))
            page_b.add_script_tag(content=vinted_form_js)
            page_b.add_script_tag(content=content_vinted_js)

            page_b.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('#vp-retry-pub')",
                timeout=5000,
            )
            err_text = page_b.evaluate("() => document.getElementById('vp-vinted-host').shadowRoot.textContent")
            assert "Server temporaneamente non disponibile" in err_text
            assert "Riprova" in err_text

            page_b.evaluate(
                "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('#vp-retry-pub').click()"
            )
            page_b.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-banner.vp-ok')?.textContent?.includes('Pubblicato e salvato')",
                timeout=5000,
            )
            ctx_b.close()
        finally:
            browser.close()


def test_extension_republish_single_and_wardrobe_style_sync():
    vinted_form_js = (EXT_DIR / "vinted_form.js").read_text(encoding="utf-8")
    content_vinted_js = (EXT_DIR / "content_vinted.js").read_text(encoding="utf-8")
    widget_css = (EXT_DIR / "widget.css").read_text(encoding="utf-8")
    sample_b64 = _make_sample_jpeg_b64()

    other_item_html = """<!doctype html><html><body>
      <main>
        <h1>Giacca di un altro utente</h1>
        <button type="button">Acquista</button>
      </main>
    </body></html>"""

    own_item_html = """<!doctype html><html><head>
      <script type="application/ld+json">
      {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": "Tommy Jeans - Maglione Blu",
        "description": "Ottimo maglione in cotone.",
        "offers": { "@type": "Offer", "price": "32.00", "priceCurrency": "EUR" }
      }
      </script>
    </head><body>
      <main>
        <h1>Tommy Jeans - Maglione Blu</h1>
        <a href="/items/555/edit">Modifica</a>
        <a href="/catalog/701-maglioni?referrer=item-crumbs">Maglioni e pullover</a>
        <a href="/brand/3-tommy-jeans">Tommy Jeans</a>
        <div data-testid="item-attributes-size">Taglia\nM</div>
        <div data-testid="item-attributes-status">Condizioni\nOttime</div>
        <div data-testid="item-attributes-color">Colore\nBlu</div>
        <img data-testid="item-photo-1" src="https://images1.vinted.net/t/photo1.jpg" alt="Foto 1">
      </main>
    </body></html>"""

    new_html = _build_unmounting_vinted_html(
        suggestions={"701": "Uomo > Abbigliamento > Maglioni e pullover"},
        search_db={},
        include_fashion_fields=True,
    )

    member_html = """<!doctype html><html><body>
      <header><a href="/settings/profile">Modifica profilo</a></header>
      <main>
        <h1>Il mio guardaroba</h1>
        <div class="feed-grid__item">
          <a href="/items/101-polo">Polo Bianca</a>
          <span>18,00 €</span>
        </div>
        <div class="feed-grid__item">
          <a href="/items/102-giacca">Giacca Blu</a>
          <span>45,00 €</span>
        </div>
        <div class="feed-grid__item">
          <span>Venduto</span>
          <a href="/items/103-venduto">Vecchia maglia</a>
          <span>12,00 €</span>
        </div>
      </main>
    </body></html>"""

    item_101_html = """<!doctype html><html><head>
      <script type="application/ld+json">
      {
        "@type": "Product",
        "name": "Conte Of Florence - Polo Bianca",
        "description": "Polo estiva in cotone.",
        "offers": { "price": "18.00" }
      }
      </script>
    </head><body>
      <a href="/brand/10-conte">Conte Of Florence</a>
      <div data-testid="item-attributes-size">Taglia\nL</div>
    </body></html>"""

    item_102_html = """<!doctype html><html><head>
      <script type="application/ld+json">
      {
        "@type": "Product",
        "name": "Carhartt - Giacca Blu",
        "description": "Giacca pesante ottime condizioni.",
        "offers": { "price": "45.00" }
      }
      </script>
    </head><body>
      <a href="/brand/20-carhartt">Carhartt</a>
      <div data-testid="item-attributes-size">Taglia\nM</div>
    </body></html>"""

    def build_mock(initial_republish=None):
        return f"""
(() => {{
  window.__VP_FAST_TIMINGS = true;
  window.__vpMessages = [];
  window.__vpRepublish = {json.dumps(initial_republish, ensure_ascii=False)};
  const SAMPLE_B64 = {json.dumps(sample_b64)};
  const WIDGET_CSS = {json.dumps(widget_css)};

  window.chrome = {{
    runtime: {{
      lastError: null,
      getURL: (p) => (p === 'widget.css' ? 'data:text/css;base64,' + btoa(unescape(encodeURIComponent(WIDGET_CSS))) : p),
      onMessage: {{ addListener: () => {{}} }},
      sendMessage: (msg, cb) => {{
        window.__vpMessages.push(msg);
        if (typeof window.__vpRecordMsg === 'function') {{
          try {{ window.__vpRecordMsg(msg); }} catch {{}}
        }}
        setTimeout(() => {{
          const a = msg && msg.action;
          if (a === 'GET_CONFIG') cb({{ ok: true, config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }} }});
          else if (a === 'FETCH_ITEMS') cb({{ ok: true, items: [] }});
          else if (a === 'GET_ACTIVE_FILL') cb({{ ok: true, activeFill: null }});
          else if (a === 'GET_LAST_PUBLISHED') cb({{ ok: true, lastPublished: null }});
          else if (a === 'GET_REPUBLISH_STATE') cb({{ ok: true, republish: window.__vpRepublish }});
          else if (a === 'START_REPUBLISH_QUEUE') {{
            window.__vpRepublish = {{
              items: msg.items || [],
              currentIndex: 0,
              stage: (msg.items || []).length ? 'scraping' : 'done',
              activeDraft: null,
              completed: [],
              startedAt: Date.now(),
            }};
            cb({{ ok: true, republish: window.__vpRepublish }});
          }}
          else if (a === 'START_REPUBLISH_DRAFT') {{
            const prev = msg.preserveQueue ? window.__vpRepublish : null;
            window.__vpRepublish = {{
              items: prev && Array.isArray(prev.items) ? prev.items : [],
              currentIndex: prev && typeof prev.currentIndex === 'number' ? prev.currentIndex : 0,
              completed: prev && Array.isArray(prev.completed) ? prev.completed : [],
              stage: 'filling',
              activeDraft: {{ ...(msg.draft || {{}}), startedAt: Date.now(), submitClickedAt: null }},
              startedAt: Date.now(),
            }};
            cb({{ ok: true, republish: window.__vpRepublish }});
          }}
          else if (a === 'SET_REPUBLISH_SUBMIT_CLICKED') {{
            if (window.__vpRepublish && window.__vpRepublish.activeDraft) {{
              window.__vpRepublish.activeDraft.submitClickedAt = msg.submitClickedAt || Date.now();
            }}
            cb({{ ok: true, republish: window.__vpRepublish }});
          }}
          else if (a === 'MARK_REPUBLISH_RECREATED') {{
            if (window.__vpRepublish && window.__vpRepublish.activeDraft) {{
              window.__vpRepublish.stage = 'awaiting_delete';
              window.__vpRepublish.activeDraft.newListingUrl = msg.newListingUrl || '';
            }}
            cb({{ ok: true, republish: window.__vpRepublish }});
          }}
          else if (a === 'COMPLETE_REPUBLISH_ITEM') {{
            window.__vpRepublish = null;
            cb({{ ok: true, nextItem: null, republish: null }});
          }}
          else if (a === 'CLEAR_REPUBLISH_STATE') {{
            window.__vpRepublish = null;
            cb({{ ok: true }});
          }}
          else if (a === 'FETCH_EXTERNAL_IMAGE_BASE64') {{
            cb({{ ok: true, base64: SAMPLE_B64, contentType: 'image/jpeg' }});
          }}
          else if (a === 'SET_PROFILE_URL') cb({{ ok: true, url: msg.url }});
          else if (a === 'SAVE_STYLE') {{
            const count = Array.isArray(msg.listings) ? msg.listings.length : 0;
            cb({{ ok: true, saved: count }});
          }}
          else cb({{ ok: true }});
        }}, 5);
      }},
    }},
  }};
}})();
"""

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # --- Subcase A: single-item republish (owner-only + exact IDs + human-in-the-loop) ---
            ctx_a = browser.new_context()
            page_a = ctx_a.new_page()
            msgs_a: list[dict] = []
            page_a.expose_function("__vpRecordMsg", lambda m: msgs_a.append(m))

            def route_a(route):
                url = route.request.url
                if url.startswith("https://www.vinted.it/items/111-other"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=other_item_html)
                elif url.startswith("https://www.vinted.it/items/555-tommy"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=own_item_html)
                elif url.startswith("https://www.vinted.it/items/new"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=new_html)
                elif url.startswith("https://www.vinted.it/items/999-test"):
                    route.fulfill(
                        status=200,
                        content_type="text/html; charset=utf-8",
                        body="<!doctype html><html><body><h1>Nuovo annuncio</h1></body></html>",
                    )
                else:
                    route.abort()

            page_a.route("https://www.vinted.it/**", route_a)
            page_a.route("https://images1.vinted.net/**", lambda r: r.abort())

            # 1. Non-owner item page must keep extension hidden
            page_a.goto("https://www.vinted.it/items/111-other", wait_until="domcontentloaded")
            page_a.add_script_tag(content=build_mock())
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)
            page_a.wait_for_timeout(250)
            non_owner_state = page_a.evaluate(
                """() => {
                    const h = document.getElementById('vp-vinted-host');
                    if (!h) return { visible: false, hasBtn: false };
                    return {
                        visible: h.style.display !== 'none',
                        hasBtn: Boolean(h.shadowRoot && h.shadowRoot.querySelector('#vp-repub-this')),
                    };
                }"""
            )
            assert not non_owner_state["visible"] and not non_owner_state["hasBtn"]

            # 2. Own item page shows "Ripubblica questo annuncio" and scrapes exact IDs
            page_a.goto("https://www.vinted.it/items/555-tommy", wait_until="domcontentloaded")
            page_a.add_script_tag(content=build_mock())
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)
            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('#vp-repub-this')",
                timeout=5000,
            )

            with page_a.expect_navigation(url="https://www.vinted.it/items/new#vp_republish=1", timeout=5000):
                page_a.evaluate(
                    "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('#vp-repub-this').click()"
                )

            start_msgs = [m for m in msgs_a if m and m.get("action") == "START_REPUBLISH_DRAFT"]
            assert len(start_msgs) == 1
            draft = start_msgs[0]["draft"]
            assert draft["sourceItemId"] == "555"
            assert draft["catalogId"] == "701"
            assert draft["brandId"] == "3"
            assert draft["price"] == 32.0
            import time

            saved_rep = {
                "items": [],
                "currentIndex": 0,
                "completed": [],
                "stage": "filling",
                "activeDraft": {**draft, "startedAt": int(time.time() * 1000), "submitClickedAt": None},
                "startedAt": int(time.time() * 1000),
            }

            # 3. Re-inject on /items/new#vp_republish=1 -> fills form without auto-clicking Carica
            page_a.add_script_tag(content=build_mock(initial_republish=saved_rep))
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)
            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-banner.vp-ok')?.textContent?.includes('Ripubblicazione pronta')",
                timeout=10000,
            )

            snap = page_a.evaluate(
                """() => {
                    const inp = document.querySelector('[data-testid="add-photos-input"]');
                    return {
                        url: location.href,
                        fileCount: inp && inp.files ? inp.files.length : 0,
                        title: document.querySelector('#title').value,
                        category: document.querySelector('#category').value,
                        brand: document.querySelector('#brand').value,
                        size: document.querySelector('#size').value,
                        condition: document.querySelector('#condition').value,
                        color: document.querySelector('#color').value,
                        price: document.querySelector('[data-testid="price-input--input"]').value,
                        rep: window.__vpRepublish,
                    };
                }"""
            )
            assert snap["url"].startswith("https://www.vinted.it/items/new")
            assert snap["fileCount"] == 1
            assert snap["title"] == "Tommy Jeans - Maglione Blu"
            assert snap["category"] == "Maglioni e pullover"
            assert snap["brand"] == "Tommy Jeans"
            assert snap["size"] == "M"
            assert snap["condition"] == "Ottime"
            assert snap["color"] == "Blu"
            assert snap["price"] == "32,00"
            ext_img_msgs = [m for m in msgs_a if m and m.get("action") == "FETCH_EXTERNAL_IMAGE_BASE64"]
            assert any(m.get("url") == "https://images1.vinted.net/t/photo1.jpg" for m in ext_img_msgs)
            saved_rep = snap["rep"]

            # 4. User clicks Carica manually -> lands on /items/999-test -> shows link to delete old listing
            with page_a.expect_navigation(url="https://www.vinted.it/items/999-test", timeout=5000):
                page_a.click('[data-testid="upload-form-save-button"]')

            sub_msgs = [m for m in msgs_a if m and m.get("action") == "SET_REPUBLISH_SUBMIT_CLICKED"]
            assert len(sub_msgs) >= 1
            saved_rep["activeDraft"]["submitClickedAt"] = sub_msgs[0]["submitClickedAt"]

            page_a.add_script_tag(content=build_mock(initial_republish=saved_rep))
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)
            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('#vp-open-old')",
                timeout=5000,
            )
            old_link = page_a.evaluate(
                """() => {
                    const a = document.getElementById('vp-vinted-host').shadowRoot.querySelector('#vp-open-old');
                    return { text: a.textContent.trim(), href: a.getAttribute('href') };
                }"""
            )
            assert "Apri vecchio annuncio per eliminarlo" in old_link["text"]
            assert old_link["href"].endswith("/items/555-tommy#vp_delete_old=1")
            recreated_msgs = [m for m in msgs_a if m and m.get("action") == "MARK_REPUBLISH_RECREATED"]
            assert len(recreated_msgs) == 1
            ctx_a.close()

            # --- Subcase B: own wardrobe /member/123456#vp_action=style ---
            ctx_b = browser.new_context()
            page_b = ctx_b.new_page()
            msgs_b: list[dict] = []
            page_b.expose_function("__vpRecordMsg", lambda m: msgs_b.append(m))

            def route_b(route):
                url = route.request.url
                if url.startswith("https://www.vinted.it/member/123456"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=member_html)
                elif url.startswith("https://www.vinted.it/items/101-polo"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=item_101_html)
                elif url.startswith("https://www.vinted.it/items/102-giacca"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=item_102_html)
                else:
                    route.abort()

            page_b.route("https://www.vinted.it/**", route_b)
            page_b.goto("https://www.vinted.it/member/123456#vp_action=style", wait_until="domcontentloaded")
            page_b.add_script_tag(content=build_mock())
            page_b.add_script_tag(content=vinted_form_js)
            page_b.add_script_tag(content=content_vinted_js)

            page_b.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('#vp-sync-style')",
                timeout=5000,
            )
            profile_msgs = [m for m in msgs_b if m and m.get("action") == "SET_PROFILE_URL"]
            assert any(m.get("url") == "https://www.vinted.it/member/123456" for m in profile_msgs)

            page_b.evaluate(
                "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('#vp-sync-style').click()"
            )
            page_b.wait_for_function(
                "() => window.__vpMessages.some(m => m && m.action === 'SAVE_STYLE')",
                timeout=10000,
            )
            save_msgs = [m for m in msgs_b if m and m.get("action") == "SAVE_STYLE"]
            assert len(save_msgs) == 1
            sent_listings = save_msgs[0]["listings"]
            assert len(sent_listings) == 2
            titles = [x["title"] for x in sent_listings]
            assert "Conte Of Florence - Polo Bianca" in titles
            assert "Carhartt - Giacca Blu" in titles
            assert all("Vecchia maglia" not in t for t in titles)
            page_b.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.textContent?.includes('Salvati 2 esempi di stile su Oracle!')",
                timeout=5000,
            )
            ctx_b.close()
        finally:
            browser.close()


def test_extension_background_webrequest_and_tab_auto_publish():
    bg_path = EXT_DIR / "background.js"
    script = f"""
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');

const code = fs.readFileSync({json.dumps(str(bg_path))}, 'utf8');

const store = {{
  vp_config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }},
}};
let onMsg = null;
let onWebReq = null;
let onTabUpdated = null;
const fetchCalls = [];
const tabMsgs = [];

const chrome = {{
  storage: {{
    local: {{
      get: async (k) => ({{ [k]: store[k] }}),
      set: async (obj) => {{ Object.assign(store, obj); }},
      remove: async (k) => {{ delete store[k]; }},
    }},
  }},
  runtime: {{
    onMessage: {{ addListener: (fn) => {{ onMsg = fn; }} }},
  }},
  tabs: {{
    query: async (q) => (q && q.url ? [{{ id: 99 }}] : []),
    sendMessage: async (tabId, msg) => {{ tabMsgs.push({{ tabId, msg }}); }},
    create: async () => ({{}}),
    onUpdated: {{ addListener: (fn) => {{ onTabUpdated = fn; }} }},
  }},
  webRequest: {{
    onCompleted: {{ addListener: (fn) => {{ onWebReq = fn; }} }},
  }},
}};

const sandbox = {{
  chrome,
  URL,
  Headers,
  Date,
  Set,
  Array,
  String,
  Number,
  Boolean,
  Object,
  RegExp,
  JSON,
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
  fetch: async (url, init = {{}}) => {{
    fetchCalls.push({{ url: String(url), method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null }});
    return {{
      ok: true,
      status: 200,
      headers: new Headers({{ 'content-type': 'application/json' }}),
      json: async () => ({{ folder: 'test-formy', status: 'published', listing_data: {{ title: 'Formy Studio - Maglione' }} }}),
    }};
  }},
  setTimeout,
  clearTimeout,
}};

vm.runInNewContext(code, sandbox, {{ filename: 'background.js' }});

function callMsg(msg, tabId = 7) {{
  return new Promise((resolve) => onMsg(msg, {{ tab: {{ id: tabId }} }}, resolve));
}}
const flush = () => new Promise((r) => setTimeout(r, 40));

(async () => {{
  assert.ok(onWebReq && onTabUpdated && onMsg, 'Listeners must register');

  // Seed active fill on tab 7
  await callMsg({{ action: 'SET_ACTIVE_FILL', folder: 'test-formy', title: 'Formy Studio - Maglione', startedAt: Date.now() }}, 7);

  // 1. Draft save (200) and failed POST (422) must NOT trigger PATCH
  onWebReq({{ method: 'POST', statusCode: 200, tabId: 7, url: 'https://www.vinted.it/api/v2/item_upload/drafts' }});
  onWebReq({{ method: 'POST', statusCode: 422, tabId: 7, url: 'https://www.vinted.it/api/v2/item_upload/items' }});
  await flush();
  assert.strictEqual(fetchCalls.length, 0, 'Draft or 422 POST must not mark published');

  // 2. Successful item creation POST (201) triggers PATCH immediately + notifies PWA & Vinted tab
  onWebReq({{ method: 'POST', statusCode: 201, tabId: 7, url: 'https://www.vinted.it/api/v2/item_upload/items' }});
  await flush();
  assert.strictEqual(fetchCalls.length, 1);
  assert.strictEqual(fetchCalls[0].method, 'PATCH');
  assert.ok(fetchCalls[0].url.endsWith('/api/items/test-formy'));
  assert.deepStrictEqual(fetchCalls[0].body, {{ status: 'published' }});
  assert.strictEqual(store.vp_active_fill, undefined, 'vp_active_fill must be cleared');
  assert.ok(tabMsgs.some((m) => m.tabId === 99 && m.msg.action === 'ITEMS_CHANGED' && m.msg.folder === 'test-formy'));
  assert.ok(tabMsgs.some((m) => m.tabId === 7 && m.msg.action === 'AUTO_PUBLISHED_NOTICE' && m.msg.folder === 'test-formy'));

  // 3. Subsequent redirect to /items/987654-slug enriches listing_id
  onTabUpdated(7, {{ url: 'https://www.vinted.it/items/987654-slug' }});
  await flush();
  assert.strictEqual(fetchCalls.length, 2);
  assert.deepStrictEqual(fetchCalls[1].body, {{
    status: 'published',
    listing_id: 'https://www.vinted.it/items/987654-slug',
  }});

  // 4. Fallback: without webRequest, SET_SUBMIT_CLICKED + redirect to /member/123456 marks published
  await callMsg({{ action: 'SET_ACTIVE_FILL', folder: 'polo-blu', title: 'Polo Blu', startedAt: Date.now() }}, 12);
  await callMsg({{ action: 'SET_SUBMIT_CLICKED', folder: 'polo-blu', title: 'Polo Blu Modificato', submitClickedAt: Date.now() }}, 12);
  assert.strictEqual(store.vp_active_fill.title, 'Polo Blu Modificato');
  onTabUpdated(12, {{ url: 'https://www.vinted.it/member/123456' }});
  await flush();
  assert.strictEqual(fetchCalls.length, 3);
  assert.ok(fetchCalls[2].url.endsWith('/api/items/polo-blu'));
  assert.deepStrictEqual(fetchCalls[2].body, {{ status: 'published' }});
  assert.strictEqual(store.vp_active_fill, undefined);

  console.log('BG_OK');
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Node bg test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
    assert "BG_OK" in proc.stdout


def test_extension_auto_publish_italian_button_and_manual_title_match():
    import time

    vinted_form_js = (EXT_DIR / "vinted_form.js").read_text(encoding="utf-8")
    content_vinted_js = (EXT_DIR / "content_vinted.js").read_text(encoding="utf-8")
    widget_css = (EXT_DIR / "widget.css").read_text(encoding="utf-8")
    sample_b64 = _make_sample_jpeg_b64()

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
            "category_path": ["Uomo", "Abbigliamento", "Maglioni e pullover"],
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

    # Custom Vinted page with type="button" and Italian label "Carica articolo" (no upload-form-save-button)
    italian_btn_html = _build_unmounting_vinted_html(
        suggestions={"701": "Uomo > Abbigliamento > Maglioni e pullover"},
        search_db={},
        include_fashion_fields=True,
    ).replace(
        '<button data-testid="upload-form-save-button">Carica</button>',
        '<button type="button" id="custom-it-upload">Carica articolo</button>',
    ).replace(
        "$('[data-testid=\"upload-form-save-button\"]').onclick = () => {",
        "$('#custom-it-upload').onclick = () => {",
    ).replace(
        "https://www.vinted.it/items/999-test",
        "https://www.vinted.it/member/general/items",
    )

    member_general_html = """<!doctype html><html><body>
      <h1>I tuoi annunci</h1>
      <div class="feed-grid__item">
        <a href="/items/777111-formy-snow">Formy Studio - Maglione Snow Edizione</a>
      </div>
    </body></html>"""

    member_123_html = """<!doctype html><html><body>
      <h1>Il mio guardaroba</h1>
      <div class="feed-grid__item">
        <a href="/items/666222-formy-web">Formy Studio - Maglione Pugnale Snow Effect</a>
      </div>
    </body></html>"""

    def build_mock(initial_active=None, initial_last_pub=None):
        return f"""
(() => {{
  window.__VP_FAST_TIMINGS = true;
  window.__vpMessages = [];
  window.__vpActiveFill = {json.dumps(initial_active, ensure_ascii=False)};
  window.__vpLastPublished = {json.dumps(initial_last_pub, ensure_ascii=False)};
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
        if (typeof window.__vpRecordMsg === 'function') {{
          try {{ window.__vpRecordMsg(msg); }} catch {{}}
        }}
        setTimeout(() => {{
          const a = msg && msg.action;
          if (a === 'GET_CONFIG') cb({{ ok: true, config: {{ baseUrl: 'https://oracle.example.ts.net', token: 'tok' }} }});
          else if (a === 'FETCH_ITEMS') cb({{ ok: true, items: [ITEM] }});
          else if (a === 'FETCH_ITEM') cb({{ ok: true, item: ITEM }});
          else if (a === 'FETCH_PHOTO_BASE64') cb({{ ok: true, base64: SAMPLE_B64, contentType: 'image/jpeg' }});
          else if (a === 'GET_REPUBLISH_STATE') cb({{ ok: true, republish: null }});
          else if (a === 'SET_ACTIVE_FILL') {{
            window.__vpActiveFill = {{
              folder: msg.folder,
              title: msg.title,
              startedAt: msg.startedAt,
              submitClickedAt: null,
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'SET_SUBMIT_CLICKED') {{
            window.__vpActiveFill = {{
              ...(window.__vpActiveFill || {{ folder: msg.folder, title: msg.title, startedAt: Date.now() }}),
              title: String(msg.title || '').trim() || (window.__vpActiveFill && window.__vpActiveFill.title) || msg.folder,
              submitClickedAt: msg.submitClickedAt || Date.now(),
            }};
            cb({{ ok: true, activeFill: window.__vpActiveFill }});
          }}
          else if (a === 'GET_ACTIVE_FILL') cb({{ ok: true, activeFill: window.__vpActiveFill }});
          else if (a === 'GET_LAST_PUBLISHED') cb({{ ok: true, lastPublished: window.__vpLastPublished }});
          else if (a === 'ATTACH_LISTING_URL') {{
            if (window.__vpLastPublished) window.__vpLastPublished.listingUrl = msg.listing_id || '';
            cb({{ ok: true, listingUrl: msg.listing_id || '' }});
          }}
          else if (a === 'MARK_PUBLISHED') {{
            window.__vpLastPublished = {{
              folder: msg.folder,
              title: (window.__vpActiveFill && window.__vpActiveFill.title) || msg.folder,
              listingUrl: msg.listing_id || '',
              publishedAt: Date.now(),
            }};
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

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # --- Subcase A: Italian "Carica articolo" button + edited #title + /member/general/items ---
            ctx_a = browser.new_context()
            page_a = ctx_a.new_page()
            msgs_a: list[dict] = []
            page_a.expose_function("__vpRecordMsg", lambda m: msgs_a.append(m))

            def route_a(route):
                url = route.request.url
                if url.startswith("https://www.vinted.it/items/new"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=italian_btn_html)
                elif url.startswith("https://www.vinted.it/member/general/items"):
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=member_general_html)
                else:
                    route.abort()

            page_a.route("https://www.vinted.it/**", route_a)
            page_a.goto("https://www.vinted.it/items/new", wait_until="domcontentloaded")
            page_a.add_script_tag(content=build_mock())
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)

            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-fill-btn')",
                timeout=5000,
            )
            page_a.evaluate(
                "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('.vp-fill-btn').click()"
            )
            page_a.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-banner.vp-ok')?.textContent?.includes('in automatico')",
                timeout=10000,
            )
            # Manual link should be discreet secondary link (not green button)
            mark_link_cls = page_a.evaluate(
                "() => document.getElementById('vp-vinted-host').shadowRoot.querySelector('#vp-mark-pub')?.className"
            )
            assert mark_link_cls == "vp-link-btn"

            # User edits #title before clicking "Carica articolo"
            page_a.fill("#title", "Formy Studio - Maglione Snow Edizione")
            active_a = page_a.evaluate("() => window.__vpActiveFill")
            with page_a.expect_navigation(url="https://www.vinted.it/member/general/items", timeout=5000):
                page_a.click("#custom-it-upload")

            sub_a = [m for m in msgs_a if m and m.get("action") == "SET_SUBMIT_CLICKED"]
            assert len(sub_a) >= 1
            assert sub_a[-1]["title"] == "Formy Studio - Maglione Snow Edizione"
            active_a["title"] = sub_a[-1]["title"]
            active_a["submitClickedAt"] = sub_a[-1]["submitClickedAt"]

            page_a.add_script_tag(content=build_mock(initial_active=active_a))
            page_a.add_script_tag(content=vinted_form_js)
            page_a.add_script_tag(content=content_vinted_js)
            page_a.wait_for_function(
                "() => window.__vpMessages.some(m => m && m.action === 'MARK_PUBLISHED')",
                timeout=5000,
            )
            pub_a = page_a.evaluate("() => window.__vpMessages.filter(m => m && m.action === 'MARK_PUBLISHED')")
            assert len(pub_a) == 1
            assert pub_a[0]["folder"] == "test-formy"
            assert pub_a[0]["listing_id"] == "https://www.vinted.it/items/777111-formy-snow"
            ctx_a.close()

            # --- Subcase B: lastPublished already set by webRequest without listingUrl -> enrich on /member/123456 ---
            ctx_b = browser.new_context()
            page_b = ctx_b.new_page()
            page_b.route(
                "https://www.vinted.it/member/123456",
                lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=member_123_html),
            )
            page_b.goto("https://www.vinted.it/member/123456", wait_until="domcontentloaded")
            lp_b = {
                "folder": "test-formy",
                "title": "Formy Studio - Maglione Pugnale Snow Effect",
                "listingUrl": "",
                "publishedAt": int(time.time() * 1000) - 2000,
            }
            page_b.add_script_tag(content=build_mock(initial_last_pub=lp_b))
            page_b.add_script_tag(content=vinted_form_js)
            page_b.add_script_tag(content=content_vinted_js)
            page_b.wait_for_function(
                "() => window.__vpMessages.some(m => m && m.action === 'ATTACH_LISTING_URL')",
                timeout=5000,
            )
            att = page_b.evaluate("() => window.__vpMessages.filter(m => m && m.action === 'ATTACH_LISTING_URL')")
            assert att[0]["folder"] == "test-formy"
            assert att[0]["listing_id"] == "https://www.vinted.it/items/666222-formy-web"
            text_b = page_b.evaluate("() => document.getElementById('vp-vinted-host').shadowRoot.textContent")
            assert "Pubblicato e salvato" in text_b
            ctx_b.close()

            # --- Subcase C: manual publish WITHOUT clicking "Compila" matches Guardaroba item by exact title ---
            ctx_c = browser.new_context()
            page_c = ctx_c.new_page()
            msgs_c: list[dict] = []
            page_c.expose_function("__vpRecordMsg", lambda m: msgs_c.append(m))
            manual_html = """<!doctype html><html><body><main>
              <input id="title">
              <button type="button" data-testid="upload-form-save-button">Carica</button>
            </main></body></html>"""
            page_c.route(
                "https://www.vinted.it/items/new",
                lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=manual_html),
            )
            page_c.goto("https://www.vinted.it/items/new", wait_until="domcontentloaded")
            page_c.add_script_tag(content=build_mock())
            page_c.add_script_tag(content=vinted_form_js)
            page_c.add_script_tag(content=content_vinted_js)
            page_c.wait_for_function(
                "() => document.getElementById('vp-vinted-host')?.shadowRoot?.querySelector('.vp-fill-btn')",
                timeout=5000,
            )
            page_c.fill("#title", "Formy Studio - Maglione Pugnale Snow Effect")
            page_c.click('[data-testid="upload-form-save-button"]')
            page_c.wait_for_function(
                "() => window.__vpMessages.some(m => m && m.action === 'SET_ACTIVE_FILL') && window.__vpMessages.some(m => m && m.action === 'SET_SUBMIT_CLICKED')",
                timeout=5000,
            )
            active_c = page_c.evaluate("() => window.__vpActiveFill")
            assert active_c["folder"] == "test-formy"
            assert active_c["submitClickedAt"] is not None
            ctx_c.close()
        finally:
            browser.close()


