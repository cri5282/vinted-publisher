"""Pure helpers to map AI listing data onto the Vinted.it "Vendi" form (testable, no Playwright).

Vinted.it form rules (as of 2026):
- Always required: 1-20 photos, title, description, category (leaf), condition, price (>= 1 EUR).
- Category-dependent: brand (most fashion/beauty categories; "Senza marca" accepted when offered),
  size (clothing/shoes; some accessories use "Taglia unica"), color (most fashion/home categories).
- Optional / "consigliato": material, ISBN/author for books, package size (pre-selected by Vinted).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable

MAX_PHOTOS = 20
MIN_PRICE = 1.0

CONDITION_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"nuov\w*\s+con", re.I), r"^\s*Nuovo con"),
    (re.compile(r"nuov\w*\s+senza|^\s*nuov\w*\s*$", re.I), r"^\s*Nuovo senza"),
    (re.compile(r"ottim", re.I), r"^\s*Ottim"),
    (re.compile(r"buon", re.I), r"^\s*Buon"),
    (re.compile(r"discret|soddisfacent|usurat|accettabil", re.I), r"^\s*(Discret|Soddisfacent)"),
]

NO_BRAND_LABELS = ["Senza marca", "Nessuna marca", "Nessun marchio", "Senza marchio"]

# Free-text colors produced by the AI -> Vinted.it palette labels (first available wins)
COLOR_SYNONYMS: dict[str, list[str]] = {
    "blu marino": ["Blu marino", "Blu"],
    "blu navy": ["Blu marino", "Blu"],
    "navy": ["Blu marino", "Blu"],
    "blu scuro": ["Blu marino", "Blu"],
    "blu notte": ["Blu marino", "Blu"],
    "verde scuro": ["Verde scuro", "Verde"],
    "verde militare": ["Cachi", "Verde scuro", "Verde"],
    "verde oliva": ["Cachi", "Verde"],
    "verde acqua": ["Turchese", "Menta", "Verde"],
    "celeste": ["Azzurro", "Blu"],
    "azzurro": ["Azzurro", "Blu"],
    "carta da zucchero": ["Azzurro", "Blu"],
    "jeans": ["Blu"],
    "denim": ["Blu"],
    "crema": ["Panna", "Beige"],
    "avorio": ["Panna", "Bianco"],
    "panna": ["Panna", "Bianco"],
    "ecru": ["Panna", "Beige"],
    "off white": ["Panna", "Bianco"],
    "sabbia": ["Beige"],
    "tortora": ["Beige", "Grigio"],
    "cammello": ["Beige", "Marrone"],
    "cuoio": ["Marrone"],
    "cioccolato": ["Marrone"],
    "testa di moro": ["Marrone"],
    "antracite": ["Grigio"],
    "melange": ["Grigio"],
    "bordo": ["Bordeaux", "Rosso"],
    "bordeaux": ["Bordeaux", "Rosso"],
    "vinaccia": ["Bordeaux", "Rosso"],
    "kaki": ["Cachi", "Verde"],
    "khaki": ["Cachi", "Verde"],
    "dorato": ["Oro"],
    "oro": ["Oro"],
    "argentato": ["Argento"],
    "argento": ["Argento"],
    "lavanda": ["Lilla", "Viola"],
    "lilla": ["Lilla", "Viola"],
    "glicine": ["Lilla", "Viola"],
    "melanzana": ["Viola"],
    "magenta": ["Fucsia", "Rosa"],
    "fucsia": ["Fucsia", "Rosa"],
    "cipria": ["Rosa"],
    "salmone": ["Corallo", "Rosa"],
    "pesca": ["Albicocca", "Arancione"],
    "albicocca": ["Albicocca", "Arancione"],
    "corallo": ["Corallo", "Arancione"],
    "ocra": ["Senape", "Giallo"],
    "senape": ["Senape", "Giallo"],
    "petrolio": ["Turchese", "Blu"],
    "turchese": ["Turchese", "Azzurro"],
    "menta": ["Menta", "Verde"],
    "multicolor": ["Multicolore"],
    "multicolore": ["Multicolore"],
    "fantasia": ["Multicolore"],
    "fiori": ["Multicolore"],
    "floreale": ["Multicolore"],
    "trasparente": ["Trasparente", "Bianco"],
    "nero": ["Nero"],
    "black": ["Nero"],
    "bianco": ["Bianco"],
    "white": ["Bianco"],
    "grigio": ["Grigio"],
    "grey": ["Grigio"],
    "gray": ["Grigio"],
    "beige": ["Beige"],
    "marrone": ["Marrone"],
    "brown": ["Marrone"],
    "rosso": ["Rosso"],
    "red": ["Rosso"],
    "rosa": ["Rosa"],
    "pink": ["Rosa"],
    "arancio": ["Arancione"],
    "arancione": ["Arancione"],
    "orange": ["Arancione"],
    "giallo": ["Giallo"],
    "yellow": ["Giallo"],
    "verde": ["Verde"],
    "green": ["Verde"],
    "viola": ["Viola"],
    "purple": ["Viola"],
    "blu": ["Blu"],
    "blue": ["Blu"],
}


def norm(text: str | None) -> str:
    """Lowercase, strip accents and collapse non-alphanumerics to single spaces."""
    s = unicodedata.normalize("NFKD", str(text or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def condition_pattern(condition: str | None) -> re.Pattern[str] | None:
    """Regex matching the Vinted condition radio label for an AI/editor condition string."""
    raw = (condition or "").strip()
    if not raw:
        return None
    for rule, label in CONDITION_RULES:
        if rule.search(raw):
            return re.compile(label, re.I)
    return re.compile(r"^\s*" + re.escape(raw.split()[0]), re.I)


def clean_size(size: str | None) -> str:
    """Strip prefixes like 'Taglia', 'Tg.', 'Size' that never appear in the Vinted size grid."""
    s = (size or "").strip()
    s = re.sub(r"^(taglia|tg\.?|size|misura)\s*[:\-]?\s*", "", s, flags=re.I)
    return s.strip()


def size_candidates(size: str | None) -> list[str]:
    """Ordered size labels to try in the Vinted grid (full value, slash parts, then one-size fallbacks)."""
    s = clean_size(size)
    out: list[str] = []
    if s:
        out.append(s)
        for part in re.split(r"[/|,]", s):
            p = clean_size(part)
            if p and p not in out:
                out.append(p)
        m = re.match(r"^(?:IT|EU|FR|UK|US)\s*(\d+(?:[.,]5)?)$", s, re.I)
        if m and m.group(1) not in out:
            out.append(m.group(1))
    return out


ONE_SIZE_LABELS = ["Taglia unica", "Unica", "Altro"]


def resolve_colors(raw: str | None, options: Iterable[str], limit: int = 2) -> list[str]:
    """Map a free-text color (e.g. 'celeste e bianco') to up to `limit` Vinted option labels."""
    opts = [o for o in options if o]
    by_norm = {norm(o): o for o in opts}
    if not raw or not opts:
        return []
    parts = [p for p in re.split(r",|/|;|&|\+|\be\b|\bcon\b", raw, flags=re.I) if p.strip()]
    result: list[str] = []
    keys_by_len = sorted(COLOR_SYNONYMS.keys(), key=len, reverse=True)
    for part in parts:
        p = norm(part)
        if not p:
            continue
        chosen: str | None = by_norm.get(p)
        if not chosen:
            for key in keys_by_len:
                if re.search(rf"\b{re.escape(key)}\b", p):
                    for label in COLOR_SYNONYMS[key]:
                        if norm(label) in by_norm:
                            chosen = by_norm[norm(label)]
                            break
                    if chosen:
                        break
        if not chosen:
            for n, label in sorted(by_norm.items(), key=lambda kv: len(kv[0]), reverse=True):
                if n and re.search(rf"\b{re.escape(n)}\b", p):
                    chosen = label
                    break
        if chosen and chosen not in result:
            result.append(chosen)
        if len(result) >= limit:
            break
    return result


def resolve_options(raw: str | None, options: Iterable[str], limit: int = 3) -> list[str]:
    """Generic case/accent-insensitive matcher (materials): exact first, then containment."""
    opts = [o for o in options if o]
    if not raw or not opts:
        return []
    by_norm = {norm(o): o for o in opts}
    out: list[str] = []
    for part in re.split(r",|/|;|&|\+|\be\b", raw, flags=re.I):
        p = norm(re.sub(r"\d+\s*%", "", part))
        if not p:
            continue
        chosen = by_norm.get(p)
        if not chosen:
            for n, label in sorted(by_norm.items(), key=lambda kv: len(kv[0]), reverse=True):
                if n and (re.search(rf"\b{re.escape(n)}\b", p) or re.search(rf"\b{re.escape(p)}\b", n)):
                    chosen = label
                    break
        if chosen and chosen not in out:
            out.append(chosen)
        if len(out) >= limit:
            break
    return out


_STOP = {"e", "di", "da", "per", "con", "and", "the", "altro", "altri", "altre"}


def score_category(text: str, category_path: list[str], gender: str = "") -> float:
    """Score a Vinted category option/breadcrumb against the AI category path.

    Leaf matches weigh most; gender ('Uomo'/'Donna'/'Bambini') is a strong discriminator.
    """
    t = norm(text)
    if not t:
        return 0.0
    path = [p for p in (category_path or []) if p and p.strip()]
    score = 0.0
    n = len(path)
    for i, part in enumerate(path):
        weight = 3.0 if i == n - 1 else 1.0 + (0.5 if i == 0 else 0.0)
        p = norm(part)
        if not p:
            continue
        if re.search(rf"\b{re.escape(p)}\b", t):
            score += weight
            continue
        words = [w for w in p.split() if len(w) >= 4 and w not in _STOP]
        if words:
            hits = sum(1 for w in words if w[:-1] in t)  # tolerate singular/plural (maglion-e/i)
            score += weight * 0.6 * hits / len(words)
    g = norm(gender)
    gender_map = {
        "uomo": "uomo",
        "donna": "donna",
        "bambini": "bambini",
        "bambino a": "bambini",
        "bambino": "bambini",
        "bambina": "bambini",
    }
    g_key = gender_map.get(g)
    if not g_key and path:
        g_key = gender_map.get(norm(path[0]))
    if g_key:
        if g_key in t:
            score += 1.5
        elif any(other in t for other in {"uomo", "donna", "bambini"} - {g_key}):
            score -= 2.0
    return score


def category_queries(category_path: list[str], title: str = "") -> list[str]:
    """Search strings to type into Vinted's category search box, most specific first."""
    path = [p.strip() for p in (category_path or []) if p and p.strip()]
    out: list[str] = []
    if path:
        leaf = path[-1]
        out.append(leaf)
        leaf_words = [
            w for w in re.findall(r"[A-Za-zÀ-ÿ0-9\-]+", leaf)
            if len(w) >= 4 and norm(w) not in _STOP
        ]
        if len(leaf.split()) >= 2 and leaf_words:
            out.append(max(leaf_words, key=len))
        if len(path) >= 2:
            out.append(path[-2])
    if title:
        words = [
            w for w in re.findall(r"[A-Za-zÀ-ÿ\-]{4,}", title)
            if norm(w) not in _STOP
        ][:2]
        if words:
            out.append(" ".join(words))
    seen: set[str] = set()
    uniq = []
    for q in out:
        k = norm(q)
        if k and k not in seen:
            seen.add(k)
            uniq.append(q)
    return uniq


def preflight_errors(
    *,
    title: str,
    description: str,
    category_path: list[str],
    condition: str,
    price: float,
    photo_count: int,
) -> list[str]:
    """Fields Vinted always rejects if missing: checked before even opening the browser."""
    errs: list[str] = []
    if photo_count < 1:
        errs.append("almeno 1 foto")
    if len((title or "").strip()) < 5:
        errs.append("titolo (minimo 5 caratteri)")
    if len((description or "").strip()) < 5:
        errs.append("descrizione")
    if not [p for p in (category_path or []) if p and p.strip()]:
        errs.append("categoria")
    if not (condition or "").strip():
        errs.append("condizioni")
    try:
        if float(price or 0) < MIN_PRICE:
            errs.append(f"prezzo (minimo {MIN_PRICE:.0f} €)")
    except (TypeError, ValueError):
        errs.append("prezzo")
    return errs
