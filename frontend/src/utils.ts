import type { InventoryItem, ListingData, PhotoItem } from "./types";

export const VINTED_CONDITIONS = [
  "Nuovo con cartellino",
  "Nuovo senza cartellino",
  "Ottime condizioni",
  "Buone condizioni",
  "Discrete condizioni",
];

export const VINTED_GENDERS = ["Donna", "Uomo", "Unisex", "Bambino/a"];

export const MIN_EXTENSION_VERSION = "0.3.0";
export const VINTED_PROFILE_STORAGE_KEY = "vinted_publisher_profile_url_v1";

export function getInstalledExtensionVersion(): string {
  if (typeof document === "undefined") return "";
  return (document.documentElement.dataset.vpExtension || "").trim();
}

export function isExtensionUpToDate(installed: string, minVersion = MIN_EXTENSION_VERSION): boolean {
  if (!installed) return false;
  const a = installed.split(".").map((n) => parseInt(n, 10) || 0);
  const b = minVersion.split(".").map((n) => parseInt(n, 10) || 0);
  const len = Math.max(a.length, b.length);
  for (let i = 0; i < len; i++) {
    const x = a[i] || 0;
    const y = b[i] || 0;
    if (x > y) return true;
    if (x < y) return false;
  }
  return true;
}

export function loadVintedProfileUrl(): string {
  try {
    return (localStorage.getItem(VINTED_PROFILE_STORAGE_KEY) || "").trim();
  } catch {
    return "";
  }
}

export function saveVintedProfileUrl(url: string): void {
  const clean = (url || "").trim().replace(/#.*$/, "");
  try {
    if (clean) localStorage.setItem(VINTED_PROFILE_STORAGE_KEY, clean);
    else localStorage.removeItem(VINTED_PROFILE_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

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

const MINOR_WORDS = new Set([
  "a", "ad", "al", "alla", "allo", "ai", "agli", "alle",
  "con", "da", "dal", "dalla", "dallo", "dai", "dagli", "dalle",
  "de", "del", "della", "dello", "dei", "degli", "delle", "di", "du", "des",
  "e", "ed", "fra", "il", "in", "la", "le", "lo", "gli",
  "nel", "nella", "nello", "nei", "negli", "nelle",
  "o", "per", "su", "sul", "sulla", "sullo", "sui", "sugli", "sulle",
  "tra", "un", "una", "uno", "of", "and", "for", "the",
]);

const VOLUME_OR_UNIT_RE = /^\d+(?:[.,]\d+)?\s*(?:ml|cl|l|g|kg|oz|cm|mm|m|gb|tb|mb|w|v)$/i;

function cleanTitleCase(text: string): string {
  return text
    .split(" ")
    .filter(Boolean)
    .map((word, idx) => {
      if (/\d/.test(word)) return word;
      const alpha = word.replace(/[^A-Za-zÀ-ÖØ-öø-ÿ]/g, "");
      if (alpha && alpha.length >= 2 && alpha.length <= 4 && alpha === alpha.toUpperCase()) {
        return word;
      }
      if (alpha.length > 1 && alpha.slice(1) !== alpha.slice(1).toLowerCase() && alpha !== alpha.toUpperCase()) {
        return word;
      }
      const low = word.toLowerCase();
      if (idx > 0 && MINOR_WORDS.has(low)) return low;
      if (low.includes("'") && low.length > 2) {
        const [head, tail] = low.split("'", 2);
        return `${idx === 0 ? head.slice(0, 1).toUpperCase() + head.slice(1) : head}'${tail.slice(0, 1).toUpperCase() + tail.slice(1)}`;
      }
      return low.slice(0, 1).toUpperCase() + low.slice(1);
    })
    .join(" ");
}

function stripTitleClutter(text: string, size?: string | null): string {
  let cleaned = text
    .replace(
      /(^|[^\p{L}\p{N}])(?:vendo|bellissim[oaie]|stupend[oaie]|perfett[oaie]|nuov[oaie]\s+con\s+cartellino|nuov[oaie]\s+senza\s+cartellino|ottime\s+condizioni|buone\s+condizioni|discrete\s+condizioni|come\s+nuov[oaie])(?=$|[^\p{L}\p{N}])/giu,
      "$1 ",
    )
    .replace(
      /(^|[^\p{L}\p{N}])(?:taglia|tg\.?)\s+(?:(?:it|eu|uk|us)\s*)?[a-z0-9/.\-+]{1,7}(?=$|[^\p{L}\p{N}])/giu,
      "$1 ",
    );

  const noGender = cleaned.replace(
    /(^|[^\p{L}\p{N}])(?:da\s+)?(?:uomo|donna|unisex|ragazzo|ragazza|bambino|bambina)(?=$|[^\p{L}\p{N}])/giu,
    "$1 ",
  );
  if (/[A-Za-zÀ-ÖØ-öø-ÿ]{2,}/.test(noGender)) {
    cleaned = noGender;
  }

  const sizeClean = (size || "").replace(/\s+/g, " ").trim();
  if (sizeClean && !VOLUME_OR_UNIT_RE.test(sizeClean)) {
    const sizeToken = sizeClean.replace(/^(?:taglia|tg\.?)\s+/i, "").trim();
    if (sizeToken && sizeToken.length <= 8) {
      const sizeRe = new RegExp(
        `(?:[\\s\\-–—|,/(]+)(?:(?:it|eu|uk|us)\\s*)?${escapeRegExp(sizeToken)}(?:\\)|\\s)*$`,
        "i",
      );
      const cand = cleaned.replace(sizeRe, "").trim();
      if (/[A-Za-zÀ-ÖØ-öø-ÿ]{2,}/.test(cand)) cleaned = cand;
    }
  }

  const candMulti = cleaned
    .replace(/(?:[\s\-–—|,/(]+)(?:(?:it|eu|uk|us)\s*)?(?:XXS|XS|XL|XXL|XXXL|2XL|3XL)(?:\)|\s)*$/i, "")
    .trim();
  if (/[A-Za-zÀ-ÖØ-öø-ÿ]{2,}/.test(candMulti)) cleaned = candMulti;

  if (cleaned.trim().split(/\s+/).length >= 3) {
    const candSingle = cleaned.replace(/(?:[\s\-–—|,/(]+)(S|M|L)(?:\)|\s)*$/, "").trim();
    if (/[A-Za-zÀ-ÖØ-öø-ÿ]{2,}/.test(candSingle)) cleaned = candSingle;
  }

  return cleaned
    .replace(/[!?]+/g, " ")
    .replace(/\(\s*\)/g, " ")
    .replace(/^[\s\-–—|·:/,]+/, "")
    .replace(/[\s\-–—|·:/,]+$/, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

/** Formatta un titolo nello schema uniforme del profilo (default: "Marca - Tipo Prodotto"). */
export function formatListingTitle(
  title: string,
  brand?: string | null,
  titlePattern?: string | null,
  maxLen = 80,
  opts?: { size?: string | null; gender?: string | null },
): string {
  const rawTitle = (title || "").replace(/\s+/g, " ").trim();
  let cleanBrand = (brand || "").replace(/\s+/g, " ").trim();
  if (cleanBrand && cleanBrand === cleanBrand.toLowerCase()) {
    cleanBrand = cleanBrand
      .split(" ")
      .map((w) => w.slice(0, 1).toUpperCase() + w.slice(1))
      .join(" ");
  }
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
    const cleaned =
      stripTitleClutter(rawTitle, opts?.size) || rawTitle.replace(/^[-–—|·:/\s]+/, "").trim();
    return truncate(cleanTitleCase(cleaned));
  }

  if (!rawTitle) return truncate(cleanBrand);

  const brandRe = new RegExp(`(^|[^\\p{L}\\p{N}])${escapeRegExp(cleanBrand)}(?=$|[^\\p{L}\\p{N}])`, "giu");
  const restRaw = rawTitle.replace(brandRe, "$1 ");
  let rest = stripTitleClutter(restRaw, opts?.size);
  if (!rest) {
    rest = restRaw
      .replace(/^[\s\-–—|·:/,]+/, "")
      .replace(/[\s\-–—|·:/,]+$/, "")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  if (!rest) return truncate(cleanBrand);
  return truncate(`${cleanBrand}${sep}${cleanTitleCase(rest)}`);
}
