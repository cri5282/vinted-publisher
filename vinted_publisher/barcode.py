"""Deep product lookup: barcodes (EAN/UPC/ISBN/GS1), QR URLs/codes, product names, and Gemini Search grounding."""
from __future__ import annotations

from datetime import datetime
import html
import ipaddress
import json
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

from google import genai
from google.genai import types
import requests

HTTP_TIMEOUT = 10
USER_AGENT = "vinted-publisher/0.3 (+https://github.com/cri5282/vinted-publisher)"

BARCODE_KINDS = {"EAN-13", "EAN-8", "UPC-A", "GTIN-14", "ISBN-13", "ISBN-10", "BARCODE"}

_GENERIC_FOLDER_RE = re.compile(
    r"^(?:(?:capo|qr|senza-etichetta|no-code)-\d{8}-\d{6}(?:-\d+)?|"
    r"(?:nuova[\s_-]*cartella|new[\s_-]*folder|untitled|senza[\s_-]*titolo|"
    r"senza[\s_-]*etichetta|senza[\s_-]*codice|no[\s_-]*code|"
    r"foto|photos|immagini|images|img|dcim|camera|vinted|prodotto|articolo|capo|item|test)(?:[\s_-]*\d+)?)$",
    re.IGNORECASE,
)


def _gtin14_to_barcode(gtin14: str) -> tuple[str, str]:
    if gtin14.startswith("0"):
        gtin13 = gtin14[1:]
        kind = "ISBN-13" if gtin13.startswith(("978", "979")) else "EAN-13"
        return gtin13, kind
    return gtin14, "GTIN-14"


def extract_barcode(text: str | None) -> tuple[str, str] | None:
    """Extract a barcode (EAN-13, EAN-8, UPC-A, GTIN-14, ISBN-10/13, GS1 AI 01) from a folder name or string."""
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

    # GS1 AI (01) / /01/ / _01_ / leading 01 + 14-digit GTIN
    gs1_sep = re.search(r"(?:^|[\(\/_-])01[\)\/_-]?(\d{14})(?:$|[^\d])", text.strip())
    if gs1_sep:
        return _gtin14_to_barcode(gs1_sep.group(1))
    gs1_compact = re.match(r"^01(\d{14})(?:(?:21|10|17|11|15|30|37).*)?$", cleaned)
    if gs1_compact and len(cleaned) >= 16:
        return _gtin14_to_barcode(gs1_compact.group(1))

    # Try extracting an embedded 12-13 digit barcode inside a descriptive folder name
    # Require a valid GS1 modulo-10 check digit so timestamps/lot numbers (e.g. C-202510241003-186354) are never false positives
    for match in re.finditer(r"(?<!\d)(\d{13}|\d{12})(?!\d)", text):
        code = match.group(1)
        if not _valid_gtin_check_digit(code):
            continue
        if len(code) == 13 and (code.startswith("978") or code.startswith("979")):
            return code, "ISBN-13"
        return code, "EAN-13" if len(code) == 13 else "UPC-A"

    return None


def _valid_gtin_check_digit(code: str) -> bool:
    """Validate standard GS1 modulo-10 check digit for EAN-8 / UPC-A (12) / EAN-13 / GTIN-14."""
    if not code.isdigit() or len(code) not in (8, 12, 13, 14):
        return False
    digits = [int(ch) for ch in code]
    check = digits[-1]
    body = digits[:-1]
    # Weights alternate 3, 1 starting from the rightmost digit of body
    total = sum(d * (3 if idx % 2 == 0 else 1) for idx, d in enumerate(reversed(body)))
    return ((10 - (total % 10)) % 10) == check


def _valid_isbn10(code: str) -> bool:
    total = 0
    for i, ch in enumerate(code):
        val = 10 if ch == "X" else int(ch)
        total += val * (10 - i)
    return total % 11 == 0


def classify_lookup_query(text: str | None, *, allow_generic: bool = False) -> tuple[str, str] | None:
    """Classify a folder name, QR payload, or manual query into (normalized_query, kind)."""
    raw = (text or "").strip()
    if not raw:
        return None

    # 1. Classic barcodes (EAN / ISBN / UPC / GTIN / GS1)
    bc = extract_barcode(raw)
    if bc:
        return bc

    # 2. Full QR URL
    if raw.lower().startswith(("http://", "https://")):
        parsed = urlparse(raw)
        if parsed.netloc and "." in parsed.netloc:
            return raw, "QR_URL"
    if raw.lower().startswith("www.") and "/" in raw and " " not in raw:
        return f"https://{raw}", "QR_URL"

    # 3. Explicit QR / SKU / Model code
    prefix_match = re.match(r"^(?:qr|qrcode|sku|ref|mpn|asin|cod|mod)[:_\-\s]+(.+)$", raw, flags=re.IGNORECASE)
    if prefix_match:
        val = prefix_match.group(1).strip()
        if len(val) >= 2:
            return val, "QR_CODE"

    if " " not in raw and re.search(r"(?:^www\.|\.(?:com|it|eu|org|net|co|de|fr|es|uk)[_\-/])", raw, re.IGNORECASE):
        return raw, "QR_CODE"

    if any(ch in raw for ch in ("=", "{", "|")):
        return raw[:300], "QR_CODE"

    if (
        " " not in raw
        and len(raw) >= 4
        and re.fullmatch(r"[A-Za-z0-9._/\-]+", raw)
        and re.search(r"[A-Za-z]", raw)
        and len(re.findall(r"\d", raw)) >= 2
    ):
        is_auto_folder = bool(re.fullmatch(r"(?:capo|qr|senza-etichetta|no-code)-\d{8}-\d{6}(?:-\d+)?", raw, re.IGNORECASE))
        if is_auto_folder and not allow_generic:
            return None
        # Distinguish compact SKU/model codes (WH-1000XM5, DZ5485-612, B09XS7JWHH) from multi-word slugs (sony_wh-1000xm5_nero)
        tokens = [t for t in re.split(r"[-_]", raw) if t]
        alpha_words = [t for t in tokens if t.isalpha() and len(t) >= 3]
        if not is_auto_folder and len(alpha_words) < 2:
            return raw, "QR_CODE"

    # 4. Product name (either natural text or folder slug)
    if not allow_generic:
        if _GENERIC_FOLDER_RE.fullmatch(raw):
            return None
        if len(re.sub(r"[^A-Za-z0-9àèéìòùÀÈÉÌÒÙ]", "", raw)) < 3:
            return None
    elif len(raw) < 2:
        return None

    normalized = raw.replace("_", " ")
    normalized = re.sub(r"(?<=[A-Za-zàèéìòùÀÈÉÌÒÙ])-(?=[A-Za-zàèéìòùÀÈÉÌÒÙ])", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if len(normalized) < 2:
        return None
    if not allow_generic and len(re.sub(r"[^A-Za-z0-9àèéìòùÀÈÉÌÒÙ]", "", normalized)) < 3:
        return None
    return normalized, "PRODUCT_NAME"


def _empty_report(code: str, kind: str) -> dict[str, Any]:
    return {
        "barcode": code,
        "query": code,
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


def _is_safe_public_url(url: str) -> bool:
    """Ensure URL targets http(s) on a globally routable public IP (SSRF protection)."""
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname == "localhost" or hostname.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        ip = ipaddress.ip_address(hostname)
        return bool(ip.is_global and not ip.is_multicast)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            return False
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def _extract_meta(html_text: str, key: str) -> str:
    patterns = [
        rf'<meta[^>]+(?:property|name)=["\']{re.escape(key)}["\'][^>]+content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{re.escape(key)}["\']',
    ]
    for pat in patterns:
        m = re.search(pat, html_text, re.IGNORECASE)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _iter_ld_objects(obj: Any):
    if isinstance(obj, dict):
        yield obj
        if isinstance(obj.get("@graph"), list):
            for child in obj["@graph"]:
                yield from _iter_ld_objects(child)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_ld_objects(item)


def _lookup_qr_url(url: str, report: dict[str, Any]):
    """Safely fetch metadata from a public QR URL (following validated public redirects only)."""
    current = url
    resp: requests.Response | None = None
    try:
        for _ in range(5):
            if not _is_safe_public_url(current):
                return
            r = requests.get(
                current,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml",
                    "Accept-Language": "it-IT,it;q=0.9,en;q=0.8",
                },
                timeout=8,
                allow_redirects=False,
                stream=True,
            )
            if 300 <= r.status_code < 400 and r.headers.get("location"):
                next_url = urljoin(current, r.headers["location"])
                r.close()
                current = next_url
                continue
            resp = r
            break

        if resp is None:
            return

        _add_source(report, urlparse(current).netloc or "Link QR", current)
        if current != url:
            spec = f"URL destinazione: {current}"
            if spec not in report["specs"]:
                report["specs"].append(spec)

        ctype = (resp.headers.get("content-type") or "").lower()
        if not resp.ok or ("html" not in ctype and "xml" not in ctype and ctype != ""):
            resp.close()
            return

        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=16384):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= 512 * 1024:
                break
        resp.close()
        raw_bytes = b"".join(chunks)
        body = raw_bytes.decode(resp.encoding or "utf-8", errors="ignore")

        extracted_any = False
        # Parse JSON-LD Product / Book nodes if present
        for match in re.finditer(
            r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            body,
            re.IGNORECASE | re.DOTALL,
        ):
            try:
                parsed_ld = json.loads(match.group(1).strip())
            except Exception:
                continue
            for node in _iter_ld_objects(parsed_ld):
                ntype = node.get("@type")
                types_list = [ntype] if isinstance(ntype, str) else (ntype if isinstance(ntype, list) else [])
                if not any(t in {"Product", "Book", "IndividualProduct"} for t in types_list):
                    continue
                if node.get("name") and not report["product_name"]:
                    report["product_name"] = html.unescape(str(node["name"])).strip()
                    extracted_any = True
                brand_val = node.get("brand")
                if isinstance(brand_val, dict):
                    brand_val = brand_val.get("name")
                if brand_val and not report["brand"]:
                    report["brand"] = html.unescape(str(brand_val)).strip()
                    extracted_any = True
                sku = node.get("mpn") or node.get("sku")
                if sku and not report["model"]:
                    report["model"] = str(sku).strip()
                if node.get("description") and not report["summary"]:
                    raw_desc = html.unescape(str(node["description"]))
                    clean_desc = re.sub(r"<[^>]+>", " ", raw_desc)
                    clean_desc = re.sub(r"\s+", " ", clean_desc).strip()
                    if clean_desc:
                        report["summary"] = clean_desc[:600]
                        extracted_any = True
                cat_val = node.get("category")
                if isinstance(cat_val, list):
                    cat_val = " > ".join(str(x).strip() for x in cat_val if x)
                if cat_val and not report["category_hint"]:
                    report["category_hint"] = html.unescape(str(cat_val)).strip()[:120]
                for field_key, label in (
                    ("color", "Colore"),
                    ("material", "Materiale"),
                    ("size", "Formato/Taglia"),
                ):
                    fval = node.get(field_key)
                    if isinstance(fval, dict):
                        fval = fval.get("name")
                    elif isinstance(fval, list):
                        fval = ", ".join(str(x).strip() for x in fval if x)
                    if fval:
                        fstr = html.unescape(str(fval)).strip()
                        if fstr:
                            spec_line = f"{label}: {fstr}"
                            if spec_line not in report["specs"]:
                                report["specs"].append(spec_line)
                offers = node.get("offers")
                if isinstance(offers, list) and offers:
                    offers = offers[0]
                if isinstance(offers, dict):
                    raw_price = offers.get("price") or offers.get("lowPrice")
                    if offers.get("priceCurrency") == "EUR" and raw_price and report["retail_price_eur"] is None:
                        try:
                            report["retail_price_eur"] = round(float(str(raw_price).replace(",", ".")), 2)
                        except ValueError:
                            pass
                gtin = node.get("gtin13") or node.get("gtin") or node.get("gtin12") or node.get("isbn")
                if gtin:
                    bc = extract_barcode(str(gtin))
                    if bc:
                        report["barcode"] = bc[0]
                        db_sub = lookup_barcode_databases(bc[0], bc[1])
                        if db_sub.get("found"):
                            for k in ("product_name", "brand", "model", "category_hint", "summary"):
                                if db_sub.get(k) and not report.get(k):
                                    report[k] = db_sub[k]
                            if db_sub.get("retail_price_eur") and report["retail_price_eur"] is None:
                                report["retail_price_eur"] = db_sub["retail_price_eur"]
                            for s in db_sub.get("specs") or []:
                                if s not in report["specs"]:
                                    report["specs"].append(s)

        # OpenGraph / HTML <title> fallback
        og_title = _extract_meta(body, "og:title")
        if og_title and not report["product_name"]:
            report["product_name"] = og_title
            extracted_any = True
        if not report["product_name"]:
            tm = re.search(r"<title[^>]*>(.*?)</title>", body, re.IGNORECASE | re.DOTALL)
            if tm:
                title_text = re.sub(r"\s+", " ", html.unescape(tm.group(1))).strip()
                if title_text:
                    report["product_name"] = title_text[:180]
                    extracted_any = True

        og_desc = _extract_meta(body, "og:description") or _extract_meta(body, "description")
        if og_desc and not report["summary"]:
            report["summary"] = og_desc[:600]
            extracted_any = True

        og_brand = _extract_meta(body, "product:brand") or _extract_meta(body, "og:brand")
        if og_brand and not report["brand"]:
            report["brand"] = og_brand

        p_amt = _extract_meta(body, "product:price:amount")
        p_cur = _extract_meta(body, "product:price:currency")
        if p_amt and p_cur.upper() == "EUR" and report["retail_price_eur"] is None:
            try:
                report["retail_price_eur"] = round(float(p_amt.replace(",", ".")), 2)
            except ValueError:
                pass

        if extracted_any:
            report["found"] = True
            report["providers_hit"].append("qr_url_fetch")
    except Exception:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass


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
    """Use Gemini with Google Search grounding to perform deep web research on a barcode, QR, or product name."""
    if not api_key:
        return db_report

    client = genai.Client(api_key=api_key)
    known = (
        f"Dati già estratti dai database/link: {json.dumps(db_report, ensure_ascii=False)}"
        if db_report.get("found") or db_report.get("sources")
        else "Nessun dato pre-estratto: fai una ricerca approfondita sul web."
    )

    if kind == "QR_URL":
        lead = f'Analizza e ricerca sul web il prodotto collegato a questo link / QR code: "{code}".'
        uncertainty = 'Se il link o il contenuto non identifica alcun prodotto reale, imposta "found": false senza inventare dati.'
    elif kind == "QR_CODE":
        lead = f'Cerca sul web in modo approfondito questo codice prodotto / SKU / contenuto QR: "{code}".'
        uncertainty = 'Se il codice non corrisponde con certezza a nessun prodotto, imposta "found": false senza inventare dati.'
    elif kind == "PRODUCT_NAME":
        lead = f'Cerca sul web in modo approfondito questo prodotto: "{code}".'
        uncertainty = 'Trova modello esatto, marca, specifiche tecniche reali e prezzo di listino tipico in Italia/Europa. Non inventare codici seriali o dati non verificati; imposta "found": false solo se la stringa è incomprensibile o priva di senso.'
    else:
        lead = f'Cerca sul web in modo approfondito il codice a barre {kind}: "{code}".'
        uncertainty = 'Se il codice a barre non corrisponde con certezza a nessun prodotto, imposta "found": false senza inventare dati.'

    prompt = f"""{lead}
{known}

Obiettivo: identificare esattamente il prodotto venduto in Italia/Europa associato a questo riferimento.
Trova:
- nome completo del prodotto
- marca / editore
- codice modello o variante/taglia/formato
- categoria di prodotto
- prezzo di listino / nuovo orientativo in EUR (numero o null se non trovato)
- 4-8 specifiche tecniche o caratteristiche chiave reali (materiale, dimensioni, compatibilità, autore/pagine se libro, ml se cosmetico, ecc.)
- breve riassunto fattuale del prodotto (max 400 caratteri, in italiano)

{uncertainty}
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


def research_product(
    raw_input: str,
    *,
    api_key: str = "",
    model: str = "gemini-3.8-flash",
    allow_generic: bool = False,
    force_web: bool = False,
) -> dict[str, Any] | None:
    """Unified product research from barcode, QR URL/code, SKU/model, or product name."""
    classified = classify_lookup_query(raw_input, allow_generic=allow_generic)
    if not classified:
        return None
    query, kind = classified
    if kind in BARCODE_KINDS:
        report = lookup_barcode_databases(query, kind)
        # Token-saving shortcut: if free open DBs already returned rich product data, skip Gemini Search
        if (
            not force_web
            and report.get("found")
            and report.get("product_name")
            and report.get("brand")
            and (report.get("specs") or report.get("summary"))
        ):
            return report
    elif kind == "QR_URL":
        report = _empty_report(query, kind)
        _lookup_qr_url(query, report)
        if (
            not force_web
            and report.get("found")
            and report.get("product_name")
            and report.get("summary")
        ):
            return report
    else:
        report = _empty_report(query, kind)
    return _research_with_gemini_search(query, kind, report, api_key=api_key, model=model)


def build_barcode_prompt_block(report: dict[str, Any] | None) -> str:
    """Format a product/barcode/QR research report into clean context for Gemini listing generation."""
    if not report or not report.get("found"):
        return ""
    query = report.get("query") or report.get("barcode") or ""
    kind = report.get("kind", "BARCODE")
    if kind == "QR_URL":
        header = f"DATI RICAVATI DAL LINK / QR CODE ({query}):"
    elif kind == "QR_CODE":
        header = f"DATI RICAVATI DAL CODICE PRODOTTO / QR ({query}):"
    elif kind == "PRODUCT_NAME":
        header = f'DATI RICERCA WEB PRODOTTO ("{query}"):'
    else:
        header = f"DATI VERIFICATI DAL CODICE A BARRE ({kind} {query}):"

    lines = [header]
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
