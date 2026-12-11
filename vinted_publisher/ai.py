from __future__ import annotations
import json
import os
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from .barcode import build_barcode_prompt_block
from .media import ensure_jpeg_compatible
from .models import ListingData
from .templates import build_template_prompt_block


def default_gemini_model() -> str:
    return (os.getenv("GEMINI_MODEL") or "gemini-3.8-flash").strip()


def _build_style_block(style_examples: list[dict]) -> str:
    if not style_examples:
        return "Nessun esempio di stile disponibile. Usa un tono naturale italiano coerente col pattern configurato."
    lines = []
    for i, ex in enumerate(style_examples[:10], 1):
        lines.append(f"--- Inserzione {i} ---")
        for k in ("title", "description", "price", "brand", "size", "category"):
            if ex.get(k):
                lines.append(f"{k}: {ex[k]}")
        lines.append("")
    return "\n".join(lines)


def analyze_and_generate(
    photos: list[Path],
    style_examples: list[dict],
    api_key: str,
    model: str | None = None,
    *,
    barcode_report: dict[str, Any] | None = None,
    templates: dict[str, Any] | None = None,
    forced_product_type: str | None = None,
) -> ListingData:
    client = genai.Client(api_key=api_key)
    chosen_model = model or default_gemini_model()

    style_block = _build_style_block(style_examples)
    barcode_block = build_barcode_prompt_block(barcode_report)
    template_block = build_template_prompt_block(templates, forced_product_type=forced_product_type)

    sections = [
        "Sei un assistente che prepara bozze di inserzioni per Vinted.it.",
        "Analizza con attenzione le foto del prodotto e tutti i dati ricavati da codice a barre, QR o ricerca web del prodotto (se presenti), poi genera un'inserzione completa, onesta e pronta per essere rivista dall'utente.",
        "",
        "PATTERN E REGOLE CONFIGURATE DALL'UTENTE (priorità alta):",
        template_block,
    ]
    if barcode_block:
        sections.extend(["", barcode_block])
    sections.extend(
        [
            "",
            "STILE DI RIFERIMENTO (inserzioni esistenti dell'utente — armonizza tono e fascia di prezzo con questi esempi):",
            style_block,
            "",
            "ISTRUZIONI CAMPI:",
            "- Scrivi in italiano",
            "- title: conciso (max 80 caratteri), con marca e parole chiave rilevanti per la ricerca su Vinted",
            "- description: segui rigorosamente il PATTERN BASE, le regole per STATO/CONDIZIONE e il pattern del TIPO DI PRODOTTO",
            "- category_path: percorso categorie di Vinted.it (es. [\"Donna\", \"Maglieria\", \"Maglioni\"] oppure [\"Intrattenimento\", \"Libri\", \"Narrativa\"])",
            "- brand: marca o editore (dai dati di codice a barre, QR o ricerca web del prodotto, oppure da loghi/etichette nelle foto), altrimenti \"\"",
            "- size: taglia o formato rilevato dalle foto/etichette/dati del prodotto, altrimenti \"\"",
            "- condition: stima dalle foto — ESATTAMENTE una tra: \"Nuovo con cartellino\", \"Nuovo senza cartellino\", \"Ottime condizioni\", \"Buone condizioni\", \"Discrete condizioni\"",
            "- color: colore principale",
            "- material: se visibile/deducibile (o \"\" per libri/digitale)",
            "- gender: \"Uomo\", \"Donna\", \"Unisex\", \"Bambino/a\" (oppure \"\" se non applicabile come libri/casa/tech)",
            "- price: suggerisci in EUR basandoti su prezzo di listino (se presente nella ricerca), stato reale, marca e prezzi degli esempi",
            "- product_type: l'id del tipo di prodotto scelto tra quelli configurati (es. \"abbigliamento\", \"libri\", \"elettronica\", \"giochi\", \"cosmetica\", \"generico\")",
            "- photo_order: indici (0-based) di TUTTE le foto ordinate per qualità (migliore prima, sarà la copertina)",
            "",
            "Rispondi SOLO con JSON valido, nessun testo aggiuntivo:",
            '{"title": "...", "description": "...", "category_path": ["...", "..."], "brand": "...", "size": "...", "condition": "...", "color": "...", "material": "...", "gender": "...", "price": 0.00, "product_type": "...", "photo_order": [0, 1, 2]}',
        ]
    )

    system = "\n".join(sections)

    parts: list[types.Part] = []
    for p in photos[:10]:
        compatible = ensure_jpeg_compatible(p)
        parts.append(types.Part.from_bytes(data=compatible.read_bytes(), mime_type=_mime(compatible)))
    parts.append(
        types.Part.from_text(
            text="Analizza queste foto (e i dati da codice a barre, QR o ricerca web se forniti) e genera la bozza completa per Vinted."
        )
    )

    response = client.models.generate_content(
        model=chosen_model,
        contents=parts,
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=1800,
        ),
    )

    text = (response.text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]

    data = json.loads(text)
    ld = ListingData.from_dict(data)
    if forced_product_type and not ld.product_type:
        ld.product_type = forced_product_type
    return ld


def _mime(path: Path) -> str:
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
    }.get(path.suffix.lower(), "image/jpeg")
