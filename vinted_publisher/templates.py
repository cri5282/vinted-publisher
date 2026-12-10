"""Configurable Italian listing patterns, condition rules, and product-type templates."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

DEFAULT_TEMPLATES: dict[str, Any] = {
    "tone": "diretto",  # "diretto" | "dettagliato" | "cordiale"
    "use_emoji": False,
    "footer": "Spedizione rapida con imballaggio accurato. Disponibile per misure, info o foto aggiuntive!",
    "base_pattern": (
        "Struttura la descrizione in blocchi brevi e leggibili:\n"
        "1. Apertura: cosa è il prodotto (marca, modello/titolo esatto, tratto distintivo).\n"
        "2. Dettagli chiave: 3-5 righe sintetiche con specifiche utili (materiale, taglia/misure, edizione, compatibilità o accessori inclusi).\n"
        "3. Stato reale: descrivi onestamente le condizioni osservate nelle foto (nuovo/sigillato, usato poco, eventuali segni).\n"
        "4. Chiusura: aggiungi la nota finale configurata."
    ),
    "condition_rules": {
        "Nuovo con cartellino": (
            "Evidenzia che il prodotto è nuovo, mai usato, con cartellino o confezione originale integra/sigillata. "
            "Se conosci il prezzo di listino dalla ricerca codice a barre, suggerisci circa il 70–85% del listino."
        ),
        "Nuovo senza cartellino": (
            "Specifica che è nuovo e mai utilizzato, privo solo di cartellino o sigillo esterno. "
            "Suggerisci circa il 65–75% del prezzo di listino."
        ),
        "Ottime condizioni": (
            "Indica che è stato usato pochissimo e tenuto con cura, senza difetti evidenti. "
            "Suggerisci circa il 50–65% del prezzo di listino."
        ),
        "Buone condizioni": (
            "Segnala eventuali leggeri segni d'uso visibili in foto in modo trasparente, confermando che è pienamente utilizzabile. "
            "Suggerisci circa il 35–50% del prezzo di listino."
        ),
        "Discrete condizioni": (
            "Descrivi con chiarezza difetti, usura o parti mancanti visibili nelle foto per evitare contestazioni. "
            "Suggerisci un prezzo competitivo (20–35% del listino)."
        ),
    },
    "product_types": [
        {
            "id": "abbigliamento",
            "label": "Abbigliamento & Scarpe",
            "keywords": "maglia, giacca, felpa, jeans, pantaloni, scarpe, sneakers, vestito, camicia, borsa, zaino",
            "pattern": (
                "Indica marca, modello, taglia (con eventuali equivalenze IT/EU), vestibilità, colore reale e composizione/materiale. "
                "Specifica se sono presenti etichette, scatola originale o eventuali segni di usura."
            ),
        },
        {
            "id": "libri",
            "label": "Libri, Fumetti & Manga",
            "keywords": "libro, romanzo, manga, fumetto, manuale, isbn, editore, copertina",
            "pattern": (
                "Indica titolo completo, autore, casa editrice, tipo di copertina (rigida/flessibile), lingua e anno/edizione. "
                "Descrivi lo stato di copertina, dorso e pagine (es. nessuna sottolineatura o piega)."
            ),
        },
        {
            "id": "elettronica",
            "label": "Elettronica & Tech",
            "keywords": "cuffie, mouse, tastiera, caricatore, smartwatch, fotocamera, cassa, usb, bluetooth, gadget",
            "pattern": (
                "Riporta marca, codice modello esatto e principali specifiche tecniche confermate dal codice a barre. "
                "Indica chiaramente se la scatola, i cavi e gli accessori originali sono inclusi e lo stato di funzionamento."
            ),
        },
        {
            "id": "giochi",
            "label": "Videogiochi, Giocattoli & Collezionismo",
            "keywords": "ps5, ps4, switch, xbox, lego, funko, gioco da tavolo, carte, puzzle, action figure",
            "pattern": (
                "Specifica piattaforma o linea (es. PS5, Nintendo Switch, LEGO, Funko), lingua della copertina/gioco, "
                "completezza (scatola, manuale, pezzi) e condizioni della confezione per collezionisti."
            ),
        },
        {
            "id": "cosmetica",
            "label": "Cosmetica, Profumi & Cura",
            "keywords": "profumo, crema, siero, shampoo, makeup, eau de parfum, ml, beauty, skincare",
            "pattern": (
                "Indica marca, nome esatto del prodotto, formato (ml/g) e se è nuovo sigillato con cellophane o scatola. "
                "Riporta brevemente l'uso principale o le note olfattive senza promesse mediche."
            ),
        },
        {
            "id": "generico",
            "label": "Casa & Altro",
            "keywords": "casa, cucina, sport, accessori, cartoleria, altro",
            "pattern": (
                "Descrivi in modo chiaro funzione, marca/modello, materiali, dimensioni principali e cosa è incluso nella vendita."
            ),
        },
    ],
}


def merge_templates(stored: dict[str, Any] | None) -> dict[str, Any]:
    """Return complete templates config filling missing keys from defaults."""
    base = deepcopy(DEFAULT_TEMPLATES)
    if not isinstance(stored, dict):
        return base
    if stored.get("tone") in {"diretto", "dettagliato", "cordiale"}:
        base["tone"] = stored["tone"]
    if isinstance(stored.get("use_emoji"), bool):
        base["use_emoji"] = stored["use_emoji"]
    if isinstance(stored.get("footer"), str):
        base["footer"] = stored["footer"]
    if isinstance(stored.get("base_pattern"), str) and stored["base_pattern"].strip():
        base["base_pattern"] = stored["base_pattern"]
    if isinstance(stored.get("condition_rules"), dict):
        merged_cond = dict(base["condition_rules"])
        for k, v in stored["condition_rules"].items():
            if isinstance(k, str) and isinstance(v, str):
                merged_cond[k] = v
        base["condition_rules"] = merged_cond
    if isinstance(stored.get("product_types"), list) and stored["product_types"]:
        cleaned = []
        for entry in stored["product_types"]:
            if not isinstance(entry, dict):
                continue
            pid = str(entry.get("id") or "").strip()
            label = str(entry.get("label") or "").strip()
            if not pid or not label:
                continue
            cleaned.append(
                {
                    "id": pid,
                    "label": label,
                    "keywords": str(entry.get("keywords") or "").strip(),
                    "pattern": str(entry.get("pattern") or "").strip(),
                }
            )
        if cleaned:
            base["product_types"] = cleaned
    return base


def build_template_prompt_block(
    templates: dict[str, Any] | None,
    forced_product_type: str | None = None,
) -> str:
    """Render the active pattern, tone, condition rules, and product-type guidelines for Gemini."""
    cfg = merge_templates(templates)
    tone_desc = {
        "diretto": "Naturale, sintetico, concreto e senza fronzoli pubblicitari.",
        "dettagliato": "Preciso, completo e ordinato con punti elenco sulle caratteristiche tecniche.",
        "cordiale": "Amichevole, chiaro e rassicurante come un venditore privato attento.",
    }.get(cfg["tone"], "Naturale e diretto.")

    emoji_line = (
        "Puoi usare al massimo 2-3 emoji sobrie se coerenti con lo stile."
        if cfg["use_emoji"]
        else "NON usare emoji nella descrizione né nel titolo."
    )

    lines = [
        f"TONO: {tone_desc}",
        f"EMOJI: {emoji_line}",
        "",
        "PATTERN BASE DI SCRITTURA:",
        cfg["base_pattern"].strip(),
        "",
        "REGOLE PER STATO/CONDIZIONE DEL PRODOTTO (applica quella corrispondente allo stato reale osservato nelle foto):",
    ]
    for cond, rule in cfg["condition_rules"].items():
        if rule.strip():
            lines.append(f"- {cond}: {rule.strip()}")

    lines.append("")
    if forced_product_type:
        chosen = next((pt for pt in cfg["product_types"] if pt["id"] == forced_product_type), None)
        if chosen:
            lines.append(f"TIPO DI PRODOTTO FORZATO DALL'UTENTE: {chosen['label']} (id: {chosen['id']})")
            lines.append(f"Linee guida dedicate: {chosen['pattern']}")
        else:
            lines.append("TIPI DI PRODOTTO:")
            for pt in cfg["product_types"]:
                lines.append(f"- {pt['id']} ({pt['label']} — parole chiave: {pt['keywords']}): {pt['pattern']}")
    else:
        lines.append("PATTERN PER TIPO DI PRODOTTO (scegli l'id più adatto e riportalo nel campo JSON `product_type`):")
        for pt in cfg["product_types"]:
            lines.append(f"- {pt['id']} ({pt['label']} — parole chiave: {pt['keywords']}): {pt['pattern']}")

    if cfg["footer"].strip():
        lines.extend(["", f"NOTA DI CHIUSURA FISSA (inseriscila in fondo alla descrizione): {cfg['footer'].strip()}"])

    return "\n".join(lines)
