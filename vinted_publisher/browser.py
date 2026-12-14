"""Playwright automation for Vinted: login, scrape listings, create new listings."""
from __future__ import annotations
import asyncio
from datetime import datetime
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from playwright.async_api import async_playwright, Page, BrowserContext

from .media import prepare_vinted_photo

DATA_DIR = Path.home() / ".vinted-publisher" / "browser-data"


def default_headed() -> bool:
    """Use headed Chromium when VINTED_HEADED=true (default on Oracle Xvfb / desktop)."""
    raw = os.getenv("VINTED_HEADED")
    if raw is not None:
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return bool(os.getenv("DISPLAY"))


def _emit(cb: Callable[[dict[str, Any]], None] | None, event_type: str, **payload: Any):
    if cb:
        try:
            cb({"type": event_type, **payload})
        except Exception:
            pass


def _delay(lo: float = 1.5, hi: float = 4.0):
    time.sleep(random.uniform(lo, hi))


async def _get_context(playwright, headed: bool = False) -> BrowserContext:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ctx = await playwright.chromium.launch_persistent_context(
        user_data_dir=str(DATA_DIR),
        headless=not headed,
        args=[
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
        ],
        locale="it-IT",
        viewport={"width": 1280, "height": 900},
    )
    return ctx


async def _accept_cookies(page: Page):
    try:
        await page.evaluate("""() => {
            const btn = document.querySelector('#onetrust-accept-btn-handler')
                || [...document.querySelectorAll('button')].find(b =>
                    b.textContent.trim() === 'Accetta tutti'
                    || b.textContent.trim() === 'Accetta');
            if (btn) btn.click();
        }""")
        await asyncio.sleep(0.5)
    except Exception:
        pass


async def _is_logged_in(page: Page, domain: str) -> bool:
    await page.goto(f"https://www.{domain}", wait_until="domcontentloaded")
    await _accept_cookies(page)
    _delay(1, 2)
    # Logged-in users have a profile menu or inbox icon
    try:
        return await page.locator('[data-testid="header--profile-button"], a[href*="/member/"]').first.is_visible(timeout=5000)
    except Exception:
        return False


async def _extract_member_id(page: Page) -> str | None:
    await page.evaluate("""() => {
        const btns = [...document.querySelectorAll('button')];
        const avatar = btns.find(b => b.querySelector('img[src*="vinted.net"]'));
        if (avatar) avatar.click();
        return null;
    }""")
    await asyncio.sleep(1)
    return await page.evaluate("""() => {
        for (const a of document.querySelectorAll('a[href*="/member/"]')) {
            const m = a.href.match(/\\/member\\/(\\d+)/);
            if (m) return m[1];
        }
        return null;
    }""")


async def _check_session(domain: str, headed: bool | None = None) -> dict[str, Any]:
    use_headed = default_headed() if headed is None else headed
    checked_at = datetime.now().isoformat()
    try:
        async with async_playwright() as pw:
            ctx = await _get_context(pw, headed=use_headed)
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            logged = await _is_logged_in(page, domain)
            member_id = await _extract_member_id(page) if logged else None
            await ctx.close()
            return {
                "logged_in": logged,
                "member_id": member_id,
                "checked_at": checked_at,
                "error": None,
            }
    except Exception as e:
        return {
            "logged_in": False,
            "member_id": None,
            "checked_at": checked_at,
            "error": str(e),
        }


def check_session(domain: str, headed: bool | None = None) -> dict[str, Any]:
    return asyncio.run(_check_session(domain, headed=headed))


# --- Login ---

async def _login_flow(domain: str):
    async with async_playwright() as pw:
        ctx = await _get_context(pw, headed=True)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(f"https://www.{domain}", wait_until="domcontentloaded")
        await _accept_cookies(page)
        print("Effettua il login nel browser che si è aperto.")
        print("Quando hai finito, premi INVIO qui...")
        await asyncio.get_event_loop().run_in_executor(None, input)
        try:
            if await _is_logged_in(page, domain):
                print("Login riuscito! Sessione salvata.")
            else:
                print("Non sembra che tu sia loggato. Riprova con: vinted login")
        except Exception:
            print("Browser chiuso. Sessione salvata (se il login è stato completato).")
        try:
            await ctx.close()
        except Exception:
            pass


def login(domain: str):
    asyncio.run(_login_flow(domain))


# --- Republish: delete old listings and recreate them as new ---

async def _get_own_item_ids(page: Page, domain: str, member_id: str) -> list[str]:
    await page.goto(f"https://www.{domain}/member/{member_id}", wait_until="domcontentloaded")
    await asyncio.sleep(random.uniform(2, 3))

    prev_count = 0
    for _ in range(30):
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)
        ids = await page.evaluate("""() => {
            const links = document.querySelectorAll('a[href*="/items/"]');
            const s = new Set();
            links.forEach(l => { const m = l.href.match(/\\/items\\/(\\d+)/); if (m) s.add(m[1]); });
            return [...s];
        }""")
        if len(ids) == prev_count:
            break
        prev_count = len(ids)

    return ids


async def _scrape_listing(page: Page, domain: str, item_id: str, photos_dir: Path) -> dict:
    """Scrape all data and download photos from the public item page."""
    await page.goto(
        f"https://www.{domain}/items/{item_id}",
        wait_until="domcontentloaded",
    )
    await asyncio.sleep(random.uniform(3, 5))

    data = await page.evaluate("""() => {
        // JSON-LD holds the original, untruncated title/description/price
        const ld = JSON.parse(document.querySelector('script[type="application/ld+json"]')?.textContent || '{}');
        const prop = p => document.querySelector(`[itemprop="${p}"]`)?.innerText.trim() || '';
        const attr = k => {
            const e = document.querySelector(`[data-testid="item-attributes-${k}"]`);
            return e ? e.innerText.split('\\n').map(s => s.trim()).filter(Boolean).slice(1).join(' ') : '';
        };
        const crumbs = [...document.querySelectorAll('a[href*="referrer=item-crumbs"]')]
            .filter(a => !a.href.includes('/brand/'));
        const last = crumbs[crumbs.length - 1];
        const brandA = document.querySelector('a[href^="/brand/"]');
        const photos = new Map();
        document.querySelectorAll('img[data-testid^="item-photo-"]').forEach(i => photos.set(i.dataset.testid, i.src));
        return {
            title: ld.name || document.querySelector('h1')?.innerText.trim() || '',
            description: ld.description || '',
            price: ld.offers?.price ?? null,
            catalogId: last?.href.match(/\\/catalog\\/(\\d+)/)?.[1] || null,
            catalogName: last?.innerText.trim() || '',
            brandId: brandA?.getAttribute('href').match(/\\/brand\\/(\\d+)/)?.[1] || null,
            brand: brandA?.innerText.trim() || '',
            condition: prop('status') || attr('status'),
            size: prop('size') || attr('size'),
            colors: attr('color'),
            material: attr('material'),
            photoUrls: [...photos.values()],
        };
    }""")

    item_dir = photos_dir / item_id
    item_dir.mkdir(parents=True, exist_ok=True)
    photo_paths: list[Path] = []
    for i, url in enumerate(data["photoUrls"]):
        resp = await page.context.request.get(url)
        ext = Path(url.split("?")[0]).suffix or ".jpg"
        path = item_dir / f"{i}{ext}"
        path.write_bytes(await resp.body())
        photo_paths.append(path)

    return {
        "item_id": item_id,
        "title": data["title"],
        "description": data["description"],
        "price": float(data["price"] or 0),
        "catalog_id": data["catalogId"],
        "catalog_name": data["catalogName"],
        "brand_id": data["brandId"],
        "brand": data["brand"],
        "condition": data["condition"],
        "size": data["size"],
        "colors": [c.strip() for c in data["colors"].split(",") if c.strip()],
        "material": [m.strip() for m in data["material"].split(",") if m.strip()],
        "photo_paths": photo_paths,
    }


async def _delete_listing(page: Page, domain: str, item_id: str):
    """Delete a listing by its ID."""
    await page.goto(
        f"https://www.{domain}/items/{item_id}",
        wait_until="domcontentloaded",
    )
    await asyncio.sleep(random.uniform(2, 3))
    await _accept_cookies(page)

    cancel_btn = page.get_by_role("button", name="Cancella", exact=True).first
    await cancel_btn.scroll_into_view_if_needed()
    await cancel_btn.click()
    await asyncio.sleep(random.uniform(1, 2))

    dialog = page.get_by_role("dialog").filter(has_text="Vuoi eliminare")
    await dialog.get_by_role("button", name="Elimina", exact=True).click(timeout=10000)
    await asyncio.sleep(random.uniform(2, 3))
    await page.wait_for_load_state("domcontentloaded")


async def _recreate_listing(
    page: Page, domain: str, data: dict
) -> str | None:
    """Create a new listing on the same page/context (no new browser)."""
    await page.goto(
        f"https://www.{domain}/items/new",
        wait_until="domcontentloaded",
    )
    await _accept_cookies(page)
    await asyncio.sleep(random.uniform(2, 4))

    photos = [prepare_vinted_photo(p) for p in data["photo_paths"]][:MAX_PHOTOS]
    await page.locator('[data-testid="add-photos-input"]').set_input_files([str(p) for p in photos])
    await asyncio.sleep(3 + 1.5 * len(photos))

    await page.locator("#title").fill(data["title"])
    await page.locator("#description").fill(data["description"])
    await asyncio.sleep(random.uniform(1, 2))

    # Category: suggestion (catalog-suggestion-<id>) if offered, else search (catalog-search-<id>-result)
    cat_id = data["catalog_id"]
    await page.locator("#category").click()
    await asyncio.sleep(2)
    suggestion = page.locator(f"#catalog-suggestion-{cat_id}")
    if await suggestion.count():
        await suggestion.click()
    else:
        await page.locator("#catalog-search-input").fill(data["catalog_name"])
        await asyncio.sleep(2)
        await page.locator(f"#catalog-search-{cat_id}-result").click(timeout=5000)
    await asyncio.sleep(2)

    if data["brand_id"]:
        await page.locator("#brand").click()
        await page.locator("#brand-search-input").fill(data["brand"])
        await asyncio.sleep(2)
        await page.locator(f"#brand-{data['brand_id']}").click(timeout=5000)
        await asyncio.sleep(1)

    if data["size"] and await page.locator("#size").count():
        await page.locator("#size").click()
        await _select_size(page, data["size"])
        await page.keyboard.press("Escape")
        await _close_modals(page)

    if data["condition"]:
        await page.locator("#condition").click()
        await page.locator('[role="radio"][id^="condition-"]').filter(
            has_text=re.compile("^" + re.escape(data["condition"]))
        ).first.click(timeout=5000)
        await asyncio.sleep(1.5)
        await _close_modals(page)

    # Vinted pre-fills colors from the photos: set exactly the original ones, don't toggle blindly
    if data["colors"] and await page.locator("#color").count():
        await page.locator("#color").click()
        await _set_checked(page, '[role="checkbox"][data-testid^="filter-grid-option"]', data["colors"][:2])
        await page.keyboard.press("Escape")
        await _close_modals(page)

    # Material is only "consigliato": best effort
    if data["material"] and await page.locator("#material").count():
        try:
            await page.locator("#material").click()
            await _set_checked(page, '[role="checkbox"][id^="material-"]', data["material"][:3])
        except Exception:
            pass
        await page.keyboard.press("Escape")
        await _close_modals(page)

    await page.locator('[data-testid="price-input--input"]').fill(f"{data['price']:.2f}".replace(".", ","))
    await asyncio.sleep(1)

    if await page.locator("#color").count() and not await page.locator("#color").input_value():
        raise RuntimeError("il form richiede il colore ma l'annuncio originale non ne ha: ricrealo a mano")

    await page.locator('[data-testid="upload-form-save-button"]').click()
    try:
        await page.wait_for_url(lambda u: "/items/new" not in u, timeout=30000)
    except Exception:
        errors = await page.evaluate("""() => [...document.querySelectorAll(
            'main [class*="validation" i], main [class*="error" i], main [role="alert"]')]
            .map(e => e.innerText.trim()).filter(Boolean)""")
        raise RuntimeError(f"Vinted non ha pubblicato. Errori nel form: {sorted(set(errors)) or 'nessuno visibile'}")
    return page.url


async def _set_checked(page: Page, selector: str, wanted: list[str]):
    """Make exactly `wanted` options checked, clicking only those whose state is wrong."""
    await asyncio.sleep(1)
    states = await page.evaluate("""(sel) => [...document.querySelectorAll(sel)].map(o => ({
        text: o.innerText.split('\\n')[0].trim(),
        checked: o.getAttribute('aria-checked') === 'true' || !!o.querySelector('input:checked'),
    }))""", selector)
    missing = set(wanted) - {s["text"] for s in states}
    if missing:
        raise RuntimeError(f"opzioni non trovate nel form: {sorted(missing)}")
    options = page.locator(selector)
    for i, s in enumerate(states):
        if s["checked"] != (s["text"] in wanted):
            opt = options.nth(i)
            await opt.scroll_into_view_if_needed(timeout=3000)
            await opt.click(timeout=8000)
            await asyncio.sleep(0.4)


async def _select_size(page: Page, size: str):
    """Item page shows e.g. 'M / IT 42 / EU 38'; the form option may be 'M' + sub-label lines."""
    sel = '[role="checkbox"][data-testid*="grid-option"]'
    await page.locator(sel).first.wait_for(timeout=10000)
    await asyncio.sleep(1)
    norm = lambda s: re.sub(r"\s+", "", s).lower()
    states = await page.evaluate("""(sel) => [...document.querySelectorAll(sel)].map(o => ({
        lines: o.innerText.split('\\n').map(s => s.trim()).filter(Boolean),
        checked: o.getAttribute('aria-checked') === 'true' || !!o.querySelector('input:checked'),
    }))""", sel)
    # Form may label sizes as 'M' or 'EU 38' depending on brand/category: try each part in order
    idx = next((i for i, s in enumerate(states) if norm("/".join(s["lines"])) == norm(size)), None)
    for part in size.split("/"):
        if idx is not None:
            break
        idx = next((i for i, s in enumerate(states) if s["lines"] and norm(s["lines"][0]) == norm(part)), None)
    if idx is None:
        raise RuntimeError(f"taglia '{size}' non trovata nel form (opzioni: {[s['lines'][0] for s in states if s['lines']]})")
    if not states[idx]["checked"]:
        opt = page.locator(sel).nth(idx)
        await opt.scroll_into_view_if_needed(timeout=3000)
        await opt.click(timeout=8000)
        await asyncio.sleep(0.5)


async def _close_modals(page: Page):
    """Dismiss informational popups, always keeping the values we chose.

    e.g. 'L'articolo non deve essere stato usato' offers 'Mantieni Nuovo senza cartellino'
    (keep) vs 'Cambia in Ottime' (would alter the condition): click 'Mantieni'.
    """
    for _ in range(3):
        overlay = page.locator(".ReactModal__Overlay--after-open")
        if not await overlay.count():
            return
        keep = overlay.locator("button").filter(has_text=re.compile(r"^\s*Mantieni"))
        if await keep.count():
            await keep.first.click(timeout=5000)
        else:
            await page.keyboard.press("Escape")
        await asyncio.sleep(0.8)
    if await page.locator(".ReactModal__Overlay--after-open").count():
        raise RuntimeError("popup di Vinted non riconosciuto rimasto aperto: controlla il browser")


async def _republish_items(
    domain: str,
    headed: bool,
    dry_run: bool,
    limit: int | None = None,
    only: list[str] | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    tmp_dir = Path.home() / ".vinted-publisher" / "republish-tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as pw:
        ctx = await _get_context(pw, headed=headed)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        if not await _is_logged_in(page, domain):
            await ctx.close()
            raise RuntimeError("Non sei loggato. Esegui prima: vinted login")

        member_id = await _extract_member_id(page)
        if not member_id:
            await ctx.close()
            raise RuntimeError("Impossibile trovare il tuo member ID. Verifica il login.")

        _emit(progress_cb, "log", message="Lettura annunci dal guardaroba...")
        item_ids = only or await _get_own_item_ids(page, domain, member_id)
        if limit:
            item_ids = item_ids[:limit]
        total = len(item_ids)
        print(f"Trovati {total} annunci da ripubblicare.")
        _emit(progress_cb, "republish_total", total=total, dry_run=dry_run, item_ids=item_ids)

        results = []
        for i, item_id in enumerate(item_ids, 1):
            if cancel_event and cancel_event.is_set():
                _emit(progress_cb, "log", message="Ripubblicazione interrotta dall'utente.")
                break
            try:
                print(f"\n[{i}/{total}] Scraping annuncio {item_id}...")
                _emit(progress_cb, "republish_item", index=i, total=total, id=item_id, state="work", message="Lettura dell'annuncio")
                data = await _scrape_listing(page, domain, item_id, tmp_dir)
                print(f"  → {data['title']} — €{data['price']:.2f}")
                meta_info = {
                    "id": item_id,
                    "title": data["title"],
                    "price": data["price"],
                    "catalog_name": data["catalog_name"],
                    "catalog_id": data["catalog_id"],
                    "brand": data["brand"],
                    "size": data["size"],
                    "condition": data["condition"],
                    "colors": data["colors"],
                    "photo_count": len(data["photo_paths"]),
                    "description": data["description"][:200],
                }
                _emit(progress_cb, "republish_item", index=i, total=total, state="work", message="Dati letti", **meta_info)

                # Sold items lose their price in JSON-LD; reserved ones have no "Cancella": never recreate them
                if not data["price"] or not await page.get_by_role("button", name="Cancella", exact=True).count():
                    print("  ⏭ Venduto/riservato, salto.")
                    res = {**meta_info, "skippable": True, "status": "skip: venduto/riservato"}
                    results.append(res)
                    _emit(progress_cb, "republish_item", index=i, total=total, state="skip", message="Venduto o riservato: saltato", **meta_info)
                    continue
                if dry_run:
                    print(f"    categoria: {data['catalog_name']} (id {data['catalog_id']}) | brand: {data['brand'] or '—'} | "
                          f"condizioni: {data['condition']} | taglia: {data['size'] or '—'} | colori: {', '.join(data['colors']) or '—'} | "
                          f"foto: {len(data['photo_paths'])}")
                    print(f"    descrizione: {data['description'][:120]!r}...")
                    res = {**meta_info, "skippable": False, "status": "scraped (dry-run)"}
                    results.append(res)
                    _emit(progress_cb, "republish_item", index=i, total=total, state="ok", message="Pronto per la ripubblicazione", **meta_info)
                    continue

                if not data["photo_paths"]:
                    print("  ⏭ Nessuna foto, salto.")
                    res = {**meta_info, "skippable": True, "status": "skip: no photos"}
                    results.append(res)
                    _emit(progress_cb, "republish_item", index=i, total=total, state="skip", message="Nessuna foto trovata: saltato", **meta_info)
                    continue

                print("  📤 Creazione nuovo annuncio...")
                _emit(progress_cb, "republish_item", index=i, total=total, state="work", message="Creazione del nuovo annuncio", **meta_info)
                new_url = await _recreate_listing(page, domain, data)
                if not new_url:
                    raise RuntimeError(f"creazione non confermata (pagina: {page.url}), vecchio annuncio NON cancellato")
                print(f"  ✓ Creato: {new_url}")
                _emit(progress_cb, "republish_item", index=i, total=total, state="work", message="Nuovo annuncio online, cancello il vecchio", new_url=new_url, **meta_info)

                print("  🗑 Cancellazione vecchio annuncio...")
                try:
                    await _delete_listing(page, domain, item_id)
                except Exception as e:
                    raise RuntimeError(f"nuovo creato ({new_url}) ma vecchio NON cancellato — duplicato da rimuovere a mano: {e}")
                print("  ✓ Vecchio annuncio cancellato.")
                res = {**meta_info, "new_url": new_url, "status": "ok"}
                results.append(res)
                _emit(progress_cb, "republish_item", index=i, total=total, state="ok", message="Ripubblicato", new_url=new_url, **meta_info)
            except Exception as e:
                print(f"  ✗ Errore: {e}")
                results.append({"id": item_id, "status": f"error: {e}"})
                _emit(progress_cb, "republish_item", index=i, total=total, id=item_id, state="err", message=str(e))

            if i < total and not (cancel_event and cancel_event.is_set()):
                wait = int(round(random.uniform(5, 15)))
                print(f"  ⏳ Attendo {wait}s...")
                for remaining in range(wait, 0, -1):
                    if cancel_event and cancel_event.is_set():
                        break
                    _emit(progress_cb, "delay", remaining=remaining, total=wait)
                    await asyncio.sleep(1)
                _emit(progress_cb, "delay", remaining=0, total=wait)

        await ctx.close()
    return results


def republish(
    domain: str,
    headed: bool = False,
    dry_run: bool = False,
    limit: int | None = None,
    only: list[str] | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    return asyncio.run(
        _republish_items(
            domain,
            headed,
            dry_run,
            limit,
            only,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
    )


# --- Fetch existing listings for style matching ---

async def _fetch_listings(
    domain: str,
    limit: int,
    headed: bool | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    use_headed = default_headed() if headed is None else headed
    async with async_playwright() as pw:
        ctx = await _get_context(pw, headed=use_headed)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        if not await _is_logged_in(page, domain):
            await ctx.close()
            raise RuntimeError("Non sei loggato. Esegui prima: vinted login")

        _emit(progress_cb, "log", message="Apertura del guardaroba Vinted...")
        # Navigate to own closet
        await page.click('[data-testid="header--profile-button"], a[href*="/member/"]')
        _delay(2, 3)
        await page.wait_for_load_state("domcontentloaded")

        # Find the closet/items tab
        try:
            closet_link = page.locator('a[href*="/member/"][href*="/items"], a:has-text("Armadio")')
            if await closet_link.first.is_visible(timeout=5000):
                await closet_link.first.click()
                _delay(2, 3)
        except Exception:
            pass

        await page.wait_for_load_state("domcontentloaded")

        # Scrape listing cards
        cards = page.locator('[data-testid*="item-card"], .feed-grid__item, .closet-grid__item, .ItemBox_itemBox')
        count = min(await cards.count(), limit)
        if count == 0:
            # ponytail: fallback selector for different Vinted layouts
            cards = page.locator('a[href*="/items/"]').filter(has=page.locator("img"))
            count = min(await cards.count(), limit)

        _emit(progress_cb, "style_total", total=count)
        listings: list[dict] = []

        for i in range(count):
            if cancel_event and cancel_event.is_set():
                break
            card = cards.nth(i)
            try:
                title = await card.locator('[data-testid*="title"], .ItemBox_title, h3, [class*="Title"]').first.text_content(timeout=2000)
            except Exception:
                title = ""
            try:
                price = await card.locator('[data-testid*="price"], .ItemBox_price, [class*="Price"]').first.text_content(timeout=2000)
            except Exception:
                price = ""

            # Click into listing for full details
            try:
                await card.click()
                _delay(2, 4)
                await page.wait_for_load_state("domcontentloaded")

                desc = ""
                brand = ""
                size = ""
                category = ""

                try:
                    desc_el = page.locator('[data-testid="item-description"], [itemprop="description"], .ItemDescription, [class*="Description"]')
                    desc = await desc_el.first.text_content(timeout=3000) or ""
                except Exception:
                    pass
                try:
                    details = page.locator('[data-testid*="detail"], .details-list__item, [class*="ItemDetail"]')
                    for j in range(await details.count()):
                        text = await details.nth(j).text_content(timeout=1000)
                        if text:
                            t = text.lower()
                            if "marca" in t or "brand" in t:
                                brand = text.split(":")[-1].strip() if ":" in text else text
                            elif "tagli" in t or "size" in t:
                                size = text.split(":")[-1].strip() if ":" in text else text
                            elif "categori" in t:
                                category = text.split(":")[-1].strip() if ":" in text else text
                except Exception:
                    pass

                entry = {
                    "title": (title or "").strip(),
                    "description": desc.strip(),
                    "price": (price or "").strip(),
                    "brand": brand.strip(),
                    "size": size.strip(),
                    "category": category.strip(),
                }
                listings.append(entry)
                _emit(progress_cb, "style_item", index=i + 1, total=count, item=entry)

                await page.go_back()
                _delay(1, 3)
            except Exception:
                pass

        await ctx.close()
        return listings


def fetch_listings(
    domain: str,
    limit: int = 15,
    headed: bool | None = None,
    progress_cb: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> list[dict]:
    return asyncio.run(
        _fetch_listings(
            domain,
            limit,
            headed=headed,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
    )


# --- Create a new listing ---

from .vinted_form import (  # noqa: E402
    MAX_PHOTOS,
    NO_BRAND_LABELS,
    ONE_SIZE_LABELS,
    category_queries,
    condition_pattern,
    norm,
    preflight_errors,
    resolve_colors,
    resolve_options,
    score_category,
    size_candidates,
)

PRICE_SELECTOR = '[data-testid="price-input--input"], input#price, input[name="price"]'
SAVE_SELECTOR = '[data-testid="upload-form-save-button"], button[type="submit"]:has-text("Carica"), button[type="submit"]:has-text("Aggiungi")'
PHOTO_INPUT_SELECTOR = '[data-testid="add-photos-input"], input[type="file"]'
COLOR_OPTION_SELECTOR = '[role="checkbox"][data-testid^="filter-grid-option"], [role="checkbox"][id^="color-"]'
SIZE_OPTION_SELECTOR = (
    '[role="checkbox"][data-testid*="grid-option"], '
    '[role="radio"][data-testid*="grid-option"], '
    '[role="radio"][id^="size-"]'
)
MATERIAL_OPTION_SELECTOR = '[role="checkbox"][id^="material-"]'


class ListingFormError(RuntimeError):
    """Raised with a user-readable Italian message about which Vinted field failed."""


async def _collect_options(page: Page, selector: str) -> list[dict[str, str]]:
    return await page.evaluate(
        """(sel) => [...document.querySelectorAll(sel)]
            .filter(e => e.offsetParent !== null || e.getClientRects().length)
            .map(e => ({ id: e.id || '', text: (e.innerText || e.textContent || '').trim() }))""",
        selector,
    )


async def _field_value(page: Page, selector: str) -> str:
    loc = page.locator(selector).first
    if not await loc.count():
        return ""
    try:
        return (await loc.input_value(timeout=2000) or "").strip()
    except Exception:
        try:
            return (await loc.inner_text(timeout=2000) or "").strip()
        except Exception:
            return ""


async def _dismiss_dropdown(page: Page):
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass
    await asyncio.sleep(0.4)
    try:
        await _close_modals(page)
    except Exception:
        pass


async def _select_category(page: Page, category_path: list[str], gender: str, title: str) -> str:
    trigger = page.locator("#category")
    await trigger.wait_for(state="visible", timeout=15000)
    await trigger.scroll_into_view_if_needed(timeout=5000)
    await trigger.click()
    await asyncio.sleep(1.5)

    current_query: str | None = None
    # (score, element_id, label_text, source_query) — source_query=None means initial suggestions view
    best: tuple[float, str, str, str | None] | None = None
    seen_labels: list[str] = []

    def consider(opts: list[dict[str, str]], *, source_query: str | None, bonus: float = 0.0):
        nonlocal best
        for o in opts:
            oid = o.get("id") or ""
            txt = o.get("text") or ""
            if txt and txt not in seen_labels and len(seen_labels) < 12:
                seen_labels.append(txt)
            if not oid:
                continue
            s = score_category(txt, category_path, gender) + bonus
            if best is None or s > best[0]:
                best = (s, oid, txt, source_query)

    async def _reset_dropdown():
        nonlocal current_query
        search = page.locator("#catalog-search-input")
        if await search.count():
            try:
                await search.fill("")
                await asyncio.sleep(1.0)
            except Exception:
                pass
        has_sugg = await page.locator('[id^="catalog-suggestion-"]').count()
        has_tree = await page.locator(
            '[id^="catalog-"]:not([id^="catalog-search"]):not([id^="catalog-suggestion"])'
        ).count()
        search_val = ""
        if await search.count():
            try:
                search_val = (await search.input_value(timeout=1500) or "").strip()
            except Exception:
                pass
        if (not has_sugg and not has_tree) or search_val:
            await _dismiss_dropdown(page)
            await trigger.scroll_into_view_if_needed(timeout=5000)
            await trigger.click()
            await asyncio.sleep(1.2)
        current_query = None

    async def _fill_query(q: str):
        nonlocal current_query
        search = page.locator("#catalog-search-input")
        await search.fill(q)
        current_query = q
        await asyncio.sleep(1.8)

    async def _click_id(elem_id: str) -> bool:
        loc = page.locator(f'[id="{elem_id}"]').first
        try:
            await loc.wait_for(state="visible", timeout=4000)
            await loc.scroll_into_view_if_needed(timeout=3000)
            await loc.click(timeout=8000)
            await asyncio.sleep(1.5)
            return True
        except Exception:
            return False

    # 1) Vinted's own suggestions (computed from photos + title)
    consider(
        await _collect_options(page, '[id^="catalog-suggestion-"]'),
        source_query=None,
        bonus=0.25,
    )
    sugg_best = best
    if best and best[0] >= 3.5:
        await _click_id(best[1])

    # 2) Search box queries (only if Step 1 did not already select a confident category)
    if not await _field_value(page, "#category"):
        search = page.locator("#catalog-search-input")
        if await search.count():
            for q in category_queries(category_path, title):
                await _fill_query(q)
                consider(
                    await _collect_options(page, '[id^="catalog-search-"][id$="-result"]'),
                    source_query=q,
                )
                if best and best[0] >= 3.5:
                    break

        if best and best[0] > 0.5:
            if best[3] != current_query:
                if best[3] is None:
                    await _reset_dropdown()
                else:
                    await _fill_query(best[3])
            await _click_id(best[1])

    # 3) Fallback if still empty: manual tree navigation, then best suggestion
    if not await _field_value(page, "#category"):
        await _reset_dropdown()
        for level in [p for p in category_path if p and p.strip()]:
            opt = page.locator(
                '[id^="catalog-"]:not([id^="catalog-search"]):not([id^="catalog-suggestion"])'
            ).filter(has_text=re.compile(r"^\s*" + re.escape(level.strip()) + r"\s*$", re.I))
            if await opt.count():
                try:
                    await opt.first.scroll_into_view_if_needed(timeout=3000)
                    await opt.first.click(timeout=8000)
                    await asyncio.sleep(1.2)
                except Exception:
                    break
            else:
                break

        if not await _field_value(page, "#category"):
            await _reset_dropdown()
            clicked = False
            if sugg_best:
                clicked = await _click_id(sugg_best[1])
            if not clicked:
                sugg = page.locator('[id^="catalog-suggestion-"]')
                if await sugg.count():
                    try:
                        await sugg.first.scroll_into_view_if_needed(timeout=3000)
                        await sugg.first.click(timeout=8000)
                        await asyncio.sleep(1.5)
                    except Exception:
                        pass

    value = await _field_value(page, "#category")
    if not value:
        await _dismiss_dropdown(page)
        value = await _field_value(page, "#category")
    if not value:
        seen_txt = f" (opzioni viste: {seen_labels[:5]})" if seen_labels else ""
        raise ListingFormError(
            f"categoria '{' > '.join(category_path)}' non trovata su Vinted{seen_txt}: "
            "correggila nell'editor (usa i nomi delle categorie Vinted, es. 'Uomo > Abbigliamento > Magliette e t-shirt')"
        )
    return value


async def _select_brand(page: Page, brand: str) -> str:
    trigger = page.locator("#brand")
    if not await trigger.count():
        return ""
    await trigger.scroll_into_view_if_needed(timeout=5000)
    await trigger.click()
    await asyncio.sleep(1)
    search = page.locator("#brand-search-input")
    brand_sel = '[id^="brand-"]:not(#brand-search-input)'

    async def try_query(q: str, exact_only: bool) -> bool:
        if await search.count():
            await search.fill(q)
            await asyncio.sleep(1.8)
        opts = [o for o in await _collect_options(page, brand_sel) if o["id"] and o["text"]]
        target = norm(q)
        pick = next((o for o in opts if norm(o["text"].split("\n")[0]) == target), None)
        if not pick and not exact_only:
            pick = next((o for o in opts if norm(o["text"].split("\n")[0]).startswith(target)), None)
        if pick:
            loc = page.locator(f'[id="{pick["id"]}"]').first
            await loc.scroll_into_view_if_needed(timeout=3000)
            await loc.click(timeout=8000)
            await asyncio.sleep(1)
            return True
        if not exact_only:
            # "Usa 'xyz' come marca" custom-brand entry offered by Vinted for unknown brands
            try:
                custom = page.get_by_text(re.compile(r"(usa|aggiungi|utilizza).{0,12}" + re.escape(q), re.I))
                if await custom.count():
                    await custom.first.scroll_into_view_if_needed(timeout=3000)
                    await custom.first.click(timeout=8000)
                    await asyncio.sleep(1)
                    return True
            except Exception:
                pass
        return False

    picked = False
    if brand.strip():
        picked = await try_query(brand.strip(), exact_only=False)
    if not picked:
        for label in NO_BRAND_LABELS:
            if await try_query(label, exact_only=True):
                picked = True
                break
    if not picked:
        try:
            if await search.count():
                await search.fill("")
                await asyncio.sleep(0.6)
            no_brand_pat = re.compile(
                r"^\s*(" + "|".join(re.escape(lbl) for lbl in NO_BRAND_LABELS) + r")\s*$", re.I
            )
            direct = page.locator(
                '[role="radio"], [role="checkbox"], [id^="brand-"]:not(#brand-search-input)'
            ).filter(has_text=no_brand_pat)
            if await direct.count():
                await direct.first.scroll_into_view_if_needed(timeout=3000)
                await direct.first.click(timeout=8000)
                await asyncio.sleep(1)
                picked = True
        except Exception:
            pass
    if not picked:
        await _dismiss_dropdown(page)
    return await _field_value(page, "#brand")


async def _select_size_field(page: Page, size: str):
    trigger = page.locator("#size")
    if not await trigger.count():
        return ""
    await trigger.scroll_into_view_if_needed(timeout=5000)
    await trigger.click()
    await asyncio.sleep(1)

    sel = SIZE_OPTION_SELECTOR
    try:
        await page.locator(sel).first.wait_for(state="visible", timeout=8000)
        await asyncio.sleep(0.6)
    except Exception:
        pass

    states = await page.evaluate(
        """(sel) => [...document.querySelectorAll(sel)]
            .map((o, domIdx) => ({
                domIdx,
                visible: o.offsetParent !== null || o.getClientRects().length > 0,
                lines: (o.innerText || o.textContent || '').split('\\n').map(s => s.trim()).filter(Boolean),
                checked: o.getAttribute('aria-checked') === 'true' || !!o.querySelector('input:checked'),
            }))
            .filter(s => s.visible)""",
        sel,
    )

    norm_compact = lambda s: re.sub(r"\s+", "", s).lower()
    matched: dict[str, Any] | None = None
    for cand in size_candidates(size) + ONE_SIZE_LABELS:
        target_compact = norm_compact(cand)
        if not target_compact:
            continue
        matched = next(
            (
                s
                for s in states
                if norm_compact("/".join(s["lines"])) == target_compact
                or (s["lines"] and norm_compact(s["lines"][0]) == target_compact)
            ),
            None,
        )
        if matched is not None:
            break

    if matched is not None and not matched["checked"]:
        opt = page.locator(sel).nth(matched["domIdx"])
        await opt.scroll_into_view_if_needed(timeout=3000)
        await opt.click(timeout=8000)
        await asyncio.sleep(0.5)

    await _dismiss_dropdown(page)
    value = await _field_value(page, "#size")
    if not value:
        avail = [s["lines"][0] for s in states if s["lines"]][:12]
        avail_txt = f" (opzioni Vinted: {avail})" if avail else ""
        raise ListingFormError(
            f"taglia obbligatoria per questa categoria: '{size or 'vuota'}' non trovata{avail_txt}. Correggila nell'editor"
        )
    return value


async def _select_condition(page: Page, condition: str) -> str:
    trigger = page.locator("#condition")
    if not await trigger.count():
        return ""
    pattern = condition_pattern(condition)
    if not pattern:
        raise ListingFormError("condizioni mancanti: impostale nell'editor")
    await trigger.scroll_into_view_if_needed(timeout=5000)
    await trigger.click()
    await asyncio.sleep(1)
    radios = page.locator('[role="radio"][id^="condition-"]')
    try:
        await radios.first.wait_for(timeout=8000)
    except Exception:
        radios = page.locator('[role="radio"]')
    opt = radios.filter(has_text=pattern)
    if not await opt.count():
        labels = [o["text"].split("\n")[0] for o in await _collect_options(page, '[role="radio"]')]
        await _dismiss_dropdown(page)
        raise ListingFormError(f"condizione '{condition}' non disponibile (opzioni Vinted: {labels})")
    await opt.first.scroll_into_view_if_needed(timeout=3000)
    await opt.first.click(timeout=8000)
    await asyncio.sleep(1.2)
    await _dismiss_dropdown(page)
    return await _field_value(page, "#condition")


async def _select_colors(page: Page, color: str) -> str:
    trigger = page.locator("#color")
    if not await trigger.count():
        return ""
    if color.strip():
        await trigger.scroll_into_view_if_needed(timeout=5000)
        await trigger.click()
        await asyncio.sleep(1)
        opts = await _collect_options(page, COLOR_OPTION_SELECTOR)
        labels = [o["text"].split("\n")[0].strip() for o in opts]
        wanted = resolve_colors(color, labels)
        if wanted:
            try:
                await _set_checked(page, COLOR_OPTION_SELECTOR, wanted)
            except Exception:
                pass
        await _dismiss_dropdown(page)
    value = await _field_value(page, "#color")
    if not value:
        raise ListingFormError(
            f"colore obbligatorio per questa categoria: '{color or 'vuoto'}' non riconosciuto. "
            "Usa un colore Vinted (es. Nero, Bianco, Blu, Azzurro, Grigio, Beige...)"
        )
    return value


async def _select_material(page: Page, material: str):
    trigger = page.locator("#material")
    if not material.strip() or not await trigger.count():
        return
    try:
        await trigger.scroll_into_view_if_needed(timeout=5000)
        await trigger.click()
        await asyncio.sleep(1)
        opts = await _collect_options(page, MATERIAL_OPTION_SELECTOR)
        labels = [o["text"].split("\n")[0].strip() for o in opts]
        wanted = resolve_options(material, labels, limit=3)
        if wanted:
            await _set_checked(page, MATERIAL_OPTION_SELECTOR, wanted)
    except Exception:
        pass
    await _dismiss_dropdown(page)


async def _form_errors(page: Page) -> list[str]:
    try:
        errors = await page.evaluate(
            """() => [...document.querySelectorAll(
                'main [class*="validation" i], main [class*="error" i], main [role="alert"], [class*="Input__note--warning"], [class*="Cell__body"] [class*="warning" i]')]
                .map(e => e.innerText.trim()).filter(t => t && t.length < 200)"""
        )
        return sorted(set(errors))
    except Exception:
        return []


def _short_error(e: Exception) -> str:
    msg = str(e).strip().split("\n")[0]
    return msg[:300]


async def _create_listing(
    domain: str,
    title: str,
    description: str,
    category_path: list[str],
    brand: str,
    size: str,
    condition: str,
    color: str,
    price: float,
    photos: list[Path],
    draft: bool,
    headed: bool | None = None,
    screenshot_path: Path | None = None,
    material: str = "",
    gender: str = "",
    error_screenshot_path: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> str | None:
    missing = preflight_errors(
        title=title,
        description=description,
        category_path=category_path,
        condition=condition,
        price=price,
        photo_count=len(photos),
    )
    if missing:
        raise ListingFormError("Campi obbligatori mancanti per Vinted: " + ", ".join(missing) + ". Completali nell'editor.")

    use_headed = default_headed() if headed is None else headed
    compatible_photos = [prepare_vinted_photo(p) for p in photos][:MAX_PHOTOS]

    def step_msg(msg: str):
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    async with async_playwright() as pw:
        ctx = await _get_context(pw, headed=use_headed)
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        step = "login"
        try:
            if not await _is_logged_in(page, domain):
                raise ListingFormError("Non sei loggato su Vinted: rifai il login dalla tab Server")

            step = "apertura modulo"
            await page.goto(f"https://www.{domain}/items/new", wait_until="domcontentloaded")
            await _accept_cookies(page)
            try:
                await page.locator("#title").first.wait_for(state="visible", timeout=25000)
            except Exception:
                raise ListingFormError(
                    f"il modulo 'Vendi' di Vinted non si è caricato (pagina: {page.url}). "
                    "Potrebbe servire una verifica/login: controlla dalla tab Server"
                )
            await _close_modals(page)

            step = "foto"
            step_msg(f"Caricamento {len(compatible_photos)} foto...")
            await page.locator(PHOTO_INPUT_SELECTOR).first.set_input_files([str(p) for p in compatible_photos])
            await asyncio.sleep(min(4 + 1.5 * len(compatible_photos), 30))

            step = "titolo"
            await page.locator("#title").first.fill(title.strip())
            await asyncio.sleep(random.uniform(0.6, 1.2))

            step = "descrizione"
            await page.locator("#description").first.fill(description.strip())
            await asyncio.sleep(random.uniform(1, 2))

            step = "categoria"
            step_msg("Selezione categoria...")
            cat_value = await _select_category(page, category_path, gender, title)
            await asyncio.sleep(1.5)
            await _close_modals(page)

            step = "marca"
            step_msg(f"Categoria: {cat_value} — compilo marca, taglia, condizioni...")
            await _select_brand(page, brand or "")

            step = "taglia"
            await _select_size_field(page, size or "")

            step = "condizioni"
            await _select_condition(page, condition)

            step = "colore"
            await _select_colors(page, color or "")

            step = "materiale"
            await _select_material(page, material or "")

            step = "prezzo"
            price_input = page.locator(PRICE_SELECTOR).first
            await price_input.scroll_into_view_if_needed(timeout=10000)
            await price_input.fill(f"{float(price):.2f}".replace(".", ","))
            await asyncio.sleep(1)
            await _close_modals(page)

            if draft:
                step = "screenshot bozza"
                target_shot = screenshot_path or (Path.home() / ".vinted-publisher" / "last-draft-screenshot.png")
                target_shot.parent.mkdir(parents=True, exist_ok=True)
                await page.screenshot(path=str(target_shot), full_page=True)
                return f"DRAFT — screenshot salvato: {target_shot}"

            step = "pubblicazione"
            step_msg("Invio annuncio a Vinted...")
            await page.locator(SAVE_SELECTOR).first.click(timeout=10000)
            try:
                await page.wait_for_url(lambda u: "/items/new" not in u, timeout=45000)
            except Exception:
                errors = await _form_errors(page)
                raise ListingFormError(
                    "Vinted non ha accettato l'annuncio. Campi segnalati: "
                    + ("; ".join(errors) if errors else "nessun messaggio visibile (vedi screenshot)")
                )
            await asyncio.sleep(2)
            return page.url
        except Exception as e:
            shot_note = ""
            if error_screenshot_path:
                try:
                    error_screenshot_path.parent.mkdir(parents=True, exist_ok=True)
                    await page.screenshot(path=str(error_screenshot_path), full_page=True)
                    shot_note = " — screenshot del modulo salvato nell'articolo"
                except Exception:
                    pass
            if isinstance(e, ListingFormError):
                raise ListingFormError(f"[{step}] {e}{shot_note}") from e
            raise ListingFormError(f"[{step}] errore Vinted: {_short_error(e)}{shot_note}") from e
        finally:
            try:
                await ctx.close()
            except Exception:
                pass


def create_listing(
    domain: str,
    title: str,
    description: str,
    category_path: list[str],
    brand: str,
    size: str,
    condition: str,
    color: str,
    price: float,
    photos: list[Path],
    draft: bool = True,
    headed: bool | None = None,
    screenshot_path: Path | None = None,
    material: str = "",
    gender: str = "",
    error_screenshot_path: Path | None = None,
    progress_cb: Callable[[str], None] | None = None,
) -> str | None:
    return asyncio.run(_create_listing(
        domain,
        title,
        description,
        category_path,
        brand,
        size,
        condition,
        color,
        price,
        photos,
        draft,
        headed=headed,
        screenshot_path=screenshot_path,
        material=material,
        gender=gender,
        error_screenshot_path=error_screenshot_path,
        progress_cb=progress_cb,
    ))
