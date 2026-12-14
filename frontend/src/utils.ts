import type { InventoryItem, ListingData, PhotoItem } from "./types";

export const VINTED_CONDITIONS = [
  "Nuovo con cartellino",
  "Nuovo senza cartellino",
  "Ottime condizioni",
  "Buone condizioni",
  "Discrete condizioni",
];

export const VINTED_GENDERS = ["Donna", "Uomo", "Unisex", "Bambino/a"];

export function formatEuro(price: number | null | undefined): string {
  if (price === null || price === undefined || Number.isNaN(price)) return "—";
  return new Intl.NumberFormat("it-IT", {
    style: "currency",
    currency: "EUR",
    minimumFractionDigits: 2,
  }).format(price);
}

export function formatRelativeDate(iso: string | null | undefined): string {
  if (!iso) return "Mai";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return new Intl.DateTimeFormat("it-IT", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

export function orderedItemPhotos(item: InventoryItem): PhotoItem[] {
  const photos = item.photos || [];
  const order = item.listing_data?.photo_order;
  if (!order || order.length === 0) return photos;
  const seen = new Set<number>();
  const out: PhotoItem[] = [];
  for (const idx of order) {
    if (idx >= 0 && idx < photos.length && !seen.has(idx)) {
      seen.add(idx);
      out.push(photos[idx]);
    }
  }
  for (let i = 0; i < photos.length; i++) {
    if (!seen.has(i)) out.push(photos[i]);
  }
  return out;
}

export function isHttpUrl(val: string | null | undefined): boolean {
  return Boolean(val && (val.startsWith("http://") || val.startsWith("https://")));
}

/** Campi che Vinted rifiuta sempre se mancanti (stesse regole di vinted_form.preflight_errors). */
export function missingVintedFields(
  ld: ListingData | null | undefined,
  photoCount: number,
): string[] {
  const missing: string[] = [];
  if (photoCount < 1) missing.push("foto");
  if (!ld) return [...missing, "dati annuncio"];
  if ((ld.title || "").trim().length < 5) missing.push("titolo");
  if ((ld.description || "").trim().length < 5) missing.push("descrizione");
  if (!(ld.category_path || []).some((p) => p && p.trim())) missing.push("categoria");
  if (!(ld.condition || "").trim()) missing.push("condizioni");
  if (!(Number(ld.price) >= 1)) missing.push("prezzo (min 1 €)");
  return missing;
}

/** Campi richiesti da Vinted solo per alcune categorie (moda): avviso non bloccante. */
export function recommendedVintedFields(ld: ListingData | null | undefined): string[] {
  if (!ld) return [];
  const isFashion = /donna|uomo|bambin/i.test((ld.category_path || [])[0] || "");
  const out: string[] = [];
  if (isFashion && !(ld.brand || "").trim()) out.push("marca");
  if (isFashion && !(ld.size || "").trim()) out.push("taglia");
  if (isFashion && !(ld.color || "").trim()) out.push("colore");
  return out;
}

const UNBRANDED_VALUES = new Set([
  "",
  "senza marca",
  "nessuna marca",
  "nessun marchio",
  "senza marchio",
  "unbranded",
  "generic",
  "generico",
]);

function escapeRegExp(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function titleSeparator(titlePattern?: string | null): string | null {
  const pat = (titlePattern ?? "Marca - Tipo Prodotto").trim();
  if (!pat) return " - ";
  const m = pat.match(/^marca\s*([-–—|·:/]+)\s*.+$/i);
  if (!m) return null;
  const raw = m[1];
  if (raw === "-" || raw === "–" || raw === "—") return " - ";
  if (raw === ":") return ": ";
  return ` ${raw} `;
}

/** Formatta un titolo nello schema uniforme del profilo (default: "Marca - Tipo Prodotto"). */
export function formatListingTitle(
  title: string,
  brand?: string | null,
  titlePattern?: string | null,
  maxLen = 80,
): string {
  const rawTitle = (title || "").replace(/\s+/g, " ").trim();
  const cleanBrand = (brand || "").replace(/\s+/g, " ").trim();
  const sep = titleSeparator(titlePattern);

  const truncate = (txt: string) => {
    const clean = txt.replace(/\s+/g, " ").trim();
    if (clean.length <= maxLen) return clean;
    const cut = clean.slice(0, maxLen - 1);
    const trimmed = cut.includes(" ") ? cut.slice(0, cut.lastIndexOf(" ")) : cut;
    return trimmed.replace(/[\s\-–—|,.:;]+$/g, "");
  };

  if (!rawTitle && !cleanBrand) return "";
  if (sep === null) return truncate(rawTitle || cleanBrand);

  if (!cleanBrand || UNBRANDED_VALUES.has(cleanBrand.toLowerCase())) {
    let cleaned = rawTitle.replace(/^[-–—|·:/\s]+/, "").trim();
    if (cleaned && cleaned[0] === cleaned[0].toLowerCase()) {
      cleaned = cleaned[0].toUpperCase() + cleaned.slice(1);
    }
    return truncate(cleaned);
  }

  if (!rawTitle) return truncate(cleanBrand);

  const brandRe = new RegExp(`(^|[^\\p{L}\\p{N}])${escapeRegExp(cleanBrand)}(?=$|[^\\p{L}\\p{N}])`, "giu");
  let rest = rawTitle
    .replace(brandRe, "$1")
    .replace(/^[\s\-–—|·:/,]+/, "")
    .replace(/[\s\-–—|·:/,]+$/, "")
    .replace(/\s{2,}/g, " ")
    .trim();

  if (!rest) return truncate(cleanBrand);
  if (rest[0] === rest[0].toLowerCase()) {
    rest = rest[0].toUpperCase() + rest.slice(1);
  }
  return truncate(`${cleanBrand}${sep}${rest}`);
}
