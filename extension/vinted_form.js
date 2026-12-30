/* Pure helpers ported from vinted_publisher/vinted_form.py and media.py (browser + Node). */
(function (root) {
  "use strict";

  const MAX_PHOTOS = 20;
  const MIN_PRICE = 1.0;

  const CONDITION_RULES = [
    [/nuov\w*\s+con/i, /^\s*Nuovo con/i],
    [/nuov\w*\s+senza|^\s*nuov\w*\s*$/i, /^\s*Nuovo senza/i],
    [/ottim/i, /^\s*Ottim/i],
    [/buon/i, /^\s*Buon/i],
    [/discret|soddisfacent|usurat|accettabil/i, /^\s*(Discret|Soddisfacent)/i],
  ];

  const NO_BRAND_LABELS = ["Senza marca", "Nessuna marca", "Nessun marchio", "Senza marchio"];
  const ONE_SIZE_LABELS = ["Taglia unica", "Unica", "Altro"];

  const COLOR_SYNONYMS = {
    "blu marino": ["Blu marino", "Blu"],
    "blu navy": ["Blu marino", "Blu"],
    navy: ["Blu marino", "Blu"],
    "blu scuro": ["Blu marino", "Blu"],
    "blu notte": ["Blu marino", "Blu"],
    "verde scuro": ["Verde scuro", "Verde"],
    "verde militare": ["Cachi", "Verde scuro", "Verde"],
    "verde oliva": ["Cachi", "Verde"],
    "verde acqua": ["Turchese", "Menta", "Verde"],
    celeste: ["Azzurro", "Blu"],
    azzurro: ["Azzurro", "Blu"],
    "carta da zucchero": ["Azzurro", "Blu"],
    jeans: ["Blu"],
    denim: ["Blu"],
    crema: ["Panna", "Beige"],
    avorio: ["Panna", "Bianco"],
    panna: ["Panna", "Bianco"],
    ecru: ["Panna", "Beige"],
    "off white": ["Panna", "Bianco"],
    sabbia: ["Beige"],
    tortora: ["Beige", "Grigio"],
    cammello: ["Beige", "Marrone"],
    cuoio: ["Marrone"],
    cioccolato: ["Marrone"],
    "testa di moro": ["Marrone"],
    antracite: ["Grigio"],
    melange: ["Grigio"],
    bordo: ["Bordeaux", "Rosso"],
    bordeaux: ["Bordeaux", "Rosso"],
    vinaccia: ["Bordeaux", "Rosso"],
    kaki: ["Cachi", "Verde"],
    khaki: ["Cachi", "Verde"],
    dorato: ["Oro"],
    oro: ["Oro"],
    argentato: ["Argento"],
    argento: ["Argento"],
    lavanda: ["Lilla", "Viola"],
    lilla: ["Lilla", "Viola"],
    glicine: ["Lilla", "Viola"],
    melanzana: ["Viola"],
    magenta: ["Fucsia", "Rosa"],
    fucsia: ["Fucsia", "Rosa"],
    cipria: ["Rosa"],
    salmone: ["Corallo", "Rosa"],
    pesca: ["Albicocca", "Arancione"],
    albicocca: ["Albicocca", "Arancione"],
    corallo: ["Corallo", "Arancione"],
    ocra: ["Senape", "Giallo"],
    senape: ["Senape", "Giallo"],
    petrolio: ["Turchese", "Blu"],
    turchese: ["Turchese", "Azzurro"],
    menta: ["Menta", "Verde"],
    multicolor: ["Multicolore"],
    multicolore: ["Multicolore"],
    fantasia: ["Multicolore"],
    fiori: ["Multicolore"],
    floreale: ["Multicolore"],
    trasparente: ["Trasparente", "Bianco"],
    nero: ["Nero"],
    black: ["Nero"],
    bianco: ["Bianco"],
    white: ["Bianco"],
    grigio: ["Grigio"],
    grey: ["Grigio"],
    gray: ["Grigio"],
    beige: ["Beige"],
    marrone: ["Marrone"],
    brown: ["Marrone"],
    rosso: ["Rosso"],
    red: ["Rosso"],
    rosa: ["Rosa"],
    pink: ["Rosa"],
    arancio: ["Arancione"],
    arancione: ["Arancione"],
    orange: ["Arancione"],
    giallo: ["Giallo"],
    yellow: ["Giallo"],
    verde: ["Verde"],
    green: ["Verde"],
    viola: ["Viola"],
    purple: ["Viola"],
    blu: ["Blu"],
    blue: ["Blu"],
  };

  const STOP_WORDS = new Set(["e", "di", "da", "per", "con", "and", "the", "altro", "altri", "altre"]);
  const GENDER_MAP = {
    uomo: "uomo",
    donna: "donna",
    bambini: "bambini",
    "bambino a": "bambini",
    bambino: "bambini",
    bambina: "bambini",
  };

  function escapeRegExp(s) {
    return String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function norm(text) {
    return String(text || "")
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, " ")
      .trim();
  }

  function conditionPattern(condition) {
    const raw = String(condition || "").trim();
    if (!raw) return null;
    for (const [rule, label] of CONDITION_RULES) {
      if (rule.test(raw)) return label;
    }
    const first = raw.split(/\s+/)[0];
    return new RegExp("^\\s*" + escapeRegExp(first), "i");
  }

  function cleanSize(size) {
    return String(size || "")
      .trim()
      .replace(/^(taglia|tg\.?|size|misura)\s*[:\-]?\s*/i, "")
      .trim();
  }

  function sizeCandidates(size) {
    const s = cleanSize(size);
    const out = [];
    if (s) {
      out.push(s);
      for (const part of s.split(/[/|,]/)) {
        const p = cleanSize(part);
        if (p && !out.includes(p)) out.push(p);
      }
      const m = s.match(/^(?:IT|EU|FR|UK|US)\s*(\d+(?:[.,]5)?)$/i);
      if (m && !out.includes(m[1])) out.push(m[1]);
    }
    return out;
  }

  function resolveColors(raw, options, limit = 2) {
    const opts = Array.from(options || []).filter(Boolean);
    if (!raw || !opts.length) return [];
    const byNorm = new Map();
    for (const o of opts) byNorm.set(norm(o), o);

    const parts = String(raw)
      .split(/,|\/|;|&|\+|\be\b|\bcon\b/i)
      .filter((p) => p.trim());
    const result = [];
    const keysByLen = Object.keys(COLOR_SYNONYMS).sort((a, b) => b.length - a.length);
    const normsByLen = Array.from(byNorm.entries()).sort((a, b) => b[0].length - a[0].length);

    for (const part of parts) {
      const p = norm(part);
      if (!p) continue;
      let chosen = byNorm.get(p) || null;
      if (!chosen) {
        for (const key of keysByLen) {
          if (new RegExp(`\\b${escapeRegExp(key)}\\b`).test(p)) {
            for (const label of COLOR_SYNONYMS[key]) {
              const nl = norm(label);
              if (byNorm.has(nl)) {
                chosen = byNorm.get(nl);
                break;
              }
            }
            if (chosen) break;
          }
        }
      }
      if (!chosen) {
        for (const [n, label] of normsByLen) {
          if (n && new RegExp(`\\b${escapeRegExp(n)}\\b`).test(p)) {
            chosen = label;
            break;
          }
        }
      }
      if (chosen && !result.includes(chosen)) result.push(chosen);
      if (result.length >= limit) break;
    }
    return result;
  }

  function resolveOptions(raw, options, limit = 3) {
    const opts = Array.from(options || []).filter(Boolean);
    if (!raw || !opts.length) return [];
    const byNorm = new Map();
    for (const o of opts) byNorm.set(norm(o), o);
    const normsByLen = Array.from(byNorm.entries()).sort((a, b) => b[0].length - a[0].length);

    const out = [];
    for (const part of String(raw).split(/,|\/|;|&|\+|\be\b/i)) {
      const p = norm(part.replace(/\d+\s*%/g, ""));
      if (!p) continue;
      let chosen = byNorm.get(p) || null;
      if (!chosen) {
        for (const [n, label] of normsByLen) {
          if (
            n &&
            (new RegExp(`\\b${escapeRegExp(n)}\\b`).test(p) ||
              new RegExp(`\\b${escapeRegExp(p)}\\b`).test(n))
          ) {
            chosen = label;
            break;
          }
        }
      }
      if (chosen && !out.includes(chosen)) out.push(chosen);
      if (out.length >= limit) break;
    }
    return out;
  }

  function scoreCategory(text, categoryPath, gender = "") {
    const t = norm(text);
    if (!t) return 0.0;
    const path = (categoryPath || []).filter((p) => p && String(p).trim());
    let score = 0.0;
    const n = path.length;

    for (let i = 0; i < n; i++) {
      const weight = i === n - 1 ? 3.0 : 1.0 + (i === 0 ? 0.5 : 0.0);
      const p = norm(path[i]);
      if (!p) continue;
      if (new RegExp(`\\b${escapeRegExp(p)}\\b`).test(t)) {
        score += weight;
        continue;
      }
      const words = p.split(" ").filter((w) => w.length >= 4 && !STOP_WORDS.has(w));
      if (words.length) {
        const hits = words.filter((w) => t.includes(w.slice(0, -1))).length;
        score += (weight * 0.6 * hits) / words.length;
      }
    }

    let gKey = GENDER_MAP[norm(gender)] || null;
    if (!gKey && path.length) {
      gKey = GENDER_MAP[norm(path[0])] || null;
    }
    if (gKey) {
      if (t.includes(gKey)) {
        score += 1.5;
      } else {
        const others = ["uomo", "donna", "bambini"].filter((o) => o !== gKey);
        if (others.some((o) => t.includes(o))) {
          score -= 2.0;
        }
      }
    }
    return score;
  }

  function categoryQueries(categoryPath, title = "") {
    const path = (categoryPath || []).map((p) => String(p || "").trim()).filter(Boolean);
    const out = [];
    if (path.length) {
      const leaf = path[path.length - 1];
      out.push(leaf);
      const leafWords = (leaf.match(/[A-Za-zÀ-ÿ0-9\-]+/g) || []).filter(
        (w) => w.length >= 4 && !STOP_WORDS.has(norm(w)),
      );
      if (leaf.split(/\s+/).length >= 2 && leafWords.length) {
        out.push(leafWords.reduce((a, b) => (b.length > a.length ? b : a)));
      }
      if (path.length >= 2) {
        out.push(path[path.length - 2]);
      }
    }
    if (title) {
      const words = (String(title).match(/[A-Za-zÀ-ÿ\-]{4,}/g) || [])
        .filter((w) => !STOP_WORDS.has(norm(w)))
        .slice(0, 2);
      if (words.length) out.push(words.join(" "));
    }
    const seen = new Set();
    const uniq = [];
    for (const q of out) {
      const k = norm(q);
      if (k && !seen.has(k)) {
        seen.add(k);
        uniq.push(q);
      }
    }
    return uniq;
  }

  function orderedPhotos(photos, photoOrder) {
    const list = Array.from(photos || []);
    if (!Array.isArray(photoOrder) || !photoOrder.length) return list;
    const seen = new Set();
    const out = [];
    for (const idx of photoOrder) {
      if (typeof idx === "number" && idx >= 0 && idx < list.length && !seen.has(idx)) {
        seen.add(idx);
        out.push(list[idx]);
      }
    }
    for (let i = 0; i < list.length; i++) {
      if (!seen.has(i)) out.push(list[i]);
    }
    return out;
  }

  function preflightErrors(listingData, photoCount) {
    const ld = listingData || {};
    const errs = [];
    if ((photoCount || 0) < 1) errs.push("almeno 1 foto");
    if (String(ld.title || "").trim().length < 5) errs.push("titolo (minimo 5 caratteri)");
    if (String(ld.description || "").trim().length < 5) errs.push("descrizione");
    const cat = (ld.category_path || []).filter((p) => p && String(p).trim());
    if (!cat.length) errs.push("categoria");
    if (!String(ld.condition || "").trim()) errs.push("condizioni");
    const price = Number(ld.price || 0);
    if (!Number.isFinite(price) || price < MIN_PRICE) {
      errs.push(`prezzo (minimo ${MIN_PRICE.toFixed(0)} €)`);
    }
    return errs;
  }

  const VPForm = {
    MAX_PHOTOS,
    MIN_PRICE,
    NO_BRAND_LABELS,
    ONE_SIZE_LABELS,
    COLOR_SYNONYMS,
    norm,
    conditionPattern,
    cleanSize,
    sizeCandidates,
    resolveColors,
    resolveOptions,
    scoreCategory,
    categoryQueries,
    orderedPhotos,
    preflightErrors,
  };

  root.VPForm = VPForm;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = VPForm;
  }
})(typeof globalThis !== "undefined" ? globalThis : self);
