import type { InventoryItem, PhotoItem } from "./types";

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
