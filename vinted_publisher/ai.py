from __future__ import annotations
import json
from pathlib import Path

from google import genai
from google.genai import types

from .models import ListingData
from .media import ensure_jpeg_compatible


def _build_style_block(style_examples: list[dict]) -> str:
    if not style_examples:
        return "Nessun esempio di stile disponibile. Usa un tono naturale italiano, conciso e diretto."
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
    model: str = "gemini-3.8-flash",
) -> ListingData:
    client = genai.Client(api_key=api_key)

    style_block = _build_style_block(style_examples)

    system = f"""Sei un assistente che crea inserzioni per Vinted.it.
Analizza le foto del prodotto e genera un'inserzione completa.

STILE DI RIFERIMENTO (inserzioni esistenti dell'utente — replica questo tono, formato, uso di emoji, lunghezza):
{style_block}

ISTRUZIONI:
- Scrivi in italiano
- Titolo: conciso, con parole chiave rilevanti, stile coerente con gli esempi
- Descrizione: naturale, stesso tono degli esempi. Includi dettagli visibili nelle foto.
- Categoria: usa il percorso categorie di Vinted.it (es. ["Donna", "Maglieria", "Maglioni"])
- Brand: rileva da loghi/etichette visibili, altrimenti ""
- Taglia: rileva da etichette visibili, altrimenti ""
- Condizione: stima dalle foto — una tra: "Nuovo con cartellino", "Nuovo senza cartellino", "Ottime condizioni", "Buone condizioni", "Discrete condizioni"
- Colore: colore principale
- Materiale: se visibile/deducibile
- Genere: "Uomo", "Donna", "Unisex", "Bambino/a"
- Prezzo: suggerisci in EUR basandoti su brand, condizione, tipo di articolo e prezzi degli esempi
- photo_order: indici (0-based) delle foto ordinate per qualità (migliore prima, sarà la copertina)

Rispondi SOLO con JSON valido, nessun testo aggiuntivo:
{{"title": "...", "description": "...", "category_path": ["...", "..."], "brand": "...", "size": "...", "condition": "...", "color": "...", "material": "...", "gender": "...", "price": 0.00, "photo_order": [0, 1, 2]}}"""

    parts: list[types.Part] = []
    for p in photos[:10]:
        compatible = ensure_jpeg_compatible(p)
        parts.append(types.Part.from_bytes(data=compatible.read_bytes(), mime_type=_mime(compatible)))
    parts.append(types.Part.from_text(text="Analizza queste foto e genera l'inserzione Vinted."))

    response = client.models.generate_content(
        model=model,
        contents=parts,
        config=types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=1500,
        ),
    )

    text = response.text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    data = json.loads(text)
    return ListingData.from_dict(data)


def _mime(path: Path) -> str:
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".webp": "image/webp",
    }.get(path.suffix.lower(), "image/jpeg")
