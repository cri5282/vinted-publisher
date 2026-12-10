"""Deep barcode lookup: EAN/UPC/ISBN detection, public product databases, and Gemini Google Search grounding."""
from __future__ import annotations

from datetime import datetime
import json
import re
from typing import Any

from google import genai
from google.genai import types
import requests

HTTP_TIMEOUT = 10
USER_AGENT = "vinted-publisher/0.3 (+https://github.com/cri5282/vinted-publisher)"


def extract_barcode(text: str | None) -> tuple[str, str] | None:
    """Extract a barcode (EAN-13, EAN-8, UPC-A, GTIN-14, ISBN-10/13) from a folder name or string."""
    if not text:
        return None
    cleaned = re.sub(r"[\s\-_]+", "", text.strip())
    # Strip optional prefix like "ean", "isbn", "upc", "barcode"
    cleaned = re.sub(r"^(ean13|ean8|ean|isbn13|isbn10|isbn|upc|gtin|barcode)", "", cleaned, flags=re.IGNORECASE)

    # Pure ISBN-10 (9 digits + X/digit)
    if re.fullmatch(r"\d{9}[\dXx]", cleaned):
        code = cleaned.upper()
        if _valid_isbn10(code):
            return code, "ISBN-10"

    # Pure numeric barcodes: 8, 12, 13, 14 digits (or 8-14 digits fallback)
    if re.fullmatch(r"\d{8,14}", cleaned):
        if len(cleaned) == 13 and (cleaned.startswith("978") or cleaned.startswith("979")):
            return cleaned, "ISBN-13"
        if len(cleaned) == 13:
            return cleaned, "EAN-13"
        if len(cleaned) == 12:
            return cleaned, "UPC-A"
        if len(cleaned) == 8:
            return cleaned, "EAN-8"
        if len(cleaned) == 14:
            return cleaned, "GTIN-14"
        return cleaned, "BARCODE"

    # Try extracting an embedded 12-13 digit barcode inside a descriptive folder name
    match = re.search(r"(?<!\d)(\d{13}|\d{12})(?!\d)", text)
    if match:
        code = match.group(1)
        if len(code) == 13 and (code.startswith("978") or code.startswith("979")):
            return code, "ISBN-13"
        return code, "EAN-13" if len(code) == 13 else "UPC-A"

    return None


def _valid_isbn10(code: str) -> bool:
    total = 0
    for i, ch in enumerate(code):
        val = 10 if ch == "X" else int(ch)
        total += val * (10 - i)
    return total % 11 == 0


def _empty_report(code: str, kind: str) -> dict[str, Any]:
    return {
        "barcode": code,
        "kind": kind,
        "found": False,
        "product_name": "",
        "brand": "",
        "model": "",
        "category_hint": "",
        "retail_price_eur": None,
        "specs": [],
        "summary": "",
        "sources": [],
        "providers_hit": [],
        "searched_at": datetime.now().isoformat(),
    }


def _add_source(report: dict[str, Any], title: str, url: str):
    if not url:
        return
    if any(s["url"] == url for s in report["sources"]):
        return
    report["sources"].append({"title": title or url, "url": url})


def _lookup_google_books(code: str, report: dict[str, Any]):
    try:
        r = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": f"isbn:{code}"},
            headers={"User-Agent": USER_AGENT},
            timeout=HTTP_TIMEOUT,
        )
        if not r.ok:
            return
        items = r.json().get("items") or []
        if not items:
            return
        vol = items[0].get("volumeInfo") or {}
        sale = items[0].get("saleInfo") or {}
        title = vol.get("title", "")
        subtitle = vol.get("subtitle", "")
        full_title = f"{title} — {subtitle}" if subtitle else title
        authors = ", ".join(vol.get("authors") or [])
        publisher = vol.get("publisher", "")
        pub_date = vol.get("publishedDate", "")
        pages = vol.get("pageCount")
        lang = vol.get("language", "")
        desc = (vol.get("description") or "").strip()

        if full_title and not report["product_name"]:
            report["product_name"] = full_title
        if publisher and not report["brand"]:
            report["brand"] = publisher
        if not report["category_hint"]:
            report["category_hint"] = "Libri"
        specs = []
        if authors:
            specs.append(f"Autore: {authors}")
        if publisher:
            specs.append(f"Editore: {publisher}")
        if pub_date:
            specs.append(f"Anno: {pub_date}")
        if pages:
            specs.append(f"Pagine: {pages}")
        if lang:
            specs.append(f"Lingua: {lang.upper()}")
        report["specs"].extend(s for s in specs if s not in report["specs"])
        if desc and not report["summary"]:
            report["summary"] = desc[:600]
        list_price = sale.get("listPrice") or {}
        if list_price.get("currencyCode") == "EUR" and list_price.get("amount"):
            report["retail_price_eur"] = float(list_price["amount"])
        if vol.get("infoLink"):
            _add_source(report, "Google Books", vol["infoLink"])
        report["found"] = True
        report["providers_hit"].append("google_books")
    except Exception:
        pass


def _lookup_open_library(code: str, report: dict[str, Any]):
    try:
        r = requests.get(
            "https://openlibrary.org/api/books",
            params={"bibkeys": f"ISBN:{code}", "format": "json", "jscmd": "data"},
            headers={"User-Agent": USER_AGENT},
            timeout=HTTP_TIMEOUT,
        )
        if not r.ok:
            return
        book = r.json().get(f"ISBN:{code}")
        if not book:
            return
        if book.get("title") and not report["product_name"]:
            report["product_name"] = book["title"]
        publishers = [p.get("name") for p in (book.get("publishers") or []) if p.get("name")]
        authors = [a.get("name") for a in (book.get("authors") or []) if a.get("name")]
        if publishers and not report["brand"]:
            report["brand"] = publishers[0]
        if not report["category_hint"]:
            report["category_hint"] = "Libri"
        if authors:
            spec = f"Autore: {', '.join(authors)}"
            if spec not in report["specs"]:
                report["specs"].append(spec)
        if book.get("number_of_pages"):
            spec = f"Pagine: {book['number_of_pages']}"
            if spec not in report["specs"]:
                report["specs"].append(spec)
        if book.get("url"):
            _add_source(report, "Open Library", book["url"])
        report["found"] = True
        report["providers_hit"].append("open_library")
    except Exception:
        pass


def _lookup_upcitemdb(code: str, report: dict[str, Any]):
    try:
        r = requests.get(
            "https://api.upcitemdb.com/prod/trial/lookup",
            params={"upc": code},
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=HTTP_TIMEOUT,
        )
        if not r.ok:
            return
        items = r.json().get("items") or []
        if not items:
            return
        it = items[0]
        if it.get("title") and not report["product_name"]:
            report["product_name"] = str(it["title"]).strip()
        if it.get("brand") and not report["brand"]:
            report["brand"] = str(it["brand"]).strip()
        if it.get("model") and not report["model"]:
            report["model"] = str(it["model"]).strip()
        if it.get("category") and not report["category_hint"]:
            report["category_hint"] = str(it["category"]).strip()
        if it.get("description") and not report["summary"]:
            report["summary"] = str(it["description"]).strip()[:600]
        for field_label, key in (("Colore", "color"), ("Taglia/Dimensione", "size"), ("Peso", "weight")):
            val = (it.get(key) or "").strip()
            if val:
                s = f"{field_label}: {val}"
                if s not in report["specs"]:
                    report["specs"].append(s)
        offers = it.get("offers") or []
        eur_prices = [float(o["price"]) for o in offers if o.get("currency") == "EUR" and o.get("price")]
        if eur_prices and report["retail_price_eur"] is None:
            report["retail_price_eur"] = round(sum(eur_prices) / len(eur_prices), 2)
        for o in offers[:3]:
            if o.get("link"):
                _add_source(report, o.get("merchant") or "UPCitemdb", o["link"])
        report["found"] = True
        report["providers_hit"].append("upcitemdb")
    except Exception:
        pass


def _lookup_open_facts(code: str, report: dict[str, Any]):
    endpoints = [
        ("open_products_facts", f"https://world.openproductsfacts.org/api/v2/product/{code}.json"),
        ("open_beauty_facts", f"https://world.openbeautyfacts.org/api/v2/product/{code}.json"),
    ]
    for name, url in endpoints:
        try:
            r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=HTTP_TIMEOUT)
            if not r.ok:
                continue
            data = r.json()
            if data.get("status") != 1:
                continue
            prod = data.get("product") or {}
            title = prod.get("product_name_it") or prod.get("product_name") or ""
            brand = prod.get("brands") or ""
            qty = prod.get("quantity") or ""
            cats = prod.get("categories") or ""
            if title and not report["product_name"]:
                report["product_name"] = title.strip()
            if brand and not report["brand"]:
                report["brand"] = brand.split(",")[0].strip()
            if cats and not report["category_hint"]:
                report["category_hint"] = cats.split(",")[0].strip()
            if qty:
                s = f"Formato: {qty}"
                if s not in report["specs"]:
                    report["specs"].append(s)
            if prod.get("url"):
                _add_source(report, name.replace("_", " ").title(), prod["url"])
            report["found"] = True
            report["providers_hit"].append(name)
            break
        except Exception:
            continue


def lookup_barcode_databases(code: str, kind: str) -> dict[str, Any]:
    """Query free public barcode/ISBN databases and return a normalized report."""
    report = _empty_report(code, kind)
    if kind.startswith("ISBN"):
        _lookup_google_books(code, report)
        _lookup_open_library(code, report)
    else:
        _lookup_upcitemdb(code, report)
        _lookup_open_facts(code, report)
    return report


def _research_with_gemini_search(
    code: str,
    kind: str,
    db_report: dict[str, Any],
    api_key: str,
    model: str,
) -> dict[str, Any]:
    """Use Gemini with Google Search grounding to perform deep web research on a barcode."""
    if not api_key:
        return db_report

    client = genai.Client(api_key=api_key)
    known = (
        f"Dati già trovati nei database barcode: {json.dumps(db_report, ensure_ascii=False)}"
        if db_report.get("found")
        else "Nessun dato trovato nei database barcode gratuiti: fai una ricerca approfondita sul web."
    )
    prompt = f"""Cerca sul web in modo approfondito il codice a barre {kind}: "{code}".
{known}

Obiettivo: identificare esattamente il prodotto venduto in Italia/Europa associato a questo codice a barre.
Trova:
- nome completo del prodotto
- marca / editore
- codice modello o variante/taglia/formato
- categoria di prodotto
- prezzo di listino / nuovo orientativo in EUR (numero o null se non trovato)
- 4-8 specifiche tecniche o caratteristiche chiave reali (materiale, dimensioni, compatibilità, autore/pagine se libro, ml se cosmetico, ecc.)
- breve riassunto fattuale del prodotto (max 400 caratteri, in italiano)

Se il codice a barre non corrisponde con certezza a nessun prodotto, imposta "found": false senza inventare dati.
Rispondi SOLO con JSON valido (nessun markdown o testo fuori dal JSON):
{{"found": true, "product_name": "...", "brand": "...", "model": "...", "category_hint": "...", "retail_price_eur": 0.0, "specs": ["..."], "summary": "..."}}"""

    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                tools=[types.Tool(google_search=types.GoogleSearch())],
                max_output_tokens=1200,
            ),
        )
        raw = (response.text or "").strip()
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        # Extract JSON object even if model wraps prose around it
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end == -1:
            return db_report
        parsed = json.loads(raw[start : end + 1])

        merged = dict(db_report)
        merged["specs"] = list(db_report.get("specs") or [])
        merged["sources"] = list(db_report.get("sources") or [])
        merged["providers_hit"] = list(db_report.get("providers_hit") or [])

        if parsed.get("found"):
            merged["found"] = True
            for k in ("product_name", "brand", "model", "category_hint", "summary"):
                val = str(parsed.get(k) or "").strip()
                if val and (not merged.get(k) or len(val) > len(str(merged.get(k) or ""))):
                    merged[k] = val
            if parsed.get("retail_price_eur") not in (None, "", 0, 0.0):
                try:
                    merged["retail_price_eur"] = round(float(parsed["retail_price_eur"]), 2)
                except (TypeError, ValueError):
                    pass
            for s in parsed.get("specs") or []:
                s_clean = str(s).strip()
                if s_clean and s_clean not in merged["specs"]:
                    merged["specs"].append(s_clean)
            if "google_search" not in merged["providers_hit"]:
                merged["providers_hit"].append("google_search")

        # Extract real web grounding URLs if returned by Gemini
        try:
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                gm = getattr(candidates[0], "grounding_metadata", None)
                chunks = getattr(gm, "grounding_chunks", None) or []
                for ch in chunks[:6]:
                    web = getattr(ch, "web", None)
                    if web and getattr(web, "uri", None):
                        _add_source(merged, getattr(web, "title", "") or "Fonte web", web.uri)
        except Exception:
            pass

        merged["searched_at"] = datetime.now().isoformat()
        return merged
    except Exception:
        return db_report


def research_barcode(
    raw_code_or_folder: str,
    *,
    api_key: str = "",
    model: str = "gemini-3.8-flash",
) -> dict[str, Any] | None:
    """Detect barcode from folder/input, query structured databases, and enrich with Gemini Google Search."""
    detected = extract_barcode(raw_code_or_folder)
    if not detected:
        return None
    code, kind = detected
    db_report = lookup_barcode_databases(code, kind)
    return _research_with_gemini_search(code, kind, db_report, api_key=api_key, model=model)


def build_barcode_prompt_block(report: dict[str, Any] | None) -> str:
    """Format a barcode research report into clean context for Gemini listing generation."""
    if not report or not report.get("found"):
        return ""
    lines = [
        f"DATI VERIFICATI DAL CODICE A BARRE ({report.get('kind', 'BARCODE')} {report.get('barcode', '')}):",
    ]
    if report.get("product_name"):
        lines.append(f"- Prodotto ufficiale: {report['product_name']}")
    if report.get("brand"):
        lines.append(f"- Marca/Editore: {report['brand']}")
    if report.get("model"):
        lines.append(f"- Modello/Codice: {report['model']}")
    if report.get("category_hint"):
        lines.append(f"- Categoria indicativa: {report['category_hint']}")
    if report.get("retail_price_eur"):
        lines.append(f"- Prezzo di listino (nuovo): €{report['retail_price_eur']:.2f}")
    if report.get("specs"):
        lines.append("- Specifiche trovate:")
        for sp in report["specs"][:10]:
            lines.append(f"  * {sp}")
    if report.get("summary"):
        lines.append(f"- Riassunto ufficiale: {report['summary']}")
    lines.append(
        "Usa questi dati verificati per compilare marca, modello, specifiche e prezzo suggerito con precisione, "
        "ma verifica SEMPRE lo stato reale, la taglia, il colore e gli accessori effettivamente presenti guardando le FOTO."
    )
    return "\n".join(lines)
