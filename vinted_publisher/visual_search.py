"""Zero-Gemini-token visual photo search (external Google Lens + optional Vision/SerpApi/SearchAPI) & URL importer."""
from __future__ import annotations

import base64
import html
import io
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import quote, urlparse

from PIL import Image, ImageOps
import requests

from .barcode import (
    BARCODE_KINDS,
    _empty_report,
    _lookup_qr_url,
    classify_lookup_query,
    lookup_barcode_databases,
)
from .models import ListingData
from .templates import format_listing_title, merge_templates

VISUAL_SEARCH_TIMEOUT = 18

_CONDITION_PRICE_FACTORS: dict[str, float] = {
    "Nuovo con cartellino": 0.80,
    "Nuovo senza cartellino": 0.70,
    "Ottime condizioni": 0.60,
    "Buone condizioni": 0.45,
    "Discrete condizioni": 0.30,
}


def configured_visual_providers() -> list[str]:
    """Return configured in-app visual search providers in priority order."""
    providers: list[str] = []
    if os.getenv("GOOGLE_VISION_API_KEY", "").strip():
        providers.append("google_vision")
    if os.getenv("SERPAPI_API_KEY", "").strip():
        providers.append("serpapi")
    if os.getenv("SEARCHAPI_API_KEY", "").strip():
        providers.append("searchapi")
    return providers


def build_external_lens_urls(public_image_url: str) -> dict[str, str]:
    """Build external reverse-image search URLs pointing to a signed public image URL."""
    encoded = quote(public_image_url, safe="")
    return {
        "google_lens": f"https://lens.google.com/uploadbyurl?url={encoded}",
        "bing": f"https://www.bing.com/images/search?view=detailv2&iss=sbi&q=imgurl:{encoded}",
        "yandex": f"https://yandex.com/images/search?rpt=imageview&url={encoded}",
    }


def _clean_text(raw: Any) -> str:
    txt = html.unescape(str(raw or ""))
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _extract_price_str(val: Any) -> str | None:
    if isinstance(val, dict):
        v = val.get("value") or val.get("extracted_value")
        return str(v).strip() if v not in (None, "") else None
    if val not in (None, ""):
        return str(val).strip()
    return None


def _ensure_public_lens_url(url: str | None) -> str:
    candidate = (url or "").strip()
    if not candidate:
        raise ValueError("URL immagine pubblico mancante per il provider selezionato.")
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        raise ValueError("URL immagine non valido.")
    if host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.startswith("127."):
        raise ValueError(
            "SerpApi/SearchAPI richiedono un URL HTTPS pubblico dell'immagine (es. server Oracle con Tailscale Funnel). "
            "Usa GOOGLE_VISION_API_KEY per upload diretto anche in locale."
        )
    return candidate


def _dedupe_matches(matches: list[dict[str, Any]], limit: int = 12) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in matches:
        raw_url = str(m.get("url") or "").strip()
        if not raw_url.startswith(("http://", "https://")):
            continue
        norm_url = raw_url.rstrip("/")
        if norm_url in seen:
            continue
        seen.add(norm_url)
        title = _clean_text(m.get("title") or "") or (urlparse(raw_url).netloc or raw_url)
        source = _clean_text(m.get("source") or "") or (urlparse(raw_url).netloc or "")
        thumb = str(m.get("thumbnail") or "").strip() or None
        if thumb and not thumb.startswith(("http://", "https://")):
            thumb = None
        out.append(
            {
                "title": title[:180],
                "url": raw_url,
                "source": source[:80],
                "price": _extract_price_str(m.get("price")),
                "thumbnail": thumb,
            }
        )
        if len(out) >= limit:
            break
    return out


def _encode_photo_for_vision(photo_path: Path) -> str:
    with Image.open(photo_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img).convert("RGB")
        if max(img.size) > 1024:
            img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _search_google_vision(photo_path: Path, api_key: str) -> dict[str, Any]:
    b64 = _encode_photo_for_vision(photo_path)
    payload = {
        "requests": [
            {
                "image": {"content": b64},
                "features": [{"type": "WEB_DETECTION", "maxResults": 10}],
            }
        ]
    }
    resp = requests.post(
        "https://vision.googleapis.com/v1/images:annotate",
        params={"key": api_key},
        json=payload,
        timeout=VISUAL_SEARCH_TIMEOUT,
    )
    if not resp.ok:
        raise RuntimeError(f"Google Vision API HTTP {resp.status_code}: {resp.text[:200]}")

    body = resp.json()
    responses = body.get("responses") or []
    first = responses[0] if responses else {}
    if isinstance(first, dict) and first.get("error"):
        err = first["error"]
        raise RuntimeError(err.get("message") or "Errore Google Vision API.")

    wd = (first.get("webDetection") or {}) if isinstance(first, dict) else {}
    best_guesses = [
        _clean_text(g.get("label"))
        for g in (wd.get("bestGuessLabels") or [])
        if isinstance(g, dict) and _clean_text(g.get("label"))
    ]
    entities = []
    for ent in (wd.get("webEntities") or [])[:8]:
        if not isinstance(ent, dict):
            continue
        desc = _clean_text(ent.get("description"))
        if desc:
            entities.append({"description": desc, "score": ent.get("score")})

    raw_matches: list[dict[str, Any]] = []
    for page in wd.get("pagesWithMatchingImages") or []:
        if not isinstance(page, dict):
            continue
        url = str(page.get("url") or "").strip()
        if not url:
            continue
        imgs = page.get("fullMatchingImages") or page.get("partialMatchingImages") or []
        thumb = ""
        if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
            thumb = str(imgs[0].get("url") or "").strip()
        raw_matches.append(
            {
                "title": page.get("pageTitle") or "",
                "url": url,
                "source": urlparse(url).netloc,
                "price": None,
                "thumbnail": thumb or None,
            }
        )

    return {
        "provider": "google_vision",
        "best_guesses": best_guesses[:8],
        "entities": entities[:8],
        "matches": _dedupe_matches(raw_matches),
    }


def _search_serpapi(public_image_url: str, api_key: str) -> dict[str, Any]:
    url = _ensure_public_lens_url(public_image_url)
    resp = requests.get(
        "https://serpapi.com/search.json",
        params={
            "engine": "google_lens",
            "url": url,
            "hl": "it",
            "country": "it",
            "api_key": api_key,
        },
        timeout=VISUAL_SEARCH_TIMEOUT,
    )
    if not resp.ok:
        raise RuntimeError(f"SerpApi HTTP {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    if data.get("error"):
        raise RuntimeError(str(data["error"]))

    best_guesses: list[str] = []
    kg = data.get("knowledge_graph")
    if isinstance(kg, dict):
        kg_title = _clean_text(kg.get("title"))
        if kg_title:
            best_guesses.append(kg_title)
        kg_sub = _clean_text(kg.get("subtitle"))
        if kg_sub and kg_sub not in best_guesses:
            best_guesses.append(kg_sub)
    elif isinstance(kg, list):
        for node in kg[:4]:
            if isinstance(node, dict) and _clean_text(node.get("title")):
                best_guesses.append(_clean_text(node.get("title")))

    raw_matches: list[dict[str, Any]] = []
    for item in data.get("visual_matches") or []:
        if not isinstance(item, dict):
            continue
        raw_matches.append(
            {
                "title": item.get("title") or "",
                "url": item.get("link") or item.get("url") or "",
                "source": item.get("source") or "",
                "price": item.get("price"),
                "thumbnail": item.get("thumbnail"),
            }
        )

    return {
        "provider": "serpapi",
        "best_guesses": best_guesses[:8],
        "entities": [],
        "matches": _dedupe_matches(raw_matches),
    }


def _search_searchapi(public_image_url: str, api_key: str) -> dict[str, Any]:
    url = _ensure_public_lens_url(public_image_url)
    resp = requests.get(
        "https://www.searchapi.io/api/v1/search",
        params={
            "engine": "google_lens",
            "url": url,
            "hl": "it",
            "gl": "it",
            "api_key": api_key,
        },
        timeout=VISUAL_SEARCH_TIMEOUT,
    )
    if not resp.ok:
        raise RuntimeError(f"SearchAPI HTTP {resp.status_code}: {resp.text[:200]}")

    data = resp.json()
    if data.get("error"):
        raise RuntimeError(str(data["error"]))

    raw_matches: list[dict[str, Any]] = []
    for item in data.get("visual_matches") or []:
        if not isinstance(item, dict):
            continue
        raw_matches.append(
            {
                "title": item.get("title") or "",
                "url": item.get("link") or item.get("url") or "",
                "source": item.get("source") or "",
                "price": item.get("price"),
                "thumbnail": item.get("thumbnail"),
            }
        )

    return {
        "provider": "searchapi",
        "best_guesses": [],
        "entities": [],
        "matches": _dedupe_matches(raw_matches),
    }


def search_photo_visually(
    photo_path: Path,
    *,
    public_image_url: str | None = None,
    provider: str | None = None,
) -> dict[str, Any]:
    """Perform a 0-Gemini-token reverse image search using the chosen or first configured provider."""
    available = configured_visual_providers()
    chosen = (provider or "").strip().lower() or (available[0] if available else "")
    if not chosen:
        raise ValueError(
            "Nessun provider di ricerca visiva in-app configurato (GOOGLE_VISION_API_KEY, SERPAPI_API_KEY o SEARCHAPI_API_KEY)."
        )
    if chosen not in {"google_vision", "serpapi", "searchapi"}:
        raise ValueError(f"Provider ricerca visiva non supportato: {chosen}")
    if chosen not in available:
        raise ValueError(f"Provider '{chosen}' non configurato nelle variabili d'ambiente (.env).")

    if chosen == "google_vision":
        return _search_google_vision(photo_path, os.getenv("GOOGLE_VISION_API_KEY", "").strip())
    if chosen == "serpapi":
        return _search_serpapi(public_image_url or "", os.getenv("SERPAPI_API_KEY", "").strip())
    return _search_searchapi(public_image_url or "", os.getenv("SEARCHAPI_API_KEY", "").strip())


def fetch_product_metadata_zero_token(raw_input: str) -> dict[str, Any]:
    """Fetch product metadata from a URL or barcode (EAN/ISBN/UPC) without consuming Gemini tokens."""
    raw = (raw_input or "").strip()
    if not raw:
        return _empty_report("", "UNKNOWN")

    low = raw.lower()
    if low.startswith(("http://", "https://")) or (low.startswith("www.") and " " not in raw):
        url = raw if low.startswith(("http://", "https://")) else f"https://{raw}"
        report = _empty_report(url, "QR_URL")
        _lookup_qr_url(url, report)
        return report

    classified = classify_lookup_query(raw, allow_generic=False)
    if classified:
        query, kind = classified
        if kind in BARCODE_KINDS:
            return lookup_barcode_databases(query, kind)
        if kind == "QR_URL":
            report = _empty_report(query, "QR_URL")
            _lookup_qr_url(query, report)
            return report

    return _empty_report(raw, "UNKNOWN")


def _truncate_title(text: str, limit: int = 80) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(" -–|,.:;")


def _guess_product_type(text: str, tpl_cfg: dict[str, Any]) -> str:
    low = text.lower()
    for pt in tpl_cfg.get("product_types") or []:
        pid = str(pt.get("id") or "").strip()
        if not pid or pid == "generico":
            continue
        keywords = [kw.strip().lower() for kw in str(pt.get("keywords") or "").split(",") if kw.strip()]
        if any(re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", low) for kw in keywords):
            return pid
    return ""


def _extract_spec_value(specs: list[str], prefix: str) -> str:
    low_pref = prefix.lower()
    for s in specs:
        if s.lower().startswith(low_pref):
            return s[len(prefix) :].strip()
    return ""


def build_listing_from_report(
    report: dict[str, Any],
    *,
    templates: dict[str, Any] | None = None,
    existing: ListingData | None = None,
    forced_product_type: str | None = None,
    overwrite: bool = True,
) -> ListingData:
    """Compile a clean Italian Vinted ListingData locally from a product report (0 Gemini tokens)."""
    tpl_cfg = merge_templates(templates)
    raw_name = _clean_text(report.get("product_name") or "")
    brand = _clean_text(report.get("brand") or "")
    summary = _clean_text(report.get("summary") or "")
    cat_hint = _clean_text(report.get("category_hint") or "")
    specs = [str(s).strip() for s in (report.get("specs") or []) if str(s).strip()]

    condition = (existing.condition if existing and existing.condition else "Ottime condizioni")
    gender = (existing.gender if existing else "")
    photo_order = list(existing.photo_order) if existing and existing.photo_order else []
    category_path = list(existing.category_path) if existing and existing.category_path else []

    composed_title = format_listing_title(
        raw_name or (existing.title if existing else "") or "Prodotto",
        brand,
        title_pattern=tpl_cfg.get("title_pattern"),
        gender=gender,
        use_emoji=bool(tpl_cfg.get("use_emoji", False)),
        max_len=80,
    )
    computed_title = composed_title or "Prodotto"

    final_title = computed_title if (overwrite or not existing or not existing.title) else existing.title
    final_brand = (brand or (existing.brand if existing else "")) if overwrite else ((existing.brand if existing else "") or brand)

    spec_size = _extract_spec_value(specs, "Formato/Taglia:")
    if not spec_size:
        m_size = re.search(r"\b(\d{2,4})\s?(ml|g|cl|l)\b", f"{raw_name} {summary}", re.IGNORECASE)
        if m_size:
            spec_size = f"{m_size.group(1)} {m_size.group(2).lower()}"
    final_size = (spec_size or (existing.size if existing else "")) if overwrite else ((existing.size if existing else "") or spec_size)

    spec_color = _extract_spec_value(specs, "Colore:")
    final_color = (spec_color or (existing.color if existing else "")) if overwrite else ((existing.color if existing else "") or spec_color)

    spec_material = _extract_spec_value(specs, "Materiale:")
    final_material = (spec_material or (existing.material if existing else "")) if overwrite else ((existing.material if existing else "") or spec_material)

    combined_text = " ".join(p for p in (raw_name, brand, cat_hint, summary) if p)
    guessed_type = _guess_product_type(combined_text, tpl_cfg)
    final_product_type = (
        (forced_product_type or "").strip()
        or guessed_type
        or (existing.product_type if existing else "")
        or "generico"
    )

    retail = report.get("retail_price_eur")
    final_price = existing.price if existing else 0.0
    if retail not in (None, "", 0, 0.0) and (overwrite or not final_price):
        try:
            factor = _CONDITION_PRICE_FACTORS.get(condition, 0.60)
            final_price = round(float(retail) * factor, 2)
        except (TypeError, ValueError):
            pass

    # Format clean Italian description following configured pattern & footer
    desc_blocks: list[str] = [composed_title]
    if summary and summary.lower() != raw_name.lower():
        desc_blocks.append(summary[:550])

    useful_specs = [
        s for s in specs if not s.lower().startswith("url destinazione:")
    ][:6]
    if useful_specs:
        desc_blocks.append("\n".join(f"- {s}" for s in useful_specs))

    desc_blocks.append(f"Condizione: {condition}.")
    footer = str(tpl_cfg.get("footer") or "").strip()
    if footer:
        desc_blocks.append(footer)

    computed_description = "\n\n".join(block for block in desc_blocks if block.strip())
    final_description = (
        computed_description
        if (overwrite or not existing or not existing.description)
        else existing.description
    )

    return ListingData(
        title=final_title,
        description=final_description,
        category_path=category_path,
        brand=final_brand,
        size=final_size,
        condition=condition,
        color=final_color,
        material=final_material,
        gender=gender,
        price=float(final_price or 0.0),
        photo_order=photo_order,
        product_type=final_product_type,
    )
