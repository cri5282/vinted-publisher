/* Popup UI controller for Guardaroba — Compilatore Vinted (v0.3.0). */
(function () {
  "use strict";

  const connDot = document.getElementById("conn-dot");
  const connText = document.getElementById("conn-text");
  const settingsPanel = document.getElementById("settings-panel");
  const settingsForm = document.getElementById("settings-form");
  const settingsMsg = document.getElementById("settings-msg");
  const inpUrl = document.getElementById("inp-url");
  const inpToken = document.getElementById("inp-token");
  const btnSaveCfg = document.getElementById("btn-save-cfg");
  const btnSettings = document.getElementById("btn-settings");
  const btnRefresh = document.getElementById("btn-refresh");
  const tabsBar = document.getElementById("tabs-bar");
  const tabApproved = document.getElementById("tab-approved");
  const tabAnalyzed = document.getElementById("tab-analyzed");
  const itemsBody = document.getElementById("items-body");
  const linkProfile = document.getElementById("link-profile");
  const repubBanner = document.getElementById("republish-banner");
  const repubBannerText = document.getElementById("republish-banner-text");
  const repubResumeLink = document.getElementById("republish-resume-link");

  let activeTab = "approved";
  let items = [];
  let configured = false;

  function sendMsg(payload) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(payload, (resp) => {
        if (chrome.runtime.lastError) {
          reject(new Error(chrome.runtime.lastError.message));
          return;
        }
        if (!resp || resp.ok === false) {
          reject(new Error((resp && resp.error) || "Errore sconosciuto."));
          return;
        }
        resolve(resp);
      });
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

  function setConn(state, text) {
    connDot.className = "pp-dot" + (state === "ok" ? " ok" : state === "err" ? " err" : "");
    connText.textContent = text;
  }

  function showSettingsMsg(tone, text) {
    settingsMsg.className = `pp-msg ${tone}`;
    settingsMsg.textContent = text;
  }

  function renderItems() {
    const approved = items.filter((i) => i.status === "approved");
    const analyzed = items.filter((i) => i.status === "analyzed");
    tabApproved.textContent = `Approvati (${approved.length})`;
    tabAnalyzed.textContent = `Da rivedere (${analyzed.length})`;
    tabApproved.classList.toggle("active", activeTab === "approved");
    tabAnalyzed.classList.toggle("active", activeTab === "analyzed");

    if (!configured) {
      tabsBar.classList.add("hidden");
      itemsBody.innerHTML =
        '<div class="pp-empty">Configura il server Oracle qui sopra oppure apri la PWA Guardaroba.</div>';
      return;
    }

    tabsBar.classList.remove("hidden");
    const list = activeTab === "approved" ? approved : analyzed;
    if (list.length === 0) {
      itemsBody.innerHTML = `<div class="pp-empty">${
        activeTab === "approved"
          ? "Nessun articolo approvato in attesa."
          : "Nessun articolo da rivedere."
      }</div>`;
      return;
    }

    itemsBody.innerHTML = list
      .map((it) => {
        const ld = it.listing_data || {};
        const meta = [ld.brand, ld.size, `${it.photo_count || 0} foto`].filter(Boolean).join(" · ");
        return `
          <div class="pp-item">
            <div class="pp-item-top">
              <div class="pp-item-title" title="${escapeHtml(ld.title || it.folder)}">${escapeHtml(ld.title || it.folder)}</div>
              <div class="pp-item-price">${escapeHtml(formatEuro(ld.price))}</div>
            </div>
            <div class="pp-item-meta">${escapeHtml(meta || it.folder)}</div>
            <button type="button" class="pp-btn pp-btn-primary pp-open-btn" data-folder="${escapeHtml(it.folder)}">
              Compila su Vinted
            </button>
          </div>
        `;
      })
      .join("");

    itemsBody.querySelectorAll(".pp-open-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const folder = btn.getAttribute("data-folder");
        if (!folder) return;
        btn.disabled = true;
        btn.textContent = "Apertura...";
        try {
          await sendMsg({ action: "OPEN_VINTED_FILL", folder });
          window.close();
        } catch (e) {
          btn.disabled = false;
          btn.textContent = "Compila su Vinted";
          setConn("err", e.message);
        }
      });
    });
  }

  async function loadProfileAndRepublish() {
    try {
      const pResp = await sendMsg({ action: "GET_PROFILE_URL" });
      if (pResp && pResp.url && linkProfile) {
        linkProfile.href = pResp.url;
      }
    } catch {
      // ignore
    }

    try {
      const rResp = await sendMsg({ action: "GET_REPUBLISH_STATE" });
      const rep = rResp && rResp.republish;
      if (rep && (rep.stage === "filling" || rep.stage === "awaiting_delete") && rep.activeDraft) {
        repubBanner.classList.remove("hidden");
        if (rep.stage === "awaiting_delete" && rep.activeDraft.sourceUrl) {
          repubBannerText.textContent = "Vecchio annuncio da eliminare";
          repubResumeLink.href = `${rep.activeDraft.sourceUrl}#vp_delete_old=1`;
        } else {
          repubBannerText.textContent = "Ripubblicazione in corso";
          repubResumeLink.href = "https://www.vinted.it/items/new#vp_republish=1";
        }
      } else {
        repubBanner.classList.add("hidden");
      }
    } catch {
      repubBanner.classList.add("hidden");
    }
  }

  async function loadAll() {
    await loadProfileAndRepublish();
    try {
      const cfgResp = await sendMsg({ action: "GET_CONFIG" });
      const cfg = cfgResp.config || { baseUrl: "", token: "" };
      inpUrl.value = cfg.baseUrl || "";
      inpToken.value = cfg.token || "";
      configured = Boolean(cfg.baseUrl);
      if (!configured) {
        setConn("err", "Non configurato");
        settingsPanel.classList.remove("hidden");
        renderItems();
        return;
      }

      setConn("", "Sincronizzazione...");
      const res = await sendMsg({ action: "FETCH_ITEMS" });
      items = res.items || [];
      setConn("ok", "Oracle connesso");
      renderItems();
    } catch (e) {
      setConn("err", "Errore connessione");
      itemsBody.innerHTML = `<div class="pp-empty">${escapeHtml(e.message)}</div>`;
    }
  }

  btnSettings.addEventListener("click", () => {
    settingsPanel.classList.toggle("hidden");
  });

  btnRefresh.addEventListener("click", () => loadAll());

  tabApproved.addEventListener("click", () => {
    activeTab = "approved";
    renderItems();
  });

  tabAnalyzed.addEventListener("click", () => {
    activeTab = "analyzed";
    renderItems();
  });

  settingsForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const baseUrl = inpUrl.value.trim().replace(/\/+$/, "");
    const token = inpToken.value.trim();
    if (!baseUrl) {
      showSettingsMsg("err", "Inserisci l'URL HTTPS del server Oracle.");
      return;
    }
    btnSaveCfg.disabled = true;
    settingsMsg.classList.add("hidden");
    try {
      const res = await sendMsg({
        action: "TEST_CONNECTION",
        config: { baseUrl, token },
      });
      await sendMsg({ action: "SET_CONFIG", config: { baseUrl, token } });
      showSettingsMsg("ok", `Connesso (${res.health && res.health.domain ? res.health.domain : "Oracle"}).`);
      configured = true;
      await loadAll();
      setTimeout(() => settingsPanel.classList.add("hidden"), 700);
    } catch (err) {
      showSettingsMsg("err", err.message);
    } finally {
      btnSaveCfg.disabled = false;
    }
  });

  loadAll();
})();
