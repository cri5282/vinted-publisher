/* Content script injected on the Guardaroba PWA to advertise installation and sync server config. */
(function () {
  "use strict";

  const STORAGE_KEY = "vinted_publisher_server_v1";
  const EXT_VERSION = "0.2.0";

  document.documentElement.dataset.vpExtension = EXT_VERSION;

  function syncFromLocalStorage() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") return;
      const baseUrl = String(parsed.baseUrl || "").trim().replace(/\/+$/, "");
      const token = String(parsed.token || "").trim();
      if (!baseUrl) return;
      chrome.runtime.sendMessage(
        { action: "SYNC_CONFIG_FROM_PWA", config: { baseUrl, token } },
        () => {
          // Ignore transient extension reload errors
          void chrome.runtime.lastError;
        },
      );
    } catch {
      // ignore invalid JSON or storage access errors
    }
  }

  syncFromLocalStorage();

  window.addEventListener("vp-config-saved", (ev) => {
    const detail = ev && ev.detail;
    if (detail && detail.baseUrl) {
      chrome.runtime.sendMessage(
        {
          action: "SYNC_CONFIG_FROM_PWA",
          config: {
            baseUrl: String(detail.baseUrl || "").trim().replace(/\/+$/, ""),
            token: String(detail.token || "").trim(),
          },
        },
        () => {
          void chrome.runtime.lastError;
        },
      );
      return;
    }
    syncFromLocalStorage();
  });

  window.addEventListener("storage", (ev) => {
    if (!ev.key || ev.key === STORAGE_KEY) {
      syncFromLocalStorage();
    }
  });

  if (chrome && chrome.runtime && chrome.runtime.onMessage) {
    chrome.runtime.onMessage.addListener((msg) => {
      if (msg && msg.action === "ITEMS_CHANGED") {
        window.dispatchEvent(new CustomEvent("vp-items-changed", { detail: msg }));
      }
    });
  }
})();
