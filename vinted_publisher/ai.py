from __future__ import annotations
import io
import json
import os
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageOps

from .barcode import build_barcode_prompt_block
from .media import ensure_jpeg_compatible
from .models import ListingData
from .templates import build_template_prompt_block, format_listing_title, merge_templates


def default_gemini_model() -> str:
    return (os.getenv("GEMINI_MODEL") or "gemini-3.8-flash").strip()


def _max_ai_photos() -> int:
    try:
        return max(1, min(10, int(os.getenv("GEMINI_MAX_PHOTOS", "4"))))
    except ValueError:
        return 4


def _max_ai_image_px() -> int:
    try:
        return max(384, min(1600, int(os.getenv("GEMINI_IMAGE_MAX_PX", "768"))))
    except ValueError:
        return 768


def _sample_photo_indices(total: int, limit: int) -> list[int]:
    """Select up to `limit` evenly distributed photo indices (always keeping first and last)."""
    if total <= limit:
        return list(range(total))
    if limit == 1:
        return [0]
    step = (total - 1) / (limit - 1)
    picked = sorted({round(i * step) for i in range(limit)})
    return picked


def _prepare_ai_jpeg(path: Path, max_side: int = 768, quality: int = 72) -> tuple[bytes, str]:
    """Downscale photo in-memory for Gemini Vision (~70% fewer image tokens); original HD stays on disk."""
    compatible = ensure_jpeg_compatible(path)
    try:
        with Image.open(compatible) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            return buf.getvalue(), "image/jpeg"
    except Exception:
        return compatible.read_bytes(), _mime(compatible)


def _build_style_block(style_examples: list[dict]) -> str:
    if not style_examples:
        return "Nessun esempio di stile disponibile. Usa un tono naturale italiano coerente col pattern configurato."
    lines = []
    for i, ex in enumerate(style_examples[:5], 1):
        lines.append(f"--- Esempio {i} ---")
        for k in ("title", "description", "price", "brand", "size", "category"):
            val = ex.get(k)
            if val:
                txt = str(val).strip()
                if k == "description" and len(txt) > 240:
                    txt = txt[:237].rstrip() + "..."
                lines.append(f"{k}: {txt}")
        lines.append("")
    return "\n".join(lines)


def _extract_grounding_sources(response: Any) -> list[dict[str, str]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    try:
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            gm = getattr(candidates[0], "grounding_metadata", None)
            chunks = getattr(gm, "grounding_chunks", None) or []
            for ch in chunks[:5]:
                web = getattr(ch, "web", None)
                uri = getattr(web, "uri", None) if web else None
                if uri and uri not in seen:
                    seen.add(uri)
                    sources.append(
                        {
                            "title": (getattr(web, "title", "") or "Fonte web").strip(),
                            "url": str(uri).strip(),
                        }
                    )
    except Exception:
        pass
    return sources


def analyze_and_generate(
    photos: list[Path],
    style_examples: list[dict],
    api_key: str,
    model: str | None = None,
    *,
    barcode_report: dict[str, Any] | None = None,
    templates: dict[str, Any] | None = None,
    forced_product_type: str | None = None,
    enable_web_search: bool = False,
    web_sources_out: list[dict[str, str]] | None = None,
) -> ListingData:
    client = genai.Client(api_key=api_key)
    chosen_model = model or default_gemini_model()

    style_block = _build_style_block(style_examples)
    barcode_block = build_barcode_prompt_block(barcode_report)
    template_block = build_template_prompt_block(templates, forced_product_type=forced_product_type)

    total_photos = min(len(photos), 10)
    sampled_indices = _sample_photo_indices(total_photos, _max_ai_photos())
    max_px = _max_ai_image_px()

    sections = [
        "Sei un assistente che prepara bozze di inserzioni per Vinted.it.",
        "Analizza con attenzione le foto del prodotto e tutti i dati ricavati da codice a barre, QR o ricerca web del prodotto (se presenti), poi genera un'inserzione completa, onesta e pronta per essere rivista dall'utente.",
        "",
        "PATTERN E REGOLE CONFIGURATE DALL'UTENTE (priorità alta):",
        template_block,
    ]
    if barcode_block:
        sections.extend(["", barcode_block])
    elif enable_web_search:
        sections.extend(
            [
                "",
                "PRODOTTO SENZA ETICHETTA / BARCODE:",
                "- Leggi marca, nome modello, formato/taglia ed eventuali codici direttamente dalle foto.",
                "- Se necessario usa Google Search in questa stessa risposta per verificare modello esatto, specifiche principali e prezzo medio nuovo/usato in EUR, senza inventare dati non coerenti con le foto.",
            ]
        )

    sections.extend(
        [
            "",
            "STILE DI RIFERIMENTO (inserzioni esistenti dell'utente — armonizza tono e fascia di prezzo):",
            style_block,
            "",
            "ISTRUZIONI CAMPI:",
            "- Scrivi in italiano",
            "- title: segui RIGOROSAMENTE il PATTERN TITOLO configurato sopra (es. \"Conte Of Florence - Polo Bianca\", max 80 caratteri; stile pulito e lineare, senza taglia/condizioni/fronzoli)",
            "- description: segui rigorosamente il PATTERN BASE, le regole per STATO/CONDIZIONE e il pattern del TIPO DI PRODOTTO",
            "- category_path: percorso COMPLETO fino alla categoria foglia con i nomi ESATTI del menu Vinted.it, primo livello tra Donna/Uomo/Bambini/Casa/Intrattenimento/Animali (es. [\"Uomo\", \"Abbigliamento\", \"Magliette\", \"T-shirt\"], [\"Donna\", \"Bellezza\", \"Profumi\"], [\"Intrattenimento\", \"Libri\", \"Narrativa\"])",
            "- brand: marca o editore (da codice a barre/QR/ricerca web oppure da loghi/etichette nelle foto), altrimenti \"\"",
            "- size: SOLO il valore come appare su Vinted (es. \"M\", \"L\", \"42\", \"EU 43\", \"Taglia unica\"), senza la parola \"Taglia\"; \"\" per libri/profumi/tech",
            "- condition: stima dalle foto — ESATTAMENTE una tra: \"Nuovo con cartellino\", \"Nuovo senza cartellino\", \"Ottime condizioni\", \"Buone condizioni\", \"Discrete condizioni\"",
            "- color: 1-2 colori della palette Vinted separati da virgola (Nero, Marrone, Grigio, Beige, Fucsia, Viola, Rosso, Giallo, Blu, Verde, Arancione, Bianco, Argento, Oro, Multicolore, Cachi, Turchese, Panna, Albicocca, Corallo, Bordeaux, Rosa, Lilla, Azzurro, Blu marino, Verde scuro, Senape, Menta)",
            "- material: se visibile/deducibile (o \"\" per libri/digitale/profumi)",
            "- gender: \"Uomo\", \"Donna\", \"Unisex\", \"Bambino/a\" (oppure \"\" se non applicabile come libri/casa/tech)",
            "- price: suggerisci in EUR basandoti su prezzo di listino (se presente), stato reale, marca e prezzi degli esempi",
            "- product_type: l'id del tipo di prodotto scelto tra quelli configurati (es. \"abbigliamento\", \"libri\", \"elettronica\", \"giochi\", \"cosmetica\", \"generico\")",
            f"- photo_order: indici (0-based) tra {sampled_indices} ordinati per qualità (migliore prima come copertina #1; NON mettere mai come copertina #1 una foto che mostra solo il codice a barre/QR sul fondo della scatola)",
            "",
            "Rispondi SOLO con JSON valido, nessun testo aggiuntivo:",
            '{"title": "...", "description": "...", "category_path": ["...", "..."], "brand": "...", "size": "...", "condition": "...", "color": "...", "material": "...", "gender": "...", "price": 0.00, "product_type": "...", "photo_order": [0, 1, 2]}',
        ]
    )

    system = "\n".join(sections)

    parts: list[types.Part] = []
    for idx in sampled_indices:
        img_bytes, mime = _prepare_ai_jpeg(photos[idx], max_side=max_px)
        parts.append(types.Part.from_text(text=f"[Foto indice {idx}]"))
        parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))
    parts.append(
        types.Part.from_text(
            text="Analizza queste foto (e i dati da codice a barre, QR o ricerca web se forniti) e genera la bozza completa per Vinted."
        )
    )

    cfg_kwargs: dict[str, Any] = {
        "system_instruction": system,
        "max_output_tokens": 1600,
    }
    if enable_web_search:
        cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]

    try:
        response = client.models.generate_content(
            model=chosen_model,
            contents=parts,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
    except Exception:
        if not enable_web_search:
            raise
        # Graceful fallback if model/plan rejects google_search tool
        cfg_kwargs.pop("tools", None)
        response = client.models.generate_content(
            model=chosen_model,
            contents=parts,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )

    if web_sources_out is not None and enable_web_search:
        web_sources_out.extend(_extract_grounding_sources(response))

    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]

    data = json.loads(text)
    ld = ListingData.from_dict(data)

    tpl_cfg = merge_templates(templates)
    ld.title = format_listing_title(
        ld.title,
        ld.brand,
        title_pattern=tpl_cfg.get("title_pattern"),
        size=ld.size,
        gender=ld.gender,
        use_emoji=bool(tpl_cfg.get("use_emoji", False)),
    )

    # Ensure photo_order covers every valid index in photos[:total_photos] without duplicates
    valid_order: list[int] = []
    seen_idx: set[int] = set()
    for i in ld.photo_order or []:
        if isinstance(i, int) and 0 <= i < total_photos and i not in seen_idx:
            valid_order.append(i)
            seen_idx.add(i)
    for i in range(total_photos):
        if i not in seen_idx:
            valid_order.append(i)
    ld.photo_order = valid_order

    if forced_product_type and not ld.product_type:
        ld.product_type = forced_product_type
    return ld


def _mime(path: Path) -> str:
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
    }.get(path.suffix.lower(), "image/jpeg")
