/* Background service worker: talks directly to the Oracle API using host_permissions. */
"use strict";

const CONFIG_KEY = "vp_config";
const ACTIVE_FILL_KEY = "vp_active_fill";
const LAST_PUBLISHED_KEY = "vp_last_published";
const REPUBLISH_KEY = "vp_republish_queue";
const PROFILE_URL_KEY = "vp_profile_url";
const VINTED_NEW_URL = "https://www.vinted.it/items/new";
const ACTIVE_FILL_TTL_MS = 30 * 60 * 1000;
const SUBMIT_RECENT_TTL_MS = 120 * 1000;
const LAST_PUBLISHED_TTL_MS = 45 * 1000;
const PWA_URL_PATTERNS = [
  "https://cri5282.github.io/vinted-publisher/*",
  "http://127.0.0.1:8765/*",
  "http://localhost:8765/*",
  "http://localhost:5173/*",
  "http://127.0.0.1:5173/*",
];

const markingFolders = new Set();

function normalizeBaseUrl(raw) {
  return String(raw || "")
    .trim()
    .replace(/\/+$/, "");
}

function normalizeConfig(cfg) {
  return {
    baseUrl: normalizeBaseUrl(cfg && cfg.baseUrl),
    token: String((cfg && cfg.token) || "").trim(),
  };
}

async function getConfig() {
  const data = await chrome.storage.local.get(CONFIG_KEY);
  return normalizeConfig(data[CONFIG_KEY] || {});
}

async function setConfig(cfg) {
  const normalized = normalizeConfig(cfg);
  await chrome.storage.local.set({ [CONFIG_KEY]: normalized });
  return normalized;
}

async function getActiveFill() {
  const data = await chrome.storage.local.get(ACTIVE_FILL_KEY);
  return data[ACTIVE_FILL_KEY] || null;
}

async function setActiveFill(entry) {
  await chrome.storage.local.set({ [ACTIVE_FILL_KEY]: entry });
  return entry;
}

async function clearActiveFill() {
  await chrome.storage.local.remove(ACTIVE_FILL_KEY);
}

async function getRepublishState() {
  const data = await chrome.storage.local.get(REPUBLISH_KEY);
  return data[REPUBLISH_KEY] || null;
}

async function setRepublishState(entry) {
  await chrome.storage.local.set({ [REPUBLISH_KEY]: entry });
  return entry;
}

async function clearRepublishState() {
  await chrome.storage.local.remove(REPUBLISH_KEY);
}

async function getProfileUrl() {
  const data = await chrome.storage.local.get(PROFILE_URL_KEY);
  return String(data[PROFILE_URL_KEY] || "");
}

async function setProfileUrl(rawUrl) {
  const clean = String(rawUrl || "").trim();
  if (!/^https:\/\/(www\.)?vinted\.it\/member\/\d+/i.test(clean)) {
    throw new Error("URL profilo Vinted non valido.");
  }
  await chrome.storage.local.set({ [PROFILE_URL_KEY]: clean });
  return clean;
}

function isAllowedVintedImageUrl(rawUrl) {
  try {
    const u = new URL(String(rawUrl || ""));
    if (u.protocol !== "https:") return false;
    const h = u.hostname.toLowerCase();
    return h === "vinted.net" || h.endsWith(".vinted.net") || h === "vinted.it" || h.endsWith(".vinted.it");
  } catch {
    return false;
  }
}

async function getLastPublished() {
  const data = await chrome.storage.local.get(LAST_PUBLISHED_KEY);
  return data[LAST_PUBLISHED_KEY] || null;
}

async function setLastPublished(entry) {
  await chrome.storage.local.set({ [LAST_PUBLISHED_KEY]: entry });
  return entry;
}

async function notifyPwaTabs(payload, actionName = "ITEMS_CHANGED") {
  if (!chrome.tabs || typeof chrome.tabs.query !== "function") return;
  try {
    const tabs = await chrome.tabs.query({ url: PWA_URL_PATTERNS });
    for (const tab of tabs || []) {
      if (tab && tab.id != null) {
        try {
          await chrome.tabs.sendMessage(tab.id, { action: actionName, ...payload });
        } catch {
          // Tab might not have content_pwa listener yet
        }
      }
    }
  } catch {
    // ignore tab query errors
  }
}

function isVintedPublishApiRequest(details) {
  if (!details || details.method !== "POST") return false;
  if (!(details.statusCode >= 200 && details.statusCode < 300)) return false;
  let u;
  try {
    u = new URL(String(details.url || ""));
  } catch {
    return false;
  }
  if (u.hostname !== "www.vinted.it" && u.hostname !== "vinted.it") return false;
  const p = u.pathname;
  if (/\/(drafts?|photos?|images?|comments?|offers?|favourites?|messages?|reports?|bump)\b/i.test(p)) {
    return false;
  }
  return /^\/(?:api\/v\d+|web\/api\/[^/]+)\/(?:item_upload\/)?items\/?$/i.test(p);
}

async function attachListingUrl(folder, listingUrl) {
  const cleanFolder = String(folder || "").trim();
  const cleanUrl = String(listingUrl || "").trim();
  if (!cleanFolder) throw new Error("Cartella articolo mancante.");
  if (!/^https:\/\/(?:www\.)?vinted\.it\/items\/\d+(?:[-/]|$)/i.test(cleanUrl)) {
    throw new Error("URL annuncio Vinted non valido.");
  }
  const cfg = await getConfig();
  await apiFetch(cfg, `/api/items/${encodeURIComponent(cleanFolder)}`, {
    method: "PATCH",
    body: JSON.stringify({ status: "published", listing_id: cleanUrl }),
  });
  const lp = await getLastPublished();
  await setLastPublished({
    folder: cleanFolder,
    title: (lp && lp.folder === cleanFolder && lp.title) || cleanFolder,
    listingUrl: cleanUrl,
    publishedAt: (lp && lp.folder === cleanFolder && lp.publishedAt) || Date.now(),
  });
  await notifyPwaTabs({
    folder: cleanFolder,
    status: "published",
    listing_id: cleanUrl,
  });
  return cleanUrl;
}

async function markFolderPublished(folder, listingId, opts = {}) {
  const cleanFolder = String(folder || "");
  if (!cleanFolder) throw new Error("Cartella articolo mancante.");
  if (markingFolders.has(cleanFolder)) {
    const last = await getLastPublished();
    return last && last.folder === cleanFolder ? last : null;
  }
  markingFolders.add(cleanFolder);
  try {
    const cfg = await getConfig();
    const payload = { status: "published" };
    if (listingId) payload.listing_id = String(listingId);
    const resp = await apiFetch(cfg, `/api/items/${encodeURIComponent(cleanFolder)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    const item = await resp.json();
    const active = await getActiveFill();
    const resolvedTitle =
      (active && active.folder === cleanFolder && active.title) ||
      (item && item.listing_data && item.listing_data.title) ||
      cleanFolder;
    await setLastPublished({
      folder: cleanFolder,
      title: resolvedTitle,
      listingUrl: listingId ? String(listingId) : "",
      publishedAt: Date.now(),
    });
    if (active && active.folder === cleanFolder) {
      await clearActiveFill();
    }
    await notifyPwaTabs({
      folder: cleanFolder,
      status: "published",
      listing_id: listingId ? String(listingId) : null,
    });
    if (opts && opts.notifyTabId != null && chrome.tabs && typeof chrome.tabs.sendMessage === "function") {
      try {
        await chrome.tabs.sendMessage(opts.notifyTabId, {
          action: "AUTO_PUBLISHED_NOTICE",
          folder: cleanFolder,
          title: resolvedTitle,
          listingUrl: listingId ? String(listingId) : "",
        });
      } catch {
        // Tab may have already navigated away
      }
    }
    return item;
  } finally {
    markingFolders.delete(cleanFolder);
  }
}

function arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 32768;
  const parts = [];
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, i + chunkSize);
    parts.push(String.fromCharCode.apply(null, slice));
  }
  return btoa(parts.join(""));
}

async function apiFetch(cfg, path, init = {}) {
  const conf = normalizeConfig(cfg);
  if (!conf.baseUrl) {
    throw new Error("Server Oracle non configurato: inserisci URL e token o apri la PWA Guardaroba.");
  }
  const url = path.startsWith("http://") || path.startsWith("https://") ? path : `${conf.baseUrl}${path}`;
  const headers = new Headers(init.headers || {});
  if (conf.token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${conf.token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let resp;
  try {
    resp = await fetch(url, { ...init, headers });
  } catch {
    throw new Error("Server Oracle non raggiungibile. Verifica la connessione e l'URL HTTPS.");
  }

  if (resp.status === 401 || resp.status === 403) {
    throw new Error("Token API non valido o mancante.");
  }
  if (!resp.ok) {
    let detail = `Errore server HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data && data.detail) detail = String(data.detail);
      else if (data && data.error) detail = String(data.error);
    } catch {
      // ignore non-json body
    }
    throw new Error(detail);
  }
  return resp;
}

function isVintedNewUrl(rawUrl) {
  try {
    const u = new URL(rawUrl);
    return (
      (u.hostname === "www.vinted.it" || u.hostname === "vinted.it") &&
      u.pathname.replace(/\/+$/, "") === "/items/new"
    );
  } catch {
    return false;
  }
}

async function handleMessage(msg, sender) {
  const action = msg && msg.action;

  switch (action) {
    case "GET_CONFIG": {
      const config = await getConfig();
      return { ok: true, config };
    }

    case "SET_CONFIG": {
      const config = await setConfig(msg.config || {});
      return { ok: true, config };
    }

    case "SYNC_CONFIG_FROM_PWA": {
      const incoming = normalizeConfig(msg.config || {});
      if (!incoming.baseUrl) {
        return { ok: true, synced: false, config: await getConfig() };
      }
      const existing = await getConfig();
      const merged = {
        baseUrl: incoming.baseUrl,
        token: incoming.token || existing.token,
      };
      await setConfig(merged);
      return { ok: true, synced: true, config: merged };
    }

    case "TEST_CONNECTION": {
      const candidate = msg.config ? normalizeConfig(msg.config) : await getConfig();
      const healthResp = await apiFetch(candidate, "/api/health");
      const health = await healthResp.json();
      const ovResp = await apiFetch(candidate, "/api/overview");
      const overview = await ovResp.json();
      return { ok: true, health, counts: overview.counts || null };
    }

    case "FETCH_ITEMS": {
      const cfg = await getConfig();
      const resp = await apiFetch(cfg, "/api/items");
      const data = await resp.json();
      return { ok: true, items: data.items || [] };
    }

    case "FETCH_ITEM": {
      const cfg = await getConfig();
      const folder = String(msg.folder || "");
      if (!folder) throw new Error("Cartella articolo mancante.");
      const resp = await apiFetch(cfg, `/api/items/${encodeURIComponent(folder)}`);
      const item = await resp.json();
      return { ok: true, item };
    }

    case "FETCH_PHOTO_BASE64": {
      const cfg = await getConfig();
      const photoPath = String(msg.photoPath || msg.url || "");
      if (!photoPath) throw new Error("URL foto mancante.");
      const resp = await apiFetch(cfg, photoPath, { headers: {} });
      const contentType = resp.headers.get("content-type") || "image/jpeg";
      const buf = await resp.arrayBuffer();
      return {
        ok: true,
        base64: arrayBufferToBase64(buf),
        contentType: contentType.split(";")[0].trim() || "image/jpeg",
      };
    }

    case "MARK_PUBLISHED": {
      const item = await markFolderPublished(msg.folder, msg.listing_id);
      return { ok: true, item };
    }

    case "ATTACH_LISTING_URL": {
      const listingUrl = await attachListingUrl(msg.folder, msg.listing_id);
      return { ok: true, listingUrl };
    }

    case "SET_ACTIVE_FILL": {
      const rep = await getRepublishState();
      if (rep && rep.stage === "filling") {
        await clearRepublishState();
      }
      const entry = {
        folder: String(msg.folder || ""),
        title: String(msg.title || msg.folder || ""),
        startedAt: Number(msg.startedAt || Date.now()),
        submitClickedAt: null,
        tabId: sender && sender.tab ? sender.tab.id : null,
      };
      await setActiveFill(entry);
      return { ok: true, activeFill: entry };
    }

    case "SET_SUBMIT_CLICKED": {
      const existing = await getActiveFill();
      const folder = (existing && existing.folder) || String(msg.folder || "");
      if (!folder) {
        return { ok: true, activeFill: existing };
      }
      const entry = {
        ...(existing || {}),
        folder,
        title: String(msg.title || "").trim() || (existing && existing.title) || folder,
        startedAt: (existing && existing.startedAt) || Date.now(),
        submitClickedAt: Number(msg.submitClickedAt || Date.now()),
        tabId: sender && sender.tab ? sender.tab.id : existing && existing.tabId != null ? existing.tabId : null,
      };
      await setActiveFill(entry);
      return { ok: true, activeFill: entry };
    }

    case "GET_ACTIVE_FILL": {
      return { ok: true, activeFill: await getActiveFill() };
    }

    case "GET_LAST_PUBLISHED": {
      return { ok: true, lastPublished: await getLastPublished() };
    }

    case "CLEAR_ACTIVE_FILL": {
      await clearActiveFill();
      return { ok: true };
    }

    case "SAVE_STYLE": {
      const cfg = await getConfig();
      const listings = Array.isArray(msg.listings) ? msg.listings : [];
      const resp = await apiFetch(cfg, "/api/style", {
        method: "PUT",
        body: JSON.stringify({ listings }),
      });
      const data = await resp.json();
      await notifyPwaTabs({ status: "style_updated", count: data.saved || listings.length });
      return { ok: true, ...data };
    }

    case "FETCH_EXTERNAL_IMAGE_BASE64": {
      const imgUrl = String(msg.url || "");
      if (!isAllowedVintedImageUrl(imgUrl)) {
        throw new Error("URL immagine non consentito (ammessi solo domini vinted.net / vinted.it).");
      }
      let resp;
      try {
        resp = await fetch(imgUrl);
      } catch {
        throw new Error("Download foto da Vinted non riuscito.");
      }
      if (!resp.ok) {
        throw new Error(`Errore download foto HTTP ${resp.status}`);
      }
      const contentType = resp.headers.get("content-type") || "image/jpeg";
      const buf = await resp.arrayBuffer();
      return {
        ok: true,
        base64: arrayBufferToBase64(buf),
        contentType: contentType.split(";")[0].trim() || "image/jpeg",
      };
    }

    case "GET_PROFILE_URL": {
      return { ok: true, url: await getProfileUrl() };
    }

    case "SET_PROFILE_URL": {
      const url = await setProfileUrl(msg.url);
      await notifyPwaTabs({ url }, "PROFILE_URL_CHANGED");
      return { ok: true, url };
    }

    case "GET_REPUBLISH_STATE": {
      return { ok: true, republish: await getRepublishState() };
    }

    case "START_REPUBLISH_QUEUE": {
      await clearActiveFill();
      const items = Array.isArray(msg.items) ? msg.items : [];
      const entry = {
        items,
        currentIndex: 0,
        stage: items.length > 0 ? "scraping" : "done",
        activeDraft: null,
        completed: [],
        startedAt: Date.now(),
      };
      await setRepublishState(entry);
      return { ok: true, republish: entry };
    }

    case "START_REPUBLISH_DRAFT": {
      const draft = msg.draft && typeof msg.draft === "object" ? msg.draft : null;
      if (!draft) throw new Error("Dati annuncio mancanti.");
      await clearActiveFill();
      const prev = msg.preserveQueue ? await getRepublishState() : null;
      const entry = {
        items: prev && Array.isArray(prev.items) ? prev.items : [],
        currentIndex: prev && typeof prev.currentIndex === "number" ? prev.currentIndex : 0,
        completed: prev && Array.isArray(prev.completed) ? prev.completed : [],
        stage: "filling",
        activeDraft: {
          ...draft,
          startedAt: Date.now(),
          submitClickedAt: null,
          newListingUrl: "",
        },
        startedAt: (prev && prev.startedAt) || Date.now(),
      };
      await setRepublishState(entry);
      return { ok: true, republish: entry };
    }

    case "SET_REPUBLISH_SUBMIT_CLICKED": {
      const rep = await getRepublishState();
      if (rep && rep.activeDraft) {
        rep.activeDraft.submitClickedAt = Number(msg.submitClickedAt || Date.now());
        await setRepublishState(rep);
      }
      return { ok: true, republish: rep };
    }

    case "MARK_REPUBLISH_RECREATED": {
      const rep = await getRepublishState();
      if (rep && rep.activeDraft) {
        rep.stage = "awaiting_delete";
        rep.activeDraft.newListingUrl = String(msg.newListingUrl || "");
        await setRepublishState(rep);
      }
      return { ok: true, republish: rep };
    }

    case "COMPLETE_REPUBLISH_ITEM": {
      const rep = await getRepublishState();
      if (!rep) return { ok: true, republish: null, nextItem: null };
      const doneDraft = rep.activeDraft;
      const completed = Array.isArray(rep.completed) ? [...rep.completed] : [];
      if (doneDraft) {
        completed.push({
          oldId: String(doneDraft.sourceItemId || ""),
          title: String(doneDraft.title || ""),
          newUrl: String(doneDraft.newListingUrl || ""),
          deletedAt: msg.deleted ? Date.now() : null,
        });
      }
      const items = Array.isArray(rep.items) ? rep.items : [];
      const nextIndex = items.length > 0 ? Number(rep.currentIndex || 0) + 1 : 0;
      const hasNext = items.length > 0 && nextIndex < items.length;
      const nextItem = hasNext ? items[nextIndex] : null;
      const updated = {
        ...rep,
        items,
        completed,
        currentIndex: hasNext ? nextIndex : items.length,
        activeDraft: null,
        stage: hasNext ? "scraping" : "done",
      };
      await setRepublishState(updated);
      return { ok: true, republish: updated, nextItem };
    }

    case "CLEAR_REPUBLISH_STATE": {
      await clearRepublishState();
      return { ok: true };
    }

    case "OPEN_VINTED_FILL": {
      const folder = String(msg.folder || "");
      if (!folder) throw new Error("Articolo non specificato.");
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      const activeTab = tabs && tabs[0];
      if (activeTab && activeTab.id != null && isVintedNewUrl(activeTab.url || "")) {
        try {
          await chrome.tabs.sendMessage(activeTab.id, { action: "FILL_FOLDER", folder });
          return { ok: true, reusedTab: true };
        } catch {
          // Content script may not be ready yet; fall back to opening/updating URL with hash
        }
      }
      const targetUrl = `${VINTED_NEW_URL}#vp_folder=${encodeURIComponent(folder)}`;
      await chrome.tabs.create({ url: targetUrl });
      return { ok: true, reusedTab: false };
    }

    default:
      return { ok: false, error: `Azione non supportata: ${String(action)}` };
  }
}

if (chrome.webRequest && chrome.webRequest.onCompleted && typeof chrome.webRequest.onCompleted.addListener === "function") {
  chrome.webRequest.onCompleted.addListener(
    (details) => {
      if (!isVintedPublishApiRequest(details)) return;
      (async () => {
        try {
          const rep = await getRepublishState();
          if (rep && rep.stage === "filling" && rep.activeDraft) {
            const repAge = Date.now() - Number(rep.activeDraft.startedAt || rep.startedAt || 0);
            if (repAge <= ACTIVE_FILL_TTL_MS) {
              const now = Date.now();
              rep.activeDraft.submitClickedAt = now;
              rep.activeDraft.apiPublishConfirmedAt = now;
              await setRepublishState(rep);
              return;
            }
          }

          const active = await getActiveFill();
          if (!active || !active.folder) return;
          if (Date.now() - Number(active.startedAt || 0) >= ACTIVE_FILL_TTL_MS) return;
          if (active.tabId != null && details.tabId >= 0 && active.tabId !== details.tabId) return;
          const notifyTabId = details.tabId >= 0 ? details.tabId : active.tabId;
          await markFolderPublished(active.folder, null, { notifyTabId });
        } catch {
          // Keep vp_active_fill intact so redirect/content script can retry visibly
        }
      })();
    },
    { urls: ["https://www.vinted.it/*", "https://vinted.it/*"], types: ["xmlhttprequest", "other"] },
  );
}

if (chrome.tabs && chrome.tabs.onUpdated && typeof chrome.tabs.onUpdated.addListener === "function") {
  chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
    if (!changeInfo || !changeInfo.url) return;
    let u;
    try {
      u = new URL(changeInfo.url);
    } catch {
      return;
    }
    if (u.hostname !== "www.vinted.it" && u.hostname !== "vinted.it") return;
    const p = u.pathname.replace(/\/+$/, "");
    if (p === "/items/new" || /\/edit$/.test(p)) return;
    if (/^(?:\/member)?\/(login|signup|register)\b/i.test(p)) return;

    const isItemUrl = /^\/items\/\d+(?:[-/]|$)/.test(p);
    const listingUrl = isItemUrl ? `${u.origin}${u.pathname}` : null;

    (async () => {
      try {
        const active = await getActiveFill();
        if (active && active.folder) {
          if (active.tabId != null && active.tabId !== tabId) return;
          if (Date.now() - Number(active.startedAt || 0) >= ACTIVE_FILL_TTL_MS) return;
          const submitRecent = Boolean(
            active.submitClickedAt && Date.now() - Number(active.submitClickedAt) <= SUBMIT_RECENT_TTL_MS,
          );
          if (isItemUrl || submitRecent) {
            await markFolderPublished(active.folder, listingUrl);
          }
          return;
        }
        if (isItemUrl) {
          const lp = await getLastPublished();
          if (
            lp &&
            lp.folder &&
            !lp.listingUrl &&
            Date.now() - Number(lp.publishedAt || 0) <= LAST_PUBLISHED_TTL_MS
          ) {
            await attachListingUrl(lp.folder, listingUrl);
          }
        }
      } catch {
        // Keep vp_active_fill intact so content_vinted.js can show a visible retry UI
      }
    })();
  });
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  handleMessage(msg, sender)
    .then((res) => sendResponse(res))
    .catch((err) => sendResponse({ ok: false, error: err && err.message ? err.message : String(err) }));
  return true;
});
