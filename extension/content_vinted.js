/* Content script for Vinted.it: floating Shadow DOM helper on /items/new and post-publish auto-sync.
 * IMPORTANT: NEVER clicks Vinted's "Carica"/"Pubblica" submit button. */
(function () {
  "use strict";

  if (globalThis.__VP_VINTED_MOUNTED) {
    // Allow re-triggering route check if re-injected cleanly in SPA/tests
    if (typeof globalThis.__VP_VINTED_RECHECK === "function") {
      globalThis.__VP_VINTED_RECHECK();
    }
    return;
  }
  globalThis.__VP_VINTED_MOUNTED = true;

  const HOST_ID = "vp-vinted-host";
  const PHOTO_INPUT_SELECTOR = '[data-testid="add-photos-input"], input[type="file"]';
  const PRICE_SELECTOR = '[data-testid="price-input--input"], input#price, input[name="price"]';
  const COLOR_OPTION_SELECTOR =
    '[role="checkbox"][data-testid^="filter-grid-option"], [role="checkbox"][id^="color-"]';
  const SIZE_OPTION_SELECTOR =
    '[role="checkbox"][data-testid*="grid-option"], [role="radio"][data-testid*="grid-option"], [role="radio"][id^="size-"]';
  const MATERIAL_OPTION_SELECTOR = '[role="checkbox"][id^="material-"]';
  const ACTIVE_FILL_TTL_MS = 30 * 60 * 1000;

  const state = {
    route: "other", // "new" | "post_publish" | "other"
    collapsed: false,
    tab: "approved", // "approved" | "analyzed"
    configured: false,
    config: { baseUrl: "", token: "" },
    items: [],
    loading: false,
    busy: false,
    cancelRequested: false,
    statusTone: "info", // "info" | "ok" | "warn" | "err"
    statusText: "",
    warnings: [],
    lastFilledFolder: null,
    lastFilledTitle: "",
    errorText: "",
    postCard: null, // { folder, title, listingUrl }
    markedUrls: new Set(),
    pendingHashFolder: null,
    lastUrlKey: "",
    dismissedPostUrl: "",
  };

  let hostEl = null;
  let shadowRoot = null;
  let containerEl = null;

  function timingFactor() {
    return globalThis.__VP_FAST_TIMINGS ? 0.04 : 1;
  }

  function sleep(ms) {
    const scaled = Math.max(10, Math.round(ms * timingFactor()));
    return new Promise((resolve) => setTimeout(resolve, scaled));
  }

  function sendMsg(payload) {
    return new Promise((resolve, reject) => {
      try {
        chrome.runtime.sendMessage(payload, (resp) => {
          const err = chrome.runtime.lastError;
          if (err) {
            reject(new Error(err.message || "Errore estensione"));
            return;
          }
          if (!resp) {
            reject(new Error("Nessuna risposta dall'estensione."));
            return;
          }
          if (resp.ok === false) {
            reject(new Error(resp.error || "Operazione non riuscita."));
            return;
          }
          resolve(resp);
        });
      } catch (e) {
        reject(e);
      }
    });
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatEuro(val) {
    const n = Number(val);
    if (!Number.isFinite(n) || n <= 0) return "";
    return `${n.toFixed(2).replace(".", ",")} €`;
  }

  function detectRoute() {
    const p = location.pathname.replace(/\/+$/, "");
    if (p === "/items/new") return "new";
    if (/^\/member\/(register|signup|login|general)\b/i.test(p) || /^\/(login|signup)\b/i.test(p)) {
      return "auth";
    }
    if (/^\/items\/\d+(?:[-/]|$)/.test(p) && !/\/edit$/.test(p)) return "post_publish_item";
    if (/^\/member\/\d+(?:[-/]|$)/.test(p)) return "post_publish_member";
    return "other";
  }

  function readHashFolder() {
    const h = location.hash || "";
    const m = h.match(/[#&]vp_folder=([^&]+)/);
    if (!m) return null;
    try {
      return decodeURIComponent(m[1]);
    } catch {
      return m[1];
    }
  }

  function clearHash() {
    try {
      history.replaceState(null, "", location.pathname + location.search);
    } catch {
      // ignore
    }
  }

  function ensureHost() {
    if (hostEl && document.documentElement.contains(hostEl)) return;
    const existing = document.getElementById(HOST_ID);
    if (existing) existing.remove();

    hostEl = document.createElement("div");
    hostEl.id = HOST_ID;
    hostEl.style.position = "fixed";
    hostEl.style.top = "76px";
    hostEl.style.right = "16px";
    hostEl.style.zIndex = "2147483000";
    shadowRoot = hostEl.attachShadow({ mode: "open" });

    let cssUrl = "";
    try {
      if (chrome && chrome.runtime && typeof chrome.runtime.getURL === "function") {
        cssUrl = chrome.runtime.getURL("widget.css");
      }
    } catch {
      cssUrl = "";
    }
    if (cssUrl) {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = cssUrl;
      shadowRoot.appendChild(link);
    }

    containerEl = document.createElement("div");
    shadowRoot.appendChild(containerEl);
    document.documentElement.appendChild(hostEl);
  }

  function hideHost() {
    if (hostEl) hostEl.style.display = "none";
  }

  function showHost() {
    ensureHost();
    hostEl.style.display = "block";
  }

  /* --- DOM & React helpers --- */

  function isVisible(el) {
    if (!el) return false;
    if (el.offsetParent !== null) return true;
    const rects = el.getClientRects ? el.getClientRects() : [];
    return rects.length > 0;
  }

  async function waitForVisible(selector, timeoutMs) {
    const deadline = Date.now() + Math.max(250, Math.round(timeoutMs * timingFactor()));
    while (Date.now() < deadline) {
      const list = document.querySelectorAll(selector);
      for (const el of list) {
        if (isVisible(el)) return el;
      }
      await sleep(120);
    }
    return null;
  }

  async function waitForAny(selector, timeoutMs) {
    const deadline = Date.now() + Math.max(250, Math.round(timeoutMs * timingFactor()));
    while (Date.now() < deadline) {
      const list = Array.from(document.querySelectorAll(selector)).filter(isVisible);
      if (list.length > 0) return list;
      await sleep(120);
    }
    return [];
  }

  function setNativeValue(el, value) {
    if (!el) return;
    const proto =
      el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const descriptor = Object.getOwnPropertyDescriptor(proto, "value");
    if (typeof el.focus === "function") el.focus();
    if (descriptor && descriptor.set) {
      descriptor.set.call(el, String(value));
    } else {
      el.value = String(value);
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function fieldValue(selector) {
    const el = document.querySelector(selector);
    if (!el) return "";
    if (typeof el.value === "string") return el.value.trim();
    return (el.innerText || el.textContent || "").trim();
  }

  function collectOptions(selector) {
    return Array.from(document.querySelectorAll(selector))
      .filter(isVisible)
      .map((el) => ({
        el,
        id: el.id || "",
        text: (el.innerText || el.textContent || "").trim(),
      }));
  }

  async function dismissDropdown() {
    const target = document.activeElement || document.body;
    const evInit = { key: "Escape", code: "Escape", keyCode: 27, which: 27, bubbles: true, cancelable: true };
    try {
      target.dispatchEvent(new KeyboardEvent("keydown", evInit));
      document.dispatchEvent(new KeyboardEvent("keydown", evInit));
    } catch {
      // ignore
    }
    await sleep(300);
  }

  function safeScrollAndClick(el) {
    if (!el) return false;
    try {
      if (typeof el.scrollIntoView === "function") {
        el.scrollIntoView({ block: "center", behavior: "instant" });
      }
      el.click();
      return true;
    } catch {
      return false;
    }
  }

  function base64ToUint8Array(base64) {
    const bin = atob(base64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
  }

  function isElementChecked(el) {
    if (!el) return false;
    if (el.getAttribute("aria-checked") === "true") return true;
    const inp = el.querySelector && el.querySelector("input:checked");
    return Boolean(inp);
  }

  /* --- Unmount-safe category selection (ported from vinted_publisher/browser.py) --- */

  async function selectCategory(categoryPath, gender, title) {
    const form = globalThis.VPForm;
    const trigger = await waitForVisible("#category", 8000);
    if (!trigger) return false;

    safeScrollAndClick(trigger);
    await sleep(1100);

    let currentQuery = null;
    let best = null; // { score, id, text, sourceQuery }

    function consider(opts, sourceQuery, bonus = 0) {
      for (const o of opts) {
        if (!o.id || !o.text) continue;
        const score = form.scoreCategory(o.text, categoryPath, gender) + bonus;
        if (!best || score > best.score) {
          best = { score, id: o.id, text: o.text, sourceQuery };
        }
      }
    }

    async function resetDropdown() {
      const search = document.querySelector("#catalog-search-input");
      if (search) {
        try {
          setNativeValue(search, "");
          await sleep(800);
        } catch {
          // ignore
        }
      }
      const hasSugg = collectOptions('[id^="catalog-suggestion-"]').length > 0;
      const hasTree = collectOptions(
        '[id^="catalog-"]:not([id^="catalog-search"]):not([id^="catalog-suggestion"])',
      ).length > 0;
      const searchVal = search ? (search.value || "").trim() : "";
      if ((!hasSugg && !hasTree) || searchVal) {
        await dismissDropdown();
        safeScrollAndClick(trigger);
        await sleep(900);
      }
      currentQuery = null;
    }

    async function fillQuery(q) {
      const search = document.querySelector("#catalog-search-input");
      if (!search) return [];
      setNativeValue(search, q);
      currentQuery = q;
      await sleep(700);
      const hits = await waitForAny('[id^="catalog-search-"][id$="-result"]', 1500);
      return hits.map((el) => ({
        el,
        id: el.id || "",
        text: (el.innerText || el.textContent || "").trim(),
      }));
    }

    async function clickById(elemId) {
      if (!elemId) return false;
      const escId = typeof CSS !== "undefined" && CSS.escape ? CSS.escape(elemId) : elemId;
      const el = await waitForVisible(`#${escId}`, 3500);
      if (!el) return false;
      safeScrollAndClick(el);
      await sleep(1100);
      return true;
    }

    // Step 1: initial Vinted suggestions
    const suggOpts = collectOptions('[id^="catalog-suggestion-"]');
    consider(suggOpts, null, 0.25);
    const suggBest = best;
    if (best && best.score >= 3.5) {
      await clickById(best.id);
    }

    // Step 2: search queries (if Step 1 did not fill #category)
    if (!fieldValue("#category")) {
      const search = document.querySelector("#catalog-search-input");
      if (search) {
        const queries = form.categoryQueries(categoryPath, title);
        for (const q of queries) {
          if (state.cancelRequested) return false;
          const opts = await fillQuery(q);
          consider(opts, q, 0);
          if (best && best.score >= 3.5) break;
        }
      }
      if (best && best.score > 0.5) {
        if (best.sourceQuery !== currentQuery) {
          if (best.sourceQuery === null) {
            await resetDropdown();
          } else {
            await fillQuery(best.sourceQuery);
          }
        }
        await clickById(best.id);
      }
    }

    // Step 3: fallback tree navigation, then best suggestion
    if (!fieldValue("#category")) {
      await resetDropdown();
      const levels = (categoryPath || []).map((p) => String(p || "").trim()).filter(Boolean);
      for (const level of levels) {
        const target = form.norm(level);
        const treeOpts = collectOptions(
          '[id^="catalog-"]:not([id^="catalog-search"]):not([id^="catalog-suggestion"])',
        );
        const match = treeOpts.find((o) => form.norm(o.text) === target);
        if (match) {
          safeScrollAndClick(match.el);
          await sleep(900);
        } else {
          break;
        }
      }
      if (!fieldValue("#category")) {
        await resetDropdown();
        let clicked = false;
        if (suggBest) clicked = await clickById(suggBest.id);
        if (!clicked) {
          const fallback = collectOptions('[id^="catalog-suggestion-"]')[0];
          if (fallback) {
            safeScrollAndClick(fallback.el);
            await sleep(900);
          }
        }
      }
    }

    let val = fieldValue("#category");
    if (!val) {
      await dismissDropdown();
      val = fieldValue("#category");
    }
    return Boolean(val);
  }

  async function selectBrand(brand) {
    const form = globalThis.VPForm;
    const trigger = document.querySelector("#brand");
    if (!trigger || !isVisible(trigger)) return { present: false, ok: true };

    safeScrollAndClick(trigger);
    await sleep(700);
    const search = document.querySelector("#brand-search-input");
    const brandSel = '[id^="brand-"]:not(#brand-search-input)';

    async function tryQuery(q, exactOnly) {
      if (search) {
        setNativeValue(search, q);
        await sleep(900);
      }
      const opts = collectOptions(brandSel).filter((o) => o.id && o.text);
      const target = form.norm(q);
      let pick = opts.find((o) => form.norm(o.text.split("\n")[0]) === target);
      if (!pick && !exactOnly) {
        pick = opts.find((o) => form.norm(o.text.split("\n")[0]).startsWith(target));
      }
      if (pick) {
        safeScrollAndClick(pick.el);
        await sleep(700);
        return true;
      }
      if (!exactOnly) {
        const qNorm = q.trim().toLowerCase();
        const custom = Array.from(document.querySelectorAll("div, li, button, span")).find((el) => {
          if (!isVisible(el) || el.children.length > 2) return false;
          const t = (el.innerText || "").trim().toLowerCase();
          return (
            t.length > 0 &&
            t.length < 80 &&
            /^(usa|aggiungi|utilizza)\b/.test(t) &&
            t.includes(qNorm)
          );
        });
        if (custom) {
          safeScrollAndClick(custom);
          await sleep(700);
          return true;
        }
      }
      return false;
    }

    let picked = false;
    const clean = String(brand || "").trim();
    if (clean) picked = await tryQuery(clean, false);
    if (!picked) {
      for (const lbl of form.NO_BRAND_LABELS) {
        if (await tryQuery(lbl, true)) {
          picked = true;
          break;
        }
      }
    }
    if (!picked) await dismissDropdown();
    return { present: true, ok: Boolean(fieldValue("#brand")) };
  }

  async function selectSize(size) {
    const form = globalThis.VPForm;
    const trigger = document.querySelector("#size");
    if (!trigger || !isVisible(trigger)) return { present: false, ok: true };

    safeScrollAndClick(trigger);
    await sleep(700);
    await waitForVisible(SIZE_OPTION_SELECTOR, 4500);
    const opts = collectOptions(SIZE_OPTION_SELECTOR);
    const compact = (s) => String(s || "").replace(/\s+/g, "").toLowerCase();

    const candidates = form.sizeCandidates(size).concat(form.ONE_SIZE_LABELS);
    let matched = null;
    for (const cand of candidates) {
      const target = compact(cand);
      if (!target) continue;
      matched = opts.find((o) => {
        const lines = o.text
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean);
        return compact(lines.join("/")) === target || (lines[0] && compact(lines[0]) === target);
      });
      if (matched) break;
    }
    if (matched && !isElementChecked(matched.el)) {
      safeScrollAndClick(matched.el);
      await sleep(450);
    }
    await dismissDropdown();
    return { present: true, ok: Boolean(fieldValue("#size")) };
  }

  async function selectCondition(condition) {
    const form = globalThis.VPForm;
    const trigger = document.querySelector("#condition");
    if (!trigger || !isVisible(trigger)) return { present: false, ok: true };

    const pattern = form.conditionPattern(condition);
    if (!pattern) return { present: true, ok: false };

    safeScrollAndClick(trigger);
    await sleep(700);
    let radios = await waitForAny('[role="radio"][id^="condition-"]', 4000);
    if (!radios.length) radios = collectOptions('[role="radio"]').map((o) => o.el);

    const opt = radios.find((el) => pattern.test((el.innerText || el.textContent || "").trim()));
    if (opt) {
      safeScrollAndClick(opt);
      await sleep(800);
    }
    await dismissDropdown();
    return { present: true, ok: Boolean(fieldValue("#condition")) };
  }

  async function selectColors(color) {
    const form = globalThis.VPForm;
    const trigger = document.querySelector("#color");
    if (!trigger || !isVisible(trigger)) return { present: false, ok: true };
    if (!String(color || "").trim()) return { present: true, ok: Boolean(fieldValue("#color")) };

    safeScrollAndClick(trigger);
    await sleep(700);
    const opts = collectOptions(COLOR_OPTION_SELECTOR);
    const labels = opts.map((o) => o.text.split("\n")[0].trim());
    const wanted = form.resolveColors(color, labels, 2);

    for (const label of wanted) {
      const targetNorm = form.norm(label);
      const match = opts.find((o) => form.norm(o.text.split("\n")[0]) === targetNorm);
      if (match && !isElementChecked(match.el)) {
        safeScrollAndClick(match.el);
        await sleep(250);
      }
    }
    await dismissDropdown();
    return { present: true, ok: Boolean(fieldValue("#color")) };
  }

  async function selectMaterial(material) {
    const form = globalThis.VPForm;
    const trigger = document.querySelector("#material");
    if (!trigger || !isVisible(trigger) || !String(material || "").trim()) return;

    try {
      safeScrollAndClick(trigger);
      await sleep(700);
      const opts = collectOptions(MATERIAL_OPTION_SELECTOR);
      const labels = opts.map((o) => o.text.split("\n")[0].trim());
      const wanted = form.resolveOptions(material, labels, 3);
      for (const label of wanted) {
        const targetNorm = form.norm(label);
        const match = opts.find((o) => form.norm(o.text.split("\n")[0]) === targetNorm);
        if (match && !isElementChecked(match.el)) {
          safeScrollAndClick(match.el);
          await sleep(250);
        }
      }
    } catch {
      // optional field
    }
    await dismissDropdown();
  }

  /* --- Main autofill pipeline (NEVER clicks Carica / submit) --- */

  function setStatus(tone, text, warnings = []) {
    state.statusTone = tone;
    state.statusText = text;
    state.warnings = warnings;
    render();
  }

  async function fillItem(folder) {
    if (state.busy) return;
    state.busy = true;
    state.cancelRequested = false;
    state.collapsed = false;
    state.warnings = [];
    setStatus("info", "Caricamento dati dall'Armadio...");

    try {
      const itemResp = await sendMsg({ action: "FETCH_ITEM", folder });
      const item = itemResp.item;
      const ld = (item && item.listing_data) || {};
      const form = globalThis.VPForm;
      const warnings = [];

      const titleInput = await waitForVisible("#title", 6000);
      if (!titleInput) {
        throw new Error(
          "Effettua prima il login su Vinted e apri la pagina Vendi, poi premi Compila.",
        );
      }

      // Arm tracking early so even if the user stops autofill and finishes manually,
      // auto-publish detection stays active on this item.
      state.lastFilledFolder = item.folder;
      state.lastFilledTitle = ld.title || item.folder;
      try {
        await sendMsg({
          action: "SET_ACTIVE_FILL",
          folder: item.folder,
          title: ld.title || item.folder,
          startedAt: Date.now(),
        });
      } catch {
        // non-fatal; retried at the end of fillItem
      }

      // 1. Photos
      const ordered = form.orderedPhotos(item.photos || [], ld.photo_order || []).slice(0, form.MAX_PHOTOS);
      const fileInput = document.querySelector(PHOTO_INPUT_SELECTOR);
      if (fileInput && ordered.length > 0) {
        const dt = new DataTransfer();
        let attached = 0;
        for (let i = 0; i < ordered.length; i++) {
          if (state.cancelRequested) throw new Error("Compilazione interrotta.");
          setStatus("info", `Foto ${i + 1}/${ordered.length}...`);
          const photo = ordered[i];
          try {
            const pResp = await sendMsg({
              action: "FETCH_PHOTO_BASE64",
              photoPath: photo.vinted_url || photo.url,
            });
            const bytes = base64ToUint8Array(pResp.base64);
            const mime = pResp.contentType || "image/jpeg";
            const safeName = String(photo.filename || `foto-${i + 1}.jpg`).replace(/[^\w.\-]+/g, "_");
            const file = new File([bytes], safeName, { type: mime });
            dt.items.add(file);
            attached += 1;
          } catch {
            warnings.push(`Foto non caricata: ${photo.filename || i + 1}`);
          }
        }
        if (attached > 0) {
          fileInput.files = dt.files;
          fileInput.dispatchEvent(new Event("input", { bubbles: true }));
          fileInput.dispatchEvent(new Event("change", { bubbles: true }));
          await sleep(1800);
        } else {
          warnings.push("Foto (caricale a mano)");
        }
      } else if (ordered.length > 0 && !fileInput) {
        warnings.push("Foto (input non trovato — caricale a mano)");
      }

      if (state.cancelRequested) throw new Error("Compilazione interrotta.");

      // 2. Title
      setStatus("info", "Compilo titolo e descrizione...");
      if (ld.title) setNativeValue(titleInput, String(ld.title).trim());
      await sleep(250);

      // 3. Description
      const descInput = document.querySelector("#description");
      if (descInput && ld.description) {
        setNativeValue(descInput, String(ld.description).trim());
      }
      await sleep(300);

      if (state.cancelRequested) throw new Error("Compilazione interrotta.");

      // 4. Category
      setStatus("info", "Selezione categoria...");
      const catOk = await selectCategory(ld.category_path || [], ld.gender || "", ld.title || "");
      if (!catOk) {
        warnings.push("Categoria (selezionala a mano)");
      }

      if (state.cancelRequested) throw new Error("Compilazione interrotta.");

      // 5. Wait for dynamic fields to mount
      await sleep(1000);

      // 6. Brand
      setStatus("info", "Compilo marca, taglia, condizioni...");
      const brandRes = await selectBrand(ld.brand || "");
      if (brandRes.present && !brandRes.ok) {
        warnings.push(`Marca${ld.brand ? ` (${ld.brand})` : ""}`);
      }

      if (state.cancelRequested) throw new Error("Compilazione interrotta.");

      // 7. Size
      const sizeRes = await selectSize(ld.size || "");
      if (sizeRes.present && !sizeRes.ok) {
        warnings.push(`Taglia${ld.size ? ` (${ld.size})` : ""}`);
      }

      // 8. Condition
      const condRes = await selectCondition(ld.condition || "");
      if (condRes.present && !condRes.ok) {
        warnings.push(`Condizioni${ld.condition ? ` (${ld.condition})` : ""}`);
      }

      // 9. Color
      const colorRes = await selectColors(ld.color || "");
      if (colorRes.present && !colorRes.ok) {
        warnings.push(`Colore${ld.color ? ` (${ld.color})` : ""}`);
      }

      // 10. Material (optional)
      await selectMaterial(ld.material || "");

      // 11. Price
      const priceInput = document.querySelector(PRICE_SELECTOR);
      if (priceInput && Number(ld.price) > 0) {
        if (typeof priceInput.scrollIntoView === "function") {
          priceInput.scrollIntoView({ block: "center", behavior: "instant" });
        }
        setNativeValue(priceInput, Number(ld.price).toFixed(2).replace(".", ","));
      } else if (!priceInput || !(Number(ld.price) > 0)) {
        warnings.push("Prezzo");
      }

      state.lastFilledFolder = item.folder;
      state.lastFilledTitle = ld.title || item.folder;
      await sendMsg({
        action: "SET_ACTIVE_FILL",
        folder: item.folder,
        title: ld.title || item.folder,
        startedAt: Date.now(),
      });

      if (warnings.length > 0) {
        setStatus(
          "warn",
          "Modulo compilato — controlla questi campi e poi premi Carica su Vinted",
          warnings,
        );
      } else {
        setStatus("ok", "Modulo compilato — controlla e premi Carica su Vinted", []);
      }
    } catch (e) {
      setStatus("err", e && e.message ? e.message : "Errore durante la compilazione.", []);
    } finally {
      state.busy = false;
      state.cancelRequested = false;
      render();
    }
  }

  /* --- Data loading --- */

  async function refreshData() {
    state.loading = true;
    state.errorText = "";
    render();
    try {
      const cfgResp = await sendMsg({ action: "GET_CONFIG" });
      state.config = cfgResp.config || { baseUrl: "", token: "" };
      state.configured = Boolean(state.config.baseUrl);
      if (state.configured) {
        const itemsResp = await sendMsg({ action: "FETCH_ITEMS" });
        state.items = itemsResp.items || [];
      } else {
        state.items = [];
      }
    } catch (e) {
      state.errorText = e && e.message ? e.message : "Errore di connessione al server Oracle.";
    } finally {
      state.loading = false;
      render();
    }
  }

  async function handleSaveInlineConfig(baseUrl, token) {
    const cleanUrl = String(baseUrl || "").trim().replace(/\/+$/, "");
    const cleanTok = String(token || "").trim();
    if (!cleanUrl) {
      state.errorText = "Inserisci l'URL HTTPS del server Oracle.";
      render();
      return;
    }
    state.loading = true;
    state.errorText = "";
    render();
    try {
      await sendMsg({ action: "TEST_CONNECTION", config: { baseUrl: cleanUrl, token: cleanTok } });
      await sendMsg({ action: "SET_CONFIG", config: { baseUrl: cleanUrl, token: cleanTok } });
      state.config = { baseUrl: cleanUrl, token: cleanTok };
      state.configured = true;
      await refreshData();
    } catch (e) {
      state.loading = false;
      state.errorText = e && e.message ? e.message : "Impossibile collegarsi al server Oracle.";
      render();
    }
  }

  async function handleManualMarkPublished(folder) {
    if (!folder) return;
    try {
      await sendMsg({ action: "MARK_PUBLISHED", folder });
      state.lastFilledFolder = null;
      setStatus("ok", "Articolo segnato come pubblicato nell'Armadio.", []);
      await refreshData();
    } catch (e) {
      setStatus("err", e && e.message ? e.message : "Errore aggiornamento stato.", []);
    }
  }

  /* --- Post-publish detection (/items/<digits>, /member/<digits>, or post-submit redirect) --- */

  const SUBMIT_RECENT_TTL_MS = 120 * 1000;
  const LAST_PUBLISHED_TTL_MS = 45 * 1000;

  async function findNewlyPublishedListingUrl(expectedTitle, allowFirstFallback) {
    const form = globalThis.VPForm;
    const deadline = Date.now() + Math.max(250, Math.round(2500 * timingFactor()));
    const expectedNorm = form.norm(expectedTitle || "");
    const expectedWords = expectedNorm.split(" ").filter((w) => w.length >= 3);

    while (Date.now() < deadline) {
      const anchors = Array.from(document.querySelectorAll('a[href*="/items/"]'));
      const seen = new Set();
      let firstUrl = null;

      for (const a of anchors) {
        if (seen.size >= 6) break;
        const rawHref = a.getAttribute("href") || "";
        let u;
        try {
          u = new URL(rawHref, location.origin);
        } catch {
          continue;
        }
        const p = u.pathname.replace(/\/+$/, "");
        if (!/^\/items\/\d+(?:[-/]|$)/.test(p) || /\/edit$/.test(p)) continue;
        const cleanUrl = `${u.origin}${u.pathname}`;
        if (seen.has(cleanUrl)) continue;
        seen.add(cleanUrl);
        if (!firstUrl) firstUrl = cleanUrl;

        if (expectedWords.length > 0 || expectedNorm) {
          const img = a.querySelector("img");
          const card = a.closest("article, [data-testid*='item'], [class*='feed-grid__item'], [class*='ItemBox'], li");
          const blob = [
            a.innerText || a.textContent || "",
            a.getAttribute("title") || "",
            a.getAttribute("aria-label") || "",
            img ? img.getAttribute("alt") || "" : "",
            card ? card.innerText || card.textContent || "" : "",
          ].join(" ");
          const blobNorm = form.norm(blob);
          if (expectedNorm && blobNorm.includes(expectedNorm)) {
            return { url: cleanUrl, matchedByTitle: true };
          }
          if (expectedWords.length > 0) {
            const hits = expectedWords.filter((w) => blobNorm.includes(w)).length;
            if (hits / expectedWords.length >= 0.5) {
              return { url: cleanUrl, matchedByTitle: true };
            }
          }
        }
      }

      if (firstUrl && allowFirstFallback) {
        return { url: firstUrl, matchedByTitle: false };
      }
      if (seen.size > 0 && !allowFirstFallback && expectedWords.length === 0) {
        return null;
      }
      await sleep(180);
    }
    return null;
  }

  async function attemptMarkPublished(folder, title, listingUrl, dedupeKey) {
    try {
      await sendMsg({
        action: "MARK_PUBLISHED",
        folder,
        listing_id: listingUrl || null,
      });
      if (dedupeKey) state.markedUrls.add(dedupeKey);
      state.postCard = {
        mode: "ok",
        folder,
        title: title || folder,
        listingUrl: listingUrl || "",
        error: "",
      };
    } catch (err) {
      if (dedupeKey) state.markedUrls.delete(dedupeKey);
      state.postCard = {
        mode: "error",
        folder,
        title: title || folder,
        listingUrl: listingUrl || "",
        error: err && err.message ? err.message : "Errore di connessione al server Oracle.",
      };
    }
    showHost();
    render();
  }

  async function checkPostPublish(route) {
    if (route === "auth" || route === "new") {
      state.postCard = null;
      return;
    }
    const currentUrl = `${location.origin}${location.pathname}`;
    if (state.dismissedPostUrl === currentUrl) {
      hideHost();
      return;
    }

    let active = null;
    try {
      const resp = await sendMsg({ action: "GET_ACTIVE_FILL" });
      active = resp.activeFill || null;
    } catch {
      hideHost();
      return;
    }

    // If background.js (chrome.tabs.onUpdated) already marked it right before content script ran,
    // still show the green confirmation card on /items/<digits>.
    if (!active || !active.folder) {
      if (route === "post_publish_item") {
        try {
          const lpResp = await sendMsg({ action: "GET_LAST_PUBLISHED" });
          const lp = lpResp.lastPublished;
          if (
            lp &&
            lp.folder &&
            lp.listingUrl === currentUrl &&
            Date.now() - Number(lp.publishedAt || 0) <= LAST_PUBLISHED_TTL_MS
          ) {
            state.postCard = {
              mode: "ok",
              folder: lp.folder,
              title: lp.title || lp.folder,
              listingUrl: lp.listingUrl,
              error: "",
            };
            showHost();
            render();
            return;
          }
        } catch {
          // ignore
        }
      }
      state.postCard = null;
      hideHost();
      return;
    }

    const age = Date.now() - Number(active.startedAt || 0);
    if (age > ACTIVE_FILL_TTL_MS) {
      state.postCard = null;
      hideHost();
      return;
    }

    const submitRecent = Boolean(
      active.submitClickedAt && Date.now() - Number(active.submitClickedAt) <= SUBMIT_RECENT_TTL_MS,
    );

    if (route === "post_publish_item") {
      if (state.markedUrls.has(currentUrl)) {
        state.postCard = {
          mode: "ok",
          folder: active.folder,
          title: active.title || active.folder,
          listingUrl: currentUrl,
          error: "",
        };
        showHost();
        render();
        return;
      }
      state.markedUrls.add(currentUrl);
      await attemptMarkPublished(active.folder, active.title, currentUrl, currentUrl);
      return;
    }

    if (route === "post_publish_member") {
      const found = await findNewlyPublishedListingUrl(active.title || "", submitRecent);
      if (submitRecent || (found && found.matchedByTitle)) {
        const targetUrl = found ? found.url : "";
        const dedupeKey = `${active.folder}:${targetUrl || currentUrl}`;
        if (state.markedUrls.has(dedupeKey)) return;
        state.markedUrls.add(dedupeKey);
        await attemptMarkPublished(active.folder, active.title, targetUrl, dedupeKey);
        return;
      }
      state.postCard = {
        mode: "confirm",
        folder: active.folder,
        title: active.title || active.folder,
        listingUrl: found ? found.url : "",
        error: "",
      };
      showHost();
      render();
      return;
    }

    // route === "other" (e.g. /, /catalog, /bumps/...): only act if user just clicked Carica
    if (submitRecent) {
      const dedupeKey = `${active.folder}:submit:${active.submitClickedAt}`;
      if (state.markedUrls.has(dedupeKey)) return;
      state.markedUrls.add(dedupeKey);
      await attemptMarkPublished(active.folder, active.title, "", dedupeKey);
      return;
    }

    state.postCard = null;
    hideHost();
  }

  /* --- Render --- */

  function render() {
    if (state.route !== "new") {
      if (!state.postCard) {
        hideHost();
        return;
      }
      showHost();
      const pc = state.postCard;
      const closePost = () => {
        state.dismissedPostUrl = `${location.origin}${location.pathname}`;
        state.postCard = null;
        hideHost();
      };

      if (pc.mode === "confirm") {
        containerEl.innerHTML = `
          <div class="vp-wrap">
            <div class="vp-header">
              <div class="vp-brand">
                <span class="vp-dot vp-dot-busy"></span>
                <span class="vp-title">Guardaroba</span>
              </div>
              <div class="vp-actions">
                <button class="vp-icon-btn" id="vp-close-post" title="Chiudi" aria-label="Chiudi">×</button>
              </div>
            </div>
            <div class="vp-post-card">
              <div class="vp-banner vp-warn" style="margin:0;">
                <div class="vp-banner-row"><span>Hai appena pubblicato questo articolo?</span></div>
              </div>
              <div class="vp-item-title" style="white-space:normal;">${escapeHtml(pc.title)}</div>
              <div class="vp-row">
                <button class="vp-btn vp-btn-ok" id="vp-confirm-pub" type="button" style="flex:1;">Sì, segna Pubblicato</button>
                <button class="vp-btn" id="vp-ignore-pub" type="button">No, ignora</button>
              </div>
            </div>
          </div>
        `;
        const btnClose = containerEl.querySelector("#vp-close-post");
        const btnConfirm = containerEl.querySelector("#vp-confirm-pub");
        const btnIgnore = containerEl.querySelector("#vp-ignore-pub");
        if (btnClose) btnClose.addEventListener("click", closePost);
        if (btnConfirm) {
          btnConfirm.addEventListener("click", async () => {
            btnConfirm.disabled = true;
            btnConfirm.textContent = "Salvataggio...";
            await attemptMarkPublished(pc.folder, pc.title, pc.listingUrl || "", "");
          });
        }
        if (btnIgnore) {
          btnIgnore.addEventListener("click", async () => {
            try {
              await sendMsg({ action: "CLEAR_ACTIVE_FILL" });
            } catch {
              // ignore
            }
            closePost();
          });
        }
        return;
      }

      if (pc.mode === "error") {
        containerEl.innerHTML = `
          <div class="vp-wrap">
            <div class="vp-header">
              <div class="vp-brand">
                <span class="vp-dot vp-dot-off"></span>
                <span class="vp-title">Guardaroba</span>
              </div>
              <div class="vp-actions">
                <button class="vp-icon-btn" id="vp-close-post" title="Chiudi" aria-label="Chiudi">×</button>
              </div>
            </div>
            <div class="vp-post-card">
              <div class="vp-banner vp-err" style="margin:0;">
                <div class="vp-banner-row"><span>Aggiornamento stato non riuscito</span></div>
                <span style="font-size:11.5px;font-weight:500;">${escapeHtml(pc.error || "Errore imprevisto")}</span>
              </div>
              <div class="vp-item-title" style="white-space:normal;">${escapeHtml(pc.title)}</div>
              <div class="vp-row">
                <button class="vp-btn vp-btn-primary" id="vp-retry-pub" type="button" style="flex:1;">Riprova</button>
                <button class="vp-btn" id="vp-dismiss-post" type="button">Chiudi</button>
              </div>
            </div>
          </div>
        `;
        const btnClose = containerEl.querySelector("#vp-close-post");
        const btnDismiss = containerEl.querySelector("#vp-dismiss-post");
        const btnRetry = containerEl.querySelector("#vp-retry-pub");
        if (btnClose) btnClose.addEventListener("click", closePost);
        if (btnDismiss) btnDismiss.addEventListener("click", closePost);
        if (btnRetry) {
          btnRetry.addEventListener("click", async () => {
            btnRetry.disabled = true;
            btnRetry.textContent = "Riprovo...";
            await attemptMarkPublished(pc.folder, pc.title, pc.listingUrl || "", "");
          });
        }
        return;
      }

      containerEl.innerHTML = `
        <div class="vp-wrap">
          <div class="vp-header">
            <div class="vp-brand">
              <span class="vp-dot"></span>
              <span class="vp-title">Guardaroba</span>
            </div>
            <div class="vp-actions">
              <button class="vp-icon-btn" id="vp-close-post" title="Chiudi" aria-label="Chiudi">×</button>
            </div>
          </div>
          <div class="vp-post-card">
            <div class="vp-banner vp-ok" style="margin:0;">
              <div class="vp-banner-row"><span>Pubblicato e salvato nell'Armadio!</span></div>
            </div>
            <div class="vp-item-title" style="white-space:normal;">${escapeHtml(pc.title)}</div>
            <div class="vp-row">
              <a class="vp-btn vp-btn-primary" href="https://www.vinted.it/items/new" style="flex:1;">Prossimo articolo →</a>
              <button class="vp-btn" id="vp-dismiss-post" type="button">Chiudi</button>
            </div>
          </div>
        </div>
      `;
      const btnClose = containerEl.querySelector("#vp-close-post");
      const btnDismiss = containerEl.querySelector("#vp-dismiss-post");
      if (btnClose) btnClose.addEventListener("click", closePost);
      if (btnDismiss) btnDismiss.addEventListener("click", closePost);
      return;
    }
    showHost();

    const approved = state.items.filter((i) => i.status === "approved");
    const analyzed = state.items.filter((i) => i.status === "analyzed");

    if (state.collapsed) {
      const dotCls = state.busy ? "vp-dot-busy" : state.configured && !state.errorText ? "" : "vp-dot-off";
      containerEl.innerHTML = `
        <button type="button" class="vp-pill" id="vp-expand">
          <span class="vp-dot ${dotCls}"></span>
          <span>Guardaroba (${approved.length})</span>
        </button>
      `;
      const expand = containerEl.querySelector("#vp-expand");
      if (expand) {
        expand.addEventListener("click", () => {
          state.collapsed = false;
          render();
        });
      }
      return;
    }

    const list = state.tab === "approved" ? approved : analyzed;
    const dotCls = state.busy ? "vp-dot-busy" : state.configured && !state.errorText ? "" : "vp-dot-off";

    let bannerHtml = "";
    if (state.statusText) {
      const toneCls =
        state.statusTone === "ok"
          ? "vp-ok"
          : state.statusTone === "warn"
            ? "vp-warn"
            : state.statusTone === "err"
              ? "vp-err"
              : "vp-info";
      const warnHtml = state.warnings.length
        ? `<ul class="vp-warn-list">${state.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`
        : "";
      const stopBtn = state.busy
        ? `<button type="button" class="vp-btn vp-btn-danger vp-btn-sm" id="vp-stop-fill">Ferma</button>`
        : "";
      const markBtn =
        !state.busy && (state.statusTone === "ok" || state.statusTone === "warn") && state.lastFilledFolder
          ? `<button type="button" class="vp-btn vp-btn-ok vp-btn-sm" id="vp-mark-pub">Segna già pubblicato</button>`
          : "";
      bannerHtml = `
        <div class="vp-banner ${toneCls}">
          <div class="vp-banner-row">
            <span>${escapeHtml(state.statusText)}</span>
            ${stopBtn}
          </div>
          ${warnHtml}
          ${markBtn}
        </div>
      `;
    }

    let bodyHtml = "";
    if (!state.configured) {
      bodyHtml = `
        <form class="vp-form" id="vp-cfg-form">
          <p class="vp-hint">Apri la PWA Guardaroba per sincronizzare in automatico, oppure inserisci i dati qui:</p>
          ${state.errorText ? `<div class="vp-banner vp-err" style="margin:0;">${escapeHtml(state.errorText)}</div>` : ""}
          <div>
            <label class="vp-label" for="vp-url">URL server Oracle</label>
            <input class="vp-input" id="vp-url" type="url" placeholder="https://telegram-bots.tail594c6e.ts.net" value="${escapeHtml(state.config.baseUrl)}" required>
          </div>
          <div>
            <label class="vp-label" for="vp-tok">Token API</label>
            <input class="vp-input" id="vp-tok" type="password" placeholder="WEB_API_TOKEN" value="${escapeHtml(state.config.token)}">
          </div>
          <button type="submit" class="vp-btn vp-btn-primary" ${state.loading ? "disabled" : ""}>
            ${state.loading ? "Connessione..." : "Testa e salva"}
          </button>
        </form>
      `;
    } else if (state.errorText) {
      bodyHtml = `
        <div class="vp-banner vp-err" style="margin:0;">
          <span>${escapeHtml(state.errorText)}</span>
          <button type="button" class="vp-btn vp-btn-sm" id="vp-retry">Riprova</button>
        </div>
      `;
    } else if (state.loading && state.items.length === 0) {
      bodyHtml = `<div class="vp-empty">Caricamento articoli...</div>`;
    } else if (list.length === 0) {
      bodyHtml = `<div class="vp-empty">${
        state.tab === "approved"
          ? "Nessun articolo approvato in attesa."
          : "Nessun articolo in revisione."
      }</div>`;
    } else {
      bodyHtml = list
        .map((it) => {
          const ld = it.listing_data || {};
          const meta = [ld.brand, ld.size, `${it.photo_count || 0} foto`].filter(Boolean).join(" · ");
          return `
            <div class="vp-item">
              <div class="vp-item-top">
                <div class="vp-item-title" title="${escapeHtml(ld.title || it.folder)}">${escapeHtml(ld.title || it.folder)}</div>
                <div class="vp-item-price">${escapeHtml(formatEuro(ld.price))}</div>
              </div>
              <div class="vp-item-meta">${escapeHtml(meta || it.folder)}</div>
              <button type="button" class="vp-btn vp-btn-primary vp-btn-sm vp-fill-btn" data-folder="${escapeHtml(it.folder)}" ${state.busy ? "disabled" : ""}>
                Compila
              </button>
            </div>
          `;
        })
        .join("");
    }

    containerEl.innerHTML = `
      <div class="vp-wrap">
        <div class="vp-header">
          <div class="vp-brand">
            <span class="vp-dot ${dotCls}"></span>
            <div>
              <div class="vp-title">Guardaroba</div>
              <div class="vp-subtitle">${state.configured ? "Oracle collegato" : "Da configurare"}</div>
            </div>
          </div>
          <div class="vp-actions">
            <button type="button" class="vp-icon-btn" id="vp-refresh" title="Aggiorna" aria-label="Aggiorna">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/></svg>
            </button>
            <button type="button" class="vp-icon-btn" id="vp-collapse" title="Riduci" aria-label="Riduci">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="5" y1="12" x2="19" y2="12"/></svg>
            </button>
          </div>
        </div>
        ${bannerHtml}
        ${
          state.configured
            ? `
          <div class="vp-tabs">
            <button type="button" class="vp-tab ${state.tab === "approved" ? "vp-active" : ""}" id="vp-tab-approved">Approvati (${approved.length})</button>
            <button type="button" class="vp-tab ${state.tab === "analyzed" ? "vp-active" : ""}" id="vp-tab-analyzed">Da rivedere (${analyzed.length})</button>
          </div>
        `
            : ""
        }
        <div class="vp-body">${bodyHtml}</div>
        <div class="vp-footer">
          <span>Il clic finale su Carica resta a te</span>
          <a href="https://cri5282.github.io/vinted-publisher/" target="_blank" rel="noopener noreferrer" style="color:#3b5ba9;font-weight:700;text-decoration:none;">PWA</a>
        </div>
      </div>
    `;

    const refreshBtn = containerEl.querySelector("#vp-refresh");
    if (refreshBtn) refreshBtn.addEventListener("click", () => refreshData());

    const collapseBtn = containerEl.querySelector("#vp-collapse");
    if (collapseBtn) {
      collapseBtn.addEventListener("click", () => {
        state.collapsed = true;
        render();
      });
    }

    const tabApp = containerEl.querySelector("#vp-tab-approved");
    if (tabApp) {
      tabApp.addEventListener("click", () => {
        state.tab = "approved";
        render();
      });
    }
    const tabAna = containerEl.querySelector("#vp-tab-analyzed");
    if (tabAna) {
      tabAna.addEventListener("click", () => {
        state.tab = "analyzed";
        render();
      });
    }

    const stopBtn = containerEl.querySelector("#vp-stop-fill");
    if (stopBtn) {
      stopBtn.addEventListener("click", () => {
        state.cancelRequested = true;
      });
    }

    const markBtn = containerEl.querySelector("#vp-mark-pub");
    if (markBtn) {
      markBtn.addEventListener("click", () => handleManualMarkPublished(state.lastFilledFolder));
    }

    const retryBtn = containerEl.querySelector("#vp-retry");
    if (retryBtn) retryBtn.addEventListener("click", () => refreshData());

    const cfgForm = containerEl.querySelector("#vp-cfg-form");
    if (cfgForm) {
      cfgForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const url = containerEl.querySelector("#vp-url").value;
        const tok = containerEl.querySelector("#vp-tok").value;
        handleSaveInlineConfig(url, tok);
      });
    }

    containerEl.querySelectorAll(".vp-fill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const folder = btn.getAttribute("data-folder");
        if (folder) fillItem(folder);
      });
    });
  }

  /* --- Passive submit observer (NEVER clicks Carica/submit) --- */

  function isVintedPublishTrigger(target) {
    if (!target || typeof target.closest !== "function") return false;
    if (hostEl && hostEl.contains(target)) return false;
    if (target.closest && target.closest(`#${HOST_ID}`)) return false;
    const btn = target.closest('button, [role="button"], input[type="submit"]');
    if (!btn) return false;
    const text = String(btn.innerText || btn.textContent || btn.value || "").trim();
    if (/bozza|draft/i.test(text)) return false;
    if (btn.matches && btn.matches('[data-testid="upload-form-save-button"]')) return true;
    const btnType = String(btn.getAttribute("type") || btn.type || "").toLowerCase();
    if (btnType === "submit") return true;
    return /^(carica|aggiungi|pubblica)$/i.test(text);
  }

  function recordSubmitClicked() {
    if (detectRoute() !== "new") return;
    const ts = Date.now();
    if (state.lastFilledFolder) {
      sendMsg({
        action: "SET_SUBMIT_CLICKED",
        folder: state.lastFilledFolder,
        title: state.lastFilledTitle || state.lastFilledFolder,
        submitClickedAt: ts,
      }).catch(() => {});
      return;
    }
    sendMsg({ action: "GET_ACTIVE_FILL" })
      .then((resp) => {
        const active = resp && resp.activeFill;
        if (active && active.folder) {
          sendMsg({
            action: "SET_SUBMIT_CLICKED",
            folder: active.folder,
            title: active.title || active.folder,
            submitClickedAt: ts,
          }).catch(() => {});
        }
      })
      .catch(() => {});
  }

  function installSubmitObserver() {
    if (globalThis.__VP_SUBMIT_OBSERVER_INSTALLED) return;
    globalThis.__VP_SUBMIT_OBSERVER_INSTALLED = true;

    document.addEventListener(
      "click",
      (ev) => {
        if (detectRoute() !== "new") return;
        if (isVintedPublishTrigger(ev.target)) {
          recordSubmitClicked();
        }
      },
      true,
    );

    document.addEventListener(
      "submit",
      (ev) => {
        if (detectRoute() !== "new") return;
        if (hostEl && hostEl.contains(ev.target)) return;
        recordSubmitClicked();
      },
      true,
    );
  }

  /* --- Route monitoring (SPA-friendly) --- */

  async function onRouteChange() {
    const urlKey = `${location.pathname}${location.hash}`;
    if (urlKey === state.lastUrlKey) return;
    state.lastUrlKey = urlKey;

    const route = detectRoute();
    state.route = route;

    if (route === "new") {
      const hashFolder = readHashFolder();
      if (hashFolder) {
        clearHash();
        state.lastUrlKey = `${location.pathname}${location.hash}`;
        state.pendingHashFolder = hashFolder;
      }
      showHost();
      await refreshData();
      if (state.pendingHashFolder && state.configured) {
        const target = state.pendingHashFolder;
        state.pendingHashFolder = null;
        await fillItem(target);
      }
      return;
    }

    if (route === "auth") {
      state.postCard = null;
      hideHost();
      return;
    }

    await checkPostPublish(route);
  }

  globalThis.__VP_VINTED_RECHECK = onRouteChange;

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg && msg.action === "FILL_FOLDER" && msg.folder) {
      state.route = "new";
      showHost();
      state.collapsed = false;
      fillItem(String(msg.folder));
      sendResponse({ ok: true });
      return true;
    }
    return false;
  });

  installSubmitObserver();
  window.addEventListener("popstate", () => onRouteChange());
  window.addEventListener("hashchange", () => onRouteChange());
  setInterval(() => onRouteChange(), 600);

  onRouteChange();
})();
