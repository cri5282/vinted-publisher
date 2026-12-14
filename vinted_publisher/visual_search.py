"""Zero-Gemini-token visual photo search (external Google Lens + optional Vision/SerpApi/SearchAPI) & URL importer."""
from __future__ import annotations

import base64
from datetime import datetime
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
from .media import ordered_photos
from .models import ListingData
from .templates import merge_templates

VISUAL_SEARCH_TIMEOUT = 18

_LOW_VALUE_DOMAINS = {
    "pinterest.com",
    "pinterest.it",
    "pin.it",
    "instagram.com",
    "facebook.com",
    "fb.com",
    "tiktok.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "youtu.be",
    "reddit.com",
    "tumblr.com",
    "flickr.com",
    "shutterstock.com",
    "istockphoto.com",
    "gettyimages.com",
    "alamy.com",
    "dreamstime.com",
    "google.com",
    "gstatic.com",
    "googleusercontent.com",
}

_PREFERRED_ECOMMERCE_HINTS = (
    "amazon.",
    "zalando.",
    "yoox.",
    "farfetch.",
    "ssense.",
    "asos.",
    "luisaviaroma.",
    "zara.",
    "hm.com",
    "mango.",
    "bershka.",
    "pullandbear.",
    "uniqlo.",
    "nike.",
    "adidas.",
    "stoneisland.",
    "ralphlauren.",
    "carhartt",
    "northface.",
    "patagonia.",
    "sephora.",
    "douglas.",
    "notino.",
    "marionnaud.",
    "pinalli.",
    "ibs.it",
    "feltrinelli.",
    "mondadoristore.",
    "hoepli.",
    "libraccio.",
    "decathlon.",
    "mediaworld.",
    "unieuro.",
    "euronics.",
    "lego.",
    "vinted.",
    "vestiairecollective.",
    "depop.",
    "grailed.",
    "ebay.",
    "subito.it",
    "etsy.",
)

_BARE_IMAGE_URL_RE = re.compile(r"\.(?:jpe?g|png|webp|gif|bmp|svg)(?:\?.*)?$", re.IGNORECASE)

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


def _domain_of(url: str) -> str:
    host = (urlparse(url or "").hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def is_low_value_match(match: dict[str, Any]) -> bool:
    """Return True if a visual match points to social media, stock libraries, or bare image files."""
    url = str(match.get("url") or "").strip()
    if not url:
        return True
    host = _domain_of(url)
    if not host:
        return True
    if any(host == d or host.endswith(f".{d}") for d in _LOW_VALUE_DOMAINS):
        return True
    clean_url = url.split("#", 1)[0]
    if _BARE_IMAGE_URL_RE.search(clean_url):
        return True
    return False


def parse_price_eur(raw: Any) -> float | None:
    """Extract a plausible positive EUR float from strings like '€ 120,00' or '1.250,00 EUR'."""
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val, 2) if 0 < val <= 50000 else None
    s = _extract_price_str(raw) if isinstance(raw, dict) else str(raw).strip()
    if not s:
        return None
    m_eu = re.search(r"(\d{1,3}(?:\.\d{3})+,\d{1,2})", s)
    if m_eu:
        num_s = m_eu.group(1).replace(".", "").replace(",", ".")
    else:
        m_us = re.search(r"(\d{1,3}(?:,\d{3})+\.\d{1,2})", s)
        if m_us:
            num_s = m_us.group(1).replace(",", "")
        else:
            m_plain = re.search(r"(\d+(?:[.,]\d{1,2})?)", s)
            if not m_plain:
                return None
            num_s = m_plain.group(1).replace(",", ".")
    try:
        val = float(num_s)
    except ValueError:
        return None
    return round(val, 2) if 0 < val <= 50000 else None


def rank_visual_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank visual search matches so priced Italian/known e-commerce pages come before social/noise."""
    scored: list[tuple[float, dict[str, Any]]] = []
    for idx, m in enumerate(matches):
        url = str(m.get("url") or "").strip()
        host = _domain_of(url)
        title = str(m.get("title") or "").strip()
        score = -0.2 * idx
        if is_low_value_match(m):
            score -= 100.0
        if parse_price_eur(m.get("price")) is not None or bool(m.get("price")):
            score += 40.0
        if any(hint in host for hint in _PREFERRED_ECOMMERCE_HINTS):
            score += 25.0
        if host.endswith(".it") or "/it/" in url.lower():
            score += 15.0
        if len(title) >= 15:
            score += 10.0
        scored.append((score, dict(m)))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [m for _, m in scored]


def has_usable_product_matches(result: dict[str, Any]) -> bool:
    """Return True if at least one non-social, non-bare-image product page was found."""
    return any(not is_low_value_match(m) for m in (result.get("matches") or []))


def auto_visual_search_enabled() -> bool:
    """Return True when automatic 0-token visual search is enabled and at least one provider key exists."""
    raw = os.getenv("AUTO_VISUAL_SEARCH", "true").strip().lower()
    return raw in {"1", "true", "yes", "on"} and bool(configured_visual_providers())


def pick_product_photo_for_visual(
    photos: list[Path],
    *,
    photo_order: list[int] | None = None,
    skip_filenames: set[str] | None = None,
) -> Path | None:
    """Choose the best product photo (respecting photo_order and skipping barcode-only shots)."""
    ordered = ordered_photos(photos, photo_order)
    if not ordered:
        return None
    skips = skip_filenames or set()
    for p in ordered:
        if p.name not in skips:
            return p
    return ordered[0]


def auto_visual_search_photo(
    photo_path: Path,
    *,
    public_image_url: str | None = None,
    providers: list[str] | None = None,
) -> dict[str, Any]:
    """Run Option A visual cascade (Google Vision -> SerpApi Lens -> SearchAPI) conserving Lens quota."""
    order = list(providers) if providers is not None else configured_visual_providers()
    attempts: list[dict[str, Any]] = []
    fallback_res: dict[str, Any] | None = None
    merged_guesses: list[str] = []
    seen_guesses: set[str] = set()
    merged_entities: list[dict[str, Any]] = []
    seen_entities: set[str] = set()

    for prov in order:
        if prov in {"serpapi", "searchapi"}:
            try:
                _ensure_public_lens_url(public_image_url)
            except ValueError as e:
                attempts.append(
                    {
                        "provider": prov,
                        "ok": False,
                        "match_count": 0,
                        "usable_count": 0,
                        "error": str(e),
                    }
                )
                continue

        try:
            res = search_photo_visually(
                photo_path,
                public_image_url=public_image_url,
                provider=prov,
            )
        except Exception as e:
            attempts.append(
                {
                    "provider": prov,
                    "ok": False,
                    "match_count": 0,
                    "usable_count": 0,
                    "error": str(e),
                }
            )
            continue

        matches = rank_visual_matches(res.get("matches") or [])
        usable = sum(1 for m in matches if not is_low_value_match(m))
        attempts.append(
            {
                "provider": prov,
                "ok": True,
                "match_count": len(matches),
                "usable_count": usable,
                "error": None,
            }
        )

        for g in res.get("best_guesses") or []:
            gs = str(g).strip()
            if gs and gs.lower() not in seen_guesses:
                seen_guesses.add(gs.lower())
                merged_guesses.append(gs)

        for ent in res.get("entities") or []:
            if not isinstance(ent, dict):
                continue
            desc = str(ent.get("description") or "").strip()
            if desc and desc.lower() not in seen_entities:
                seen_entities.add(desc.lower())
                merged_entities.append(ent)

        candidate = {
            "configured": True,
            "provider": prov,
            "providers_tried": [a["provider"] for a in attempts],
            "attempts": list(attempts),
            "best_guesses": (res.get("best_guesses") or merged_guesses)[:8],
            "entities": (res.get("entities") or merged_entities)[:8],
            "matches": matches,
            "searched_at": datetime.now().isoformat(),
        }
        if usable > 0:
            return candidate
        if fallback_res is None and (matches or merged_guesses or merged_entities):
            fallback_res = candidate

    if fallback_res is not None:
        fallback_res["providers_tried"] = [a["provider"] for a in attempts]
        fallback_res["attempts"] = list(attempts)
        fallback_res["best_guesses"] = merged_guesses[:8]
        fallback_res["entities"] = merged_entities[:8]
        return fallback_res

    return {
        "configured": bool(order),
        "provider": None,
        "providers_tried": [a["provider"] for a in attempts],
        "attempts": list(attempts),
        "best_guesses": merged_guesses[:8],
        "entities": merged_entities[:8],
        "matches": [],
        "searched_at": datetime.now().isoformat(),
    }


def build_report_from_visual_search(
    visual_res: dict[str, Any],
    *,
    max_fetch_attempts: int = 3,
) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch product metadata from the best visual search match (0 Gemini tokens)."""
    usable = [m for m in (visual_res.get("matches") or []) if not is_low_value_match(m)]
    if not usable:
        return None, None

    provider = str(visual_res.get("provider") or "visual")
    for m in usable[:max_fetch_attempts]:
        url = str(m.get("url") or "").strip()
        if not url:
            continue
        try:
            report = fetch_product_metadata_zero_token(url)
        except Exception:
            continue
        if report.get("found"):
            if not report.get("retail_price_eur"):
                parsed_p = parse_price_eur(m.get("price"))
                if parsed_p:
                    report["retail_price_eur"] = parsed_p
            report["kind"] = "VISUAL_MATCH"
            report["has_label"] = False
            hits = list(report.get("providers_hit") or [])
            tag = f"visual_{provider}"
            if tag not in hits:
                hits.append(tag)
            report["providers_hit"] = hits
            return report, url

    top = usable[0]
    top_url = str(top.get("url") or "").strip()
    top_title = _clean_text(top.get("title") or "")
    host = _domain_of(top_url)
    if (
        top_url
        and len(top_title) >= 6
        and top_title.lower() not in {host, f"www.{host}", top_url.lower()}
    ):
        report = _empty_report(top_url, "VISUAL_MATCH")
        report["found"] = True
        report["has_label"] = False
        report["product_name"] = top_title
        report["retail_price_eur"] = parse_price_eur(top.get("price"))
        report["sources"] = [{"title": top.get("source") or host or "Link", "url": top_url}]
        report["providers_hit"] = [f"visual_{provider}", "visual_match_title"]
        return report, top_url

    return None, None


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

    if brand and raw_name and brand.lower() not in raw_name.lower():
        composed_title = f"{brand} {raw_name}"
    else:
        composed_title = raw_name or (existing.title if existing else "") or "Prodotto"
    computed_title = _truncate_title(composed_title, 80)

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
