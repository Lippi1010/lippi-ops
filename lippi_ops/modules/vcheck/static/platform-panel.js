(function () {
  const actions = {
    users: "用户管理",
    settings: "系统设置",
    about: "关于",
  };
  const triggerSelector = '[data-ops-action="users"],[data-ops-action="settings"],[data-ops-action="about"],a[href="#users"],a[href="#settings"],a[href="#about"],a[href="/#users"],a[href="/#settings"],a[href="/#about"]';

  function currentVersion() {
    const nodes = Array.from(document.querySelectorAll("script[src*='?v='],link[href*='?v=']"));
    for (const node of nodes) {
      const source = node.getAttribute("src") || node.getAttribute("href") || "";
      const match = source.match(/[?&]v=([^&]+)/);
      if (match) return decodeURIComponent(match[1]);
    }
    return "";
  }

  function ensureOverlay() {
    let overlay = document.getElementById("platformPanelOverlay");
    if (overlay) return overlay;
    overlay = document.createElement("div");
    overlay.id = "platformPanelOverlay";
    overlay.className = "platform-panel-overlay";
    document.body.appendChild(overlay);
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay) closePanel();
    });
    return overlay;
  }

  function bindClose(overlay) {
    overlay.querySelectorAll("[data-platform-panel-close]").forEach((button) => {
      button.addEventListener("click", closePanel);
    });
  }

  function openSidePanel(action) {
    const overlay = ensureOverlay();
    overlay.className = "platform-panel-overlay platform-panel-side active";
    overlay.innerHTML = `
      <section class="platform-panel-card platform-panel-side-card" role="dialog" aria-modal="true" aria-label="${actions[action]}">
        <iframe class="platform-panel-frame" title="${actions[action]}" src="/?ops_panel=${encodeURIComponent(action)}#${encodeURIComponent(action)}"></iframe>
      </section>
    `;
  }

  function openAboutPanel() {
    const version = currentVersion() || "-";
    const overlay = ensureOverlay();
    overlay.className = "platform-panel-overlay platform-panel-about active";
    overlay.innerHTML = `
      <section class="platform-about-card" role="dialog" aria-modal="true" aria-labelledby="platformAboutTitle">
        <div class="platform-about-head">
          <h2 id="platformAboutTitle">关于</h2>
          <button class="platform-panel-close" type="button" data-platform-panel-close>关闭</button>
        </div>
        <div class="platform-about-lines">
          <p><span>产品：</span><strong>Lippi Ops</strong></p>
          <p><span>版本：</span><strong>${escapeHtml(version)}</strong></p>
          <p><span>支持联系：</span><strong>Lippi</strong></p>
        </div>
      </section>
    `;
    bindClose(overlay);
  }

  function openAction(action) {
    if (!actions[action]) return false;
    if (action === "about") openAboutPanel();
    else openSidePanel(action);
    return true;
  }

  function closePanel() {
    const overlay = document.getElementById("platformPanelOverlay");
    if (!overlay) return;
    overlay.classList.remove("active");
    overlay.querySelectorAll("iframe").forEach((frame) => {
      frame.src = "about:blank";
    });
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    }[ch]));
  }

  function applyPanelTheme(theme) {
    const legacy = { paper: "warm", ocean: "blue", graphite: "dark", premium: "dark", light: "clear" };
    const allowed = new Set(["clear", "cloud", "blue", "green", "warm", "dark"]);
    const next = allowed.has(theme) ? theme : (legacy[theme] || "clear");
    document.documentElement.dataset.theme = next;
    localStorage.setItem("lippi-ops-theme", next);
    localStorage.setItem("lippiTheme", next);
    localStorage.setItem("lippipulse-theme", next);
  }

  function findTrigger(event) {
    const target = event.target;
    if (target && typeof target.closest === "function") return target.closest(triggerSelector);
    const path = typeof event.composedPath === "function" ? event.composedPath() : [];
    return path.find((node) => node && typeof node.matches === "function" && node.matches(triggerSelector)) || null;
  }

  function actionFromTrigger(trigger) {
    return trigger.dataset.opsAction || (trigger.getAttribute("href") || "").replace(/^\/?#/, "");
  }

  function handleAction(event, actionOverride) {
    const trigger = actionOverride ? null : findTrigger(event);
    const action = actionOverride || (trigger ? actionFromTrigger(trigger) : "");
    if (!openAction(action)) return true;
    if (event) {
      event.preventDefault();
      event.stopPropagation();
      if (typeof event.stopImmediatePropagation === "function") event.stopImmediatePropagation();
    }
    return false;
  }

  function bindDirectTriggers() {
    document.querySelectorAll(triggerSelector).forEach((trigger) => {
      if (trigger.dataset.platformPanelBound === "1") return;
      trigger.dataset.platformPanelBound = "1";
      trigger.addEventListener("click", handleAction);
    });
  }

  document.addEventListener("click", (event) => {
    const trigger = findTrigger(event);
    if (!trigger) return;
    handleAction(event);
  }, true);

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindDirectTriggers);
  } else {
    bindDirectTriggers();
  }

  window.LippiOpsPlatformPanel = {
    open: openAction,
    close: closePanel,
    handleAction,
  };

  window.addEventListener("message", (event) => {
    if (event.data && event.data.type === "lippi-ops-panel-close") closePanel();
    if (event.data && event.data.type === "lippi-ops-theme-change") applyPanelTheme(event.data.theme);
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closePanel();
  });
})();
