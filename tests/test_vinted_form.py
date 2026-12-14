from pathlib import Path

from vinted_publisher.vinted_form import (
    category_queries,
    clean_size,
    condition_pattern,
    preflight_errors,
    resolve_colors,
    resolve_options,
    score_category,
    size_candidates,
)

PALETTE = ["Nero", "Bianco", "Grigio", "Blu", "Azzurro", "Blu marino", "Beige", "Panna", "Bordeaux", "Rosso", "Multicolore"]


def test_condition_mapping():
    assert condition_pattern("Ottime condizioni").match("Ottime")
    assert condition_pattern("Nuovo con cartellino").match("Nuovo con cartellino")
    assert condition_pattern("Nuovo senza cartellino").match("Nuovo senza cartellino")
    assert not condition_pattern("Nuovo senza cartellino").match("Nuovo con cartellino")
    assert condition_pattern("Buone condizioni").match("Buone")
    assert condition_pattern("Discrete condizioni").match("Discrete")
    assert condition_pattern("") is None


def test_colors():
    assert resolve_colors("celeste", PALETTE) == ["Azzurro"]
    assert resolve_colors("Blu navy e bianco", PALETTE) == ["Blu marino", "Bianco"]
    assert resolve_colors("crema", PALETTE) == ["Panna"]
    assert resolve_colors("bordò", PALETTE) == ["Bordeaux"]
    assert resolve_colors("NERO", PALETTE) == ["Nero"]
    assert resolve_colors("verde petrolio scuro", ["Nero"]) == []


def test_materials():
    assert resolve_options("100% cotone", ["Cotone", "Lana", "Poliestere"]) == ["Cotone"]
    assert resolve_options("cotone, poliestere", ["Cotone", "Lana", "Poliestere"]) == ["Cotone", "Poliestere"]


def test_sizes():
    assert clean_size("Taglia L") == "L"
    assert size_candidates("M / IT 42 / EU 38")[:2] == ["M / IT 42 / EU 38", "M"]
    assert "43" in size_candidates("EU 43")
    assert size_candidates("") == []


def test_category_scoring_prefers_gender_and_leaf():
    path = ["Uomo", "Abbigliamento", "Magliette", "T-shirt"]
    men = score_category("Uomo > Abbigliamento > Magliette e t-shirt > T-shirt", path, "Uomo")
    women = score_category("Donna > Abbigliamento > Magliette e top > T-shirt", path, "Uomo")
    other = score_category("Uomo > Scarpe > Sneakers", path, "Uomo")
    assert men > women and men > other
    assert category_queries(path, "T-shirt Stone Island")[0] == "T-shirt"

    # When explicit gender is empty, infer from category_path[0]
    inferred_men = score_category("Uomo > Abbigliamento > Maglioni e pullover", ["Uomo", "Maglioni"], "")
    inferred_women = score_category("Donna > Abbigliamento > Maglioni e pullover", ["Uomo", "Maglioni"], "")
    assert inferred_men > inferred_women

    # Multi-word leaf adds its longest non-stop keyword for search fallback
    queries = category_queries(["Uomo", "Abbigliamento", "Maglioni girocollo"], "Maglione Tommy Jeans")
    assert queries[0] == "Maglioni girocollo"
    assert "girocollo" in queries
    assert "Abbigliamento" in queries


def test_preflight():
    ok = preflight_errors(title="T-shirt Stone Island", description="Bella maglia", category_path=["Uomo"],
                          condition="Ottime condizioni", price=85, photo_count=5)
    assert ok == []
    bad = preflight_errors(title="", description="", category_path=[], condition="", price=0, photo_count=0)
    assert len(bad) == 6


def _build_unmounting_vinted_html(
    *,
    suggestions: dict[str, str],
    search_db: dict[str, dict[str, str]],
    include_fashion_fields: bool = True,
) -> str:
    """Mock Vinted /items/new DOM where typing into #catalog-search-input unmounts suggestions
    and each new search query replaces all previous #catalog-search-*-result nodes.
    """
    import json

    sugg_json = json.dumps(suggestions, ensure_ascii=False)
    db_json = json.dumps(search_db, ensure_ascii=False)
    fashion_html = """
    <div id="dyn" style="display:none">
      <input id="brand" readonly>
      <div id="branddd" style="display:none"><input id="brand-search-input"><div id="brandres"></div></div>
      <input id="size" readonly>
      <div id="sizedd" style="display:none">
        <div role="radio" id="size-1" data-testid="size-grid-option-1" aria-checked="false">S</div>
        <div role="radio" id="size-2" data-testid="size-grid-option-2" aria-checked="false">M</div>
        <div role="radio" id="size-3" data-testid="size-grid-option-3" aria-checked="false">L</div>
      </div>
      <input id="condition" readonly>
      <div id="conddd" style="display:none">
        <div role="radio" id="condition-1">Nuovo senza cartellino</div>
        <div role="radio" id="condition-2">Ottime</div>
        <div role="radio" id="condition-3">Buone</div>
      </div>
      <input id="color" readonly>
      <div id="colordd" style="display:none">
        <div role="checkbox" data-testid="filter-grid-option-1" aria-checked="false">Nero</div>
        <div role="checkbox" data-testid="filter-grid-option-2" aria-checked="false">Bianco</div>
        <div role="checkbox" data-testid="filter-grid-option-3" aria-checked="false">Blu</div>
      </div>
      <input data-testid="price-input--input">
    </div>
    """ if include_fashion_fields else """
    <div id="dyn" style="display:none">
      <input id="brand" readonly>
      <div id="branddd" style="display:none"><input id="brand-search-input"><div id="brandres"></div></div>
      <input id="condition" readonly>
      <div id="conddd" style="display:none">
        <div role="radio" id="condition-1">Nuovo con cartellino</div>
        <div role="radio" id="condition-2">Nuovo senza cartellino</div>
        <div role="radio" id="condition-3">Ottime</div>
      </div>
      <input data-testid="price-input--input">
    </div>
    """

    return f"""<!doctype html><html><body><main>
<input type="file" data-testid="add-photos-input" multiple>
<input id="title"><textarea id="description"></textarea>
<input id="category" readonly>
<div id="catdd" style="display:none">
  <input id="catalog-search-input">
  <div id="suggestions"></div>
  <div id="results"></div>
</div>
{fashion_html}
<button data-testid="upload-form-save-button">Carica</button>
</main>
<script>
const $ = s => document.querySelector(s);
const show = (id, v=true) => {{ const el = $(id); if (el) el.style.display = v ? 'block' : 'none'; }};
const SUGG = {sugg_json};
const DB = {db_json};
window.__searchTouched = 0;

function renderSuggestions() {{
  $('#suggestions').innerHTML = Object.entries(SUGG)
    .map(([id, t]) => `<div id="catalog-suggestion-${{id}}" role="button">${{t}}</div>`).join('');
  $('#results').innerHTML = '';
}}

$('#category').onclick = () => {{
  show('#catdd', true);
  if (!$('#catalog-search-input').value) renderSuggestions();
}};

$('#catalog-search-input').oninput = e => {{
  window.__searchTouched += 1;
  const q = e.target.value;
  if (!q.trim()) {{
    renderSuggestions();
    return;
  }}
  // Real Vinted unmounts suggestions and wipes prior query results on each search!
  $('#suggestions').innerHTML = '';
  const hits = DB[q] || {{}};
  $('#results').innerHTML = Object.entries(hits)
    .map(([id, t]) => `<div id="catalog-search-${{id}}-result" role="button">${{t}}</div>`).join('');
}};

document.addEventListener('click', e => {{
  const m = e.target.id && e.target.id.match(/^catalog-(?:search-(\\d+)-result|suggestion-(\\d+))$/);
  if (m) {{
    window.__selectedCategory = e.target.innerText;
    $('#category').value = e.target.innerText.split(' > ').pop();
    show('#catdd', false);
    show('#dyn', true);
  }}
  const b = e.target.id && e.target.id.match(/^brand-(\\d+)$/);
  if (b) {{ $('#brand').value = e.target.innerText; show('#branddd', false); }}
  if (e.target.closest('#conddd') && e.target.getAttribute('role') === 'radio') {{
    $('#condition').value = e.target.innerText;
    show('#conddd', false);
  }}
  if (e.target.closest('#sizedd') && (e.target.getAttribute('role') === 'radio' || e.target.getAttribute('role') === 'checkbox')) {{
    e.target.setAttribute('aria-checked', 'true');
    $('#size').value = e.target.innerText.trim();
    show('#sizedd', false);
  }}
  if (e.target.closest('#colordd') && e.target.getAttribute('role') === 'checkbox') {{
    const on = e.target.getAttribute('aria-checked') !== 'true';
    e.target.setAttribute('aria-checked', on ? 'true' : 'false');
    const sel = [...$('#colordd').querySelectorAll('[aria-checked="true"]')].map(x => x.innerText);
    $('#color').value = sel.join(', ');
  }}
}});

const BRANDS = {{1: 'Formy Studio', 2: 'French Avenue', 3: 'Tommy Jeans', 99: 'Senza marca'}};
if ($('#brand')) $('#brand').onclick = () => show('#branddd', true);
if ($('#brand-search-input')) $('#brand-search-input').oninput = e => {{
  const q = e.target.value.toLowerCase();
  $('#brandres').innerHTML = Object.entries(BRANDS)
    .filter(([,t]) => t.toLowerCase().includes(q))
    .map(([id,t]) => `<div id="brand-${{id}}">${{t}}</div>`).join('');
}};
if ($('#size')) $('#size').onclick = () => show('#sizedd', true);
if ($('#condition')) $('#condition').onclick = () => show('#conddd', true);
if ($('#color')) $('#color').onclick = () => show('#colordd', true);
document.addEventListener('keydown', e => {{
  if (e.key === 'Escape') ['#sizedd','#colordd','#branddd','#catdd','#conddd'].forEach(s => show(s, false));
}});
$('[data-testid="upload-form-save-button"]').onclick = () => {{
  const hasFashion = !!$('#size');
  const ok = $('#title').value && $('#category').value && $('#condition').value && $('[data-testid="price-input--input"]').value
    && (!hasFashion || ($('#size').value && $('#color').value));
  if (ok) location.href = 'https://www.vinted.it/items/999-test';
}};
</script></body></html>"""


def test_playwright_category_unmount_and_create_listing(monkeypatch, tmp_path: Path):
    import asyncio
    from PIL import Image
    from playwright.async_api import async_playwright
    from vinted_publisher import browser

    orig_sleep = asyncio.sleep

    async def fast_sleep(secs, *a, **kw):
        return await orig_sleep(min(float(secs), 0.03), *a, **kw)

    monkeypatch.setattr(browser.asyncio, "sleep", fast_sleep)
    monkeypatch.setattr(browser, "_delay", lambda *a, **kw: None)

    photo = tmp_path / "item.jpg"
    Image.new("RGB", (80, 80), "navy").save(photo)

    async def _run_cases():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(headless=True)
            try:
                # Case 1: Step 1 suggestion >= 3.5 clicked without touching search box
                ctx1 = await b.new_context()
                page1 = await ctx1.new_page()
                await page1.set_content(
                    _build_unmounting_vinted_html(
                        suggestions={"501": "Uomo > Abbigliamento > Maglioni e pullover > Maglioni girocollo"},
                        search_db={},
                    )
                )
                val1 = await browser._select_category(
                    page1, ["Uomo", "Abbigliamento", "Maglioni girocollo"], "", "Maglione lana"
                )
                assert val1 == "Maglioni girocollo"
                assert await page1.evaluate("window.__searchTouched") == 0
                await ctx1.close()

                # Case 2: Suggestion (< 3.5) wins, search queries return 0 (unmounting suggestion),
                # _select_category resets dropdown to restore suggestion & clicks it (repro of user bug!)
                ctx2 = await b.new_context()
                page2 = await ctx2.new_page()
                await page2.set_content(
                    _build_unmounting_vinted_html(
                        suggestions={"701": "Donna > Bellezza > Profumi"},
                        search_db={},
                        include_fashion_fields=False,
                    )
                )
                val2 = await browser._select_category(
                    page2,
                    ["Profumi", "Extrait de Parfum"],
                    "",
                    "French Avenue Forbidden Fruit Extrait de Parfum 100ml",
                )
                assert val2 == "Profumi"
                assert await page2.evaluate("window.__selectedCategory") == "Donna > Bellezza > Profumi"
                await ctx2.close()

                # Case 3: Query 1 wins (< 3.5), then Query 2/3 return 0 (unmounting Query 1 results);
                # _select_category re-fills Query 1 to remount and clicks cleanly!
                ctx3 = await b.new_context()
                page3 = await ctx3.new_page()
                await page3.set_content(
                    _build_unmounting_vinted_html(
                        suggestions={"10": "Donna > Accessori > Sciarpe"},
                        search_db={
                            "Maglioni": {"801": "Uomo > Maglioni e pullover"},
                        },
                    )
                )
                val3 = await browser._select_category(
                    page3,
                    ["Inverno", "Maglioni"],
                    "",
                    "Capo speciale",
                )
                assert val3 == "Maglioni e pullover"
                assert await page3.evaluate("window.__selectedCategory") == "Uomo > Maglioni e pullover"
                await ctx3.close()
            finally:
                await b.close()

        # Case 4: Full _create_listing end-to-end runs (perfume + sweater) via route mock
        html_map = {
            "perfume": _build_unmounting_vinted_html(
                suggestions={"701": "Donna > Bellezza > Profumi"},
                search_db={},
                include_fashion_fields=False,
            ),
            "sweater": _build_unmounting_vinted_html(
                suggestions={"20": "Donna > Accessori > Cappelli"},
                search_db={"Maglioni": {"901": "Uomo > Abbigliamento > Maglioni e pullover > Maglioni"}},
                include_fashion_fields=True,
            ),
        }
        active_key = {"k": "perfume"}

        async def fake_ctx(pw_inst, headed=False):
            br = await pw_inst.chromium.launch(headless=True)
            c = await br.new_context()

            async def handler(route):
                if "/items/new" in route.request.url:
                    await route.fulfill(status=200, content_type="text/html", body=html_map[active_key["k"]])
                else:
                    await route.fulfill(status=200, content_type="text/html", body="<html>ok</html>")

            await c.route("https://www.vinted.it/**", handler)
            return c

        async def fake_logged(page, domain):
            return True

        monkeypatch.setattr(browser, "_get_context", fake_ctx)
        monkeypatch.setattr(browser, "_is_logged_in", fake_logged)

        # 4a: Perfume (no size, no color)
        active_key["k"] = "perfume"
        url_perfume = await browser._create_listing(
            domain="vinted.it",
            title="French Avenue Forbidden Fruit Extrait de Parfum 100ml",
            description="Profumo nuovo sigillato 100ml.",
            category_path=["Profumi", "Extrait de Parfum"],
            brand="French Avenue",
            size="",
            condition="Nuovo con cartellino",
            color="",
            price=35.0,
            photos=[photo],
            draft=False,
            headed=False,
        )
        assert url_perfume.endswith("/items/999-test")

        # 4b: Sweater (brand + radio size M + condition + color + price)
        active_key["k"] = "sweater"
        url_sweater = await browser._create_listing(
            domain="vinted.it",
            title="Maglione Formy Studio Pugnale Snow Effect M",
            description="Maglione uomo taglia M in ottime condizioni.",
            category_path=["Uomo", "Abbigliamento", "Maglioni"],
            brand="Formy Studio",
            size="M",
            condition="Ottime condizioni",
            color="Nero",
            price=120.0,
            photos=[photo],
            draft=False,
            headed=False,
            gender="Uomo",
        )
        assert url_sweater.endswith("/items/999-test")

    asyncio.run(_run_cases())

