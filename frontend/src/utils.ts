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
