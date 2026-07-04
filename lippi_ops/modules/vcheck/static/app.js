const $ = (id) => document.getElementById(id);

const MODULE_BASE = hasPrefix(window.location.pathname, "/vcheck") ? "/vcheck" : "";
const API_BASE = `${MODULE_BASE}/api`;
const USING_OPS_SESSION = MODULE_BASE === "/vcheck";

let currentView = "dashboard";
let currentUser = { username: "", role: "", display_role: "" };
let runDetail = null;
let detailTab = "findings";
let detailSort = { key: "severity", dir: "desc" };
let vcenterCache = [];
let runsCache = [];
let riskPage = 1;
let riskTotal = 0;
let riskCategory = "";
let runPage = 1;
let runTotal = 0;
const rangeAnchors = {};

const titles = {
  dashboard: "工作台",
  risks: "风险中心",
  vcenters: "vCenter 管理",
  runs: "巡检中心",
  runDetail: "巡检详情",
  rules: "策略配置",
  settings: "系统设置",
};

const labels = {
  severity: { critical: "严重", high: "高", medium: "中", low: "低" },
  status: { new: "新发现", ongoing: "持续中", acknowledged: "已确认", ignored: "已忽略", recovered: "已恢复" },
  objectType: { VM: "虚拟机", ESXi: "主机", Datastore: "存储", Cluster: "集群" },
  category: { capacity: "容量", snapshot: "快照", vmtools: "VMware Tools", inventory: "资产", host: "主机", cluster: "集群", baseline: "基线" },
};

const severityOrder = { critical: 4, high: 3, medium: 2, low: 1 };
const themes = ["clear", "cloud", "blue", "green", "warm", "dark"];

function apiUrl(path) {
  const value = String(path || "");
  if (hasPrefix(value, "/api/")) return `${API_BASE}${value.slice(4)}`;
  if (hasPrefix(value, "/")) return `${API_BASE}${value}`;
  return `${API_BASE}/${value}`;
}

function authHeaders() {
  return {};
}

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  const res = await fetch(apiUrl(path), { ...options, headers, credentials: "same-origin" });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("请重新登录 Lippi Ops");
  }
  if (!res.ok) {
    const text = await res.text();
    throw new Error(readableError(text));
  }
  return res.json();
}

function readableError(text) {
  try {
    const data = JSON.parse(text);
    return data.detail || text;
  } catch {
    return text || "请求失败";
  }
}

function canOperate() {
  return ["superadmin", "admin"].includes(currentUser.role);
}

function isSuper() {
  return currentUser.role === "superadmin";
}

function applyAccess() {
  document.querySelectorAll("[data-write-only]").forEach((item) => item.classList.toggle("hidden", !canOperate()));
  document.querySelectorAll("[data-super-only]").forEach((item) => item.classList.toggle("hidden", !isSuper()));
  if (!canOperate() && ["vcenters", "rules"].includes(currentView)) setView("dashboard");
}

function setTheme(name) {
  document.documentElement.dataset.theme = name;
  localStorage.setItem("lippiTheme", name);
  document.querySelectorAll("[data-theme-choice]").forEach((item) => item.classList.toggle("active", item.dataset.themeChoice === name));
}

function preferredTheme() {
  const opsTheme = localStorage.getItem("lippi-ops-theme");
  const opsThemeMap = { clear: "clear", cloud: "cloud", blue: "blue", green: "green", warm: "warm", dark: "dark", paper: "warm", ocean: "blue", graphite: "dark", premium: "dark", light: "clear" };
  if (opsTheme) return opsThemeMap[opsTheme] || "clear";
  const migrationKey = "lippiPremiumDefaultV147";
  if (!localStorage.getItem(migrationKey)) {
    localStorage.setItem(migrationKey, "1");
    return "clear";
  }
  return opsThemeMap[localStorage.getItem("lippiTheme")] || localStorage.getItem("lippiTheme") || "clear";
}

function showApp(show) {
  $("appView").classList.toggle("hidden", !show);
}

function enhanceSearchInputs() {
  document.querySelectorAll('input[id$="Search"], input[placeholder*="搜索"]').forEach((input) => {
    if (input.dataset.clearableSearch === "1") return;
    input.dataset.clearableSearch = "1";
    const wrapper = document.createElement("span");
    wrapper.className = "search-clear-wrap";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "search-clear-btn hidden";
    button.setAttribute("aria-label", "清空搜索");
    button.title = "清空搜索";
    button.textContent = "×";
    input.parentNode.insertBefore(wrapper, input);
    wrapper.appendChild(input);
    wrapper.appendChild(button);

    const update = () => button.classList.toggle("hidden", !input.value);
    input.addEventListener("input", update);
    button.addEventListener("click", () => {
      if (input.value) {
        input.value = "";
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
      input.focus();
      update();
    });
    update();
  });
}

function enhanceListCollapse() {
  document.querySelectorAll(".view .table-wrap").forEach((body, index) => {
    if (body.dataset.listCollapse === "1") return;
    if (body.previousElementSibling?.classList?.contains("list-top-controls")) {
      body.dataset.listCollapse = "1";
      return;
    }
    const controls = document.createElement("div");
    controls.className = "list-top-controls";
    const button = document.createElement("button");
    button.className = "ghost";
    button.type = "button";
    button.textContent = "折叠清单";
    button.addEventListener("click", () => {
      const collapsed = body.classList.toggle("collapsed-list");
      button.textContent = collapsed ? "展开清单" : "折叠清单";
    });
    controls.appendChild(button);
    body.parentNode.insertBefore(controls, body);
    body.dataset.listCollapse = "1";
  });
}

async function bootstrap() {
  setTheme(preferredTheme());
  applyCronToSchedule($("vcForm"), "0 2 * * *");
  updateClock();
  setInterval(updateClock, 1000);
  try {
    currentUser = await api("/api/auth/me");
    renderCurrentUser();
    showApp(true);
    enhanceSearchInputs();
    enhanceListCollapse();
    applyAccess();
    await refresh();
  } catch (err) {
    if (String(err && err.message || "").includes("请重新登录")) {
      window.location.href = "/login";
      return;
    }
    showApp(true);
    enhanceSearchInputs();
    enhanceListCollapse();
    toast(`vCheck 初始化失败：${err.message || err}`, "danger");
  }
}

$("sidebarLogoutBtn").addEventListener("click", logout);
$("riskFilter").addEventListener("change", loadRisks);
$("riskSeverity").addEventListener("change", loadRisks);
$("riskSort").addEventListener("change", loadRisks);
$("riskSearch").addEventListener("input", debounce(loadRisks, 250));
$("resetRiskFiltersBtn").addEventListener("click", resetRiskFilters);
$("riskPrevBtn").addEventListener("click", () => { if (riskPage > 1) { riskPage -= 1; loadRisks(false); } });
$("riskNextBtn").addEventListener("click", () => { if (riskPage * 50 < riskTotal) { riskPage += 1; loadRisks(false); } });
$("riskTopPrevBtn").addEventListener("click", () => { if (riskPage > 1) { riskPage -= 1; loadRisks(false); } });
$("riskTopNextBtn").addEventListener("click", () => { if (riskPage * 50 < riskTotal) { riskPage += 1; loadRisks(false); } });
$("riskToggleListBtn").addEventListener("click", () => toggleList("riskRows", "riskToggleListBtn"));
$("runSearch").addEventListener("input", renderRuns);
$("runStatusFilter").addEventListener("change", renderRuns);
$("runRiskFilter").addEventListener("change", renderRuns);
$("resetRunFiltersBtn").addEventListener("click", resetRunFilters);
$("runPrevBtn").addEventListener("click", () => { if (runPage > 1) { runPage -= 1; loadRuns(); } });
$("runNextBtn").addEventListener("click", () => { if (runPage * 50 < runTotal) { runPage += 1; loadRuns(); } });
$("runTopPrevBtn").addEventListener("click", () => { if (runPage > 1) { runPage -= 1; loadRuns(); } });
$("runTopNextBtn").addEventListener("click", () => { if (runPage * 50 < runTotal) { runPage += 1; loadRuns(); } });
$("runToggleListBtn").addEventListener("click", () => toggleList("runListBody", "runToggleListBtn"));
$("vcToggleListBtn").addEventListener("click", () => toggleList("vcListBody", "vcToggleListBtn"));
$("detailSearch").addEventListener("input", renderRunDetail);
$("detailSeverity").addEventListener("change", renderRunDetail);
$("selectAllDetailFindings").addEventListener("change", toggleAllDetailFindings);
$("exportPresetBtn").addEventListener("click", exportPresetFindings);
$("exportSelectedFindingsBtn").addEventListener("click", exportSelectedFindings);
$("resetDetailFiltersBtn").addEventListener("click", resetDetailFilters);
$("selectAllRisks").addEventListener("change", toggleAllRisks);
$("bulkApplyBtn").addEventListener("click", applyBulkRisks);
$("bulkClearOwnerBtn").addEventListener("click", clearBulkOwner);
$("bulkClearNoteBtn").addEventListener("click", clearBulkNote);
$("exportSelectedRisksBtn").addEventListener("click", exportSelectedRisks);
$("exportAllRisksBtn").addEventListener("click", exportAllRisks);
$("selectAllRunsBtn").addEventListener("click", () => toggleChecks(".run-check"));
$("deleteSelectedRunsBtn").addEventListener("click", deleteSelectedRuns);
$("selectAllVCenters").addEventListener("change", toggleAllVCenters);
$("runSelectedVCentersBtn").addEventListener("click", runSelectedVCenters);
$("runAllVCentersBtn").addEventListener("click", runAllVCenters);
document.addEventListener("click", handleRangeCheckClick);
document.addEventListener("change", handleSelectionChange);
$("vcForm").querySelectorAll("[name='schedule_type']").forEach((item) => item.addEventListener("change", () => updateScheduleControls($("vcForm"))));
$("vcEditForm").querySelectorAll("[name='schedule_type']").forEach((item) => item.addEventListener("change", () => updateScheduleControls($("vcEditForm"))));
$("vcEditClose").addEventListener("click", () => $("vcEditModal").classList.add("hidden"));
$("vcEditModal").addEventListener("click", (event) => {
  if (event.target.id === "vcEditModal") $("vcEditModal").classList.add("hidden");
});

document.querySelectorAll("[data-risk-jump]").forEach((button) => {
  button.addEventListener("click", async () => {
    setView("risks");
    $("riskFilter").value = "active";
    $("riskSeverity").value = button.dataset.riskJump;
    await loadRisks();
  });
});

document.querySelectorAll("[data-risk-category]").forEach((button) => {
  button.addEventListener("click", () => {
    riskCategory = button.dataset.riskCategory || "";
    document.querySelectorAll("[data-risk-category]").forEach((item) => item.classList.toggle("active", item === button));
    riskPage = 1;
    loadRisks(false);
  });
});

document.querySelectorAll("[data-module-nav][data-view]").forEach((link) => {
  link.addEventListener("click", async () => {
    setView(link.dataset.view);
    await refresh();
  });
});

document.querySelectorAll("[data-theme-choice]").forEach((button) => {
  button.addEventListener("click", () => setTheme(button.dataset.themeChoice));
});

document.querySelectorAll("[data-detail-tab]").forEach((button) => {
  button.addEventListener("click", () => {
    detailTab = button.dataset.detailTab;
    document.querySelectorAll("[data-detail-tab]").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    renderRunDetail();
  });
});

document.querySelectorAll(".sortable-table th[data-sort]").forEach((th) => {
  th.addEventListener("click", () => {
    const key = th.dataset.sort;
    detailSort = { key, dir: detailSort.key === key && detailSort.dir === "asc" ? "desc" : "asc" };
    renderRunDetail();
  });
});

function setView(view) {
  currentView = view;
  document.querySelectorAll("[data-module-nav][data-view]").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  document.querySelectorAll(".view").forEach((item) => item.classList.add("hidden"));
  $(`${view}View`).classList.remove("hidden");
  $("pageTitle").textContent = titles[view];
  document.title = `Lippi Ops - ${titles[view]}`;
}

function toggleList(bodyId, buttonId) {
  const body = $(bodyId);
  const button = $(buttonId);
  if (!body || !button) return;
  const collapsed = body.classList.toggle("collapsed-list");
  button.textContent = collapsed ? "展开清单" : "折叠清单";
}

function logout() {
  currentUser = { username: "", role: "", display_role: "" };
  if (USING_OPS_SESSION) {
    fetch("/api/core/logout", { method: "POST", credentials: "same-origin" })
      .then(() => { window.location.href = "/login"; })
      .catch(() => { window.location.href = "/login"; });
    return;
  }
  showApp(false);
}

async function refresh() {
  await loadDashboard();
  if (currentView === "risks") await loadRisks();
  if (currentView === "vcenters") await loadVCenters();
  if (currentView === "runs") await loadRuns();
  if (currentView === "runDetail" && runDetail) renderRunDetail();
  if (currentView === "rules") await loadRules();
  if (currentView === "settings") {
    renderThemeCards();
    if (canOperate()) await loadNotification();
  }
}

function renderCurrentUser() {
  $("footerUser").textContent = currentUser.username || "--";
  $("footerRole").textContent = currentUser.display_role || "--";
}

function renderThemeCards() {
  setTheme(preferredTheme());
}

function updateClock() {
  const now = new Date();
  $("systemTime").textContent = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(now).replaceAll("/", "-");
}

async function loadDashboard() {
  const data = await api("/api/dashboard");
  $("healthScore").textContent = data.health_score;
  $("scoreRing").style.strokeDashoffset = String(301 - 301 * data.health_score / 100);
  $("healthTitle").textContent = data.severity.critical > 0 ? `当前存在 ${data.severity.critical} 个严重风险` : "当前没有严重风险";
  $("mVcenters").textContent = data.vcenters;
  $("mEnabled").textContent = `${data.enabled_vcenters} 个启用`;
  $("mRuns").textContent = data.runs;
  $("mRisks").textContent = data.active_risks;
  $("mCritical").textContent = data.severity.critical || 0;
  $("pCritical").textContent = data.severity.critical || 0;
  $("pHigh").textContent = data.severity.high || 0;
  $("pMedium").textContent = data.severity.medium || 0;
  $("pLow").textContent = data.severity.low || 0;
  $("insightCapacity").textContent = `${data.key_categories?.capacity || 0} 项`;
  $("insightSnapshot").textContent = `${data.key_categories?.snapshot || 0} 项`;
  $("insightVmtools").textContent = `${data.key_categories?.vmtools || 0} 项`;
  $("topRisks").innerHTML = data.top_risks.length ? data.top_risks.map(riskCard).join("") : empty("暂无活跃风险");
  $("latestRuns").innerHTML = data.latest_runs.map((run) => `
    <tr><td>${run.id}</td><td>${esc(run.vcenter_name)}</td><td>${badge(run.status)}</td><td>${runRiskSummary(run)}</td><td>${fmt(run.started_at)}</td><td><button class="ghost compact-btn" onclick="openRunDetail(${run.id})">详情</button></td></tr>
  `).join("");
}

function resetRiskFilters() {
  $("riskSearch").value = "";
  $("riskSeverity").value = "all";
  $("riskFilter").value = "active";
  $("riskSort").value = "severity";
  loadRisks();
}

async function loadRisks(resetPage = true) {
  if (resetPage) riskPage = 1;
  const params = new URLSearchParams({
    status: $("riskFilter").value,
    severity: $("riskSeverity").value,
    q: $("riskSearch").value.trim(),
    sort: $("riskSort").value,
    category: riskCategory,
    page: riskPage,
    page_size: 50,
  });
  const data = await api(`/api/risks?${params.toString()}`);
  let rows = data.items || data;
  riskTotal = Number(data.total || rows.length);
  $("selectAllRisks").checked = false;
  $("riskResultMeta").textContent = `当前显示 ${rows.length} 条风险 / 共 ${riskTotal} 条`;
  const pageText = `第 ${riskPage} 页 / 共 ${Math.max(1, Math.ceil(riskTotal / 50))} 页`;
  const prevDisabled = riskPage <= 1;
  const nextDisabled = riskPage * 50 >= riskTotal;
  $("riskPageMeta").textContent = pageText;
  $("riskTopPageMeta").textContent = pageText;
  $("riskPrevBtn").disabled = prevDisabled;
  $("riskTopPrevBtn").disabled = prevDisabled;
  $("riskNextBtn").disabled = nextDisabled;
  $("riskTopNextBtn").disabled = nextDisabled;
  $("riskRows").innerHTML = rows.length ? rows.map(riskCard).join("") : empty("没有符合条件的风险");
  applyAccess();
}

function riskCard(item) {
  return `
    <article class="risk-row ${item.severity}">
      <label class="risk-select" data-write-only="true"><input class="risk-check" type="checkbox" value="${item.id}"></label>
      <div class="severity">${severityText(item.severity)}</div>
      <div class="risk-main">
        <div class="risk-title"><strong>${objectTypeText(item.object_type)} / ${esc(item.object_name)}</strong><span>${categoryText(item.category)}</span>${item.object_ip ? `<span class="ip-pill">${esc(item.object_ip)}</span>` : ""}</div>
        <p>${esc(toChineseIssue(item.message))}</p>
        <small>${esc(toChineseRecommendation(item.recommendation))}</small>
      </div>
      <div class="risk-meta">
        ${statusBadge(item.status)}
        <span>最近：${fmt(item.last_seen_at)}</span>
        <span>首次：${fmt(item.first_seen_at)}</span>
        <span>持续：${item.age_days || 0} 天</span>
        <span>次数：${item.occurrences || 1}</span>
      </div>
      <div class="risk-actions" data-write-only="true">
        <input id="owner-${item.id}" value="${esc(item.owner || "")}" placeholder="责任人">
        <input id="note-${item.id}" value="${esc(item.note || "")}" placeholder="备注">
        <div>
          <button onclick="updateRisk(${item.id}, 'acknowledged')">确认</button>
          <button class="secondary" onclick="updateRisk(${item.id}, 'ignored')">忽略</button>
          <button class="ghost" onclick="updateRisk(${item.id}, 'recovered')">恢复</button>
          <button class="ghost" onclick="showRiskEvents(${item.id})">记录</button>
        </div>
      </div>
    </article>
  `;
}

async function updateRisk(id, status) {
  await api(`/api/risks/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ status, owner: $(`owner-${id}`).value, note: $(`note-${id}`).value }),
  });
  await loadRisks();
  await loadDashboard();
  applyAccess();
}

async function showRiskEvents(id) {
  try {
    const rows = await api(`/api/risks/${id}/events`);
    if (!rows.length) return toast("暂无闭环记录", "warn");
    alert(rows.map((row) => `${row.created_at} ${row.username} ${actionText(row.action)} ${row.detail || ""}`).join("\n"));
  } catch (err) {
    toast(`读取记录失败：${err.message}`, "danger");
  }
}

function selectedRiskIds() {
  return toArray(document.querySelectorAll(".risk-check:checked")).map((item) => Number(item.value));
}

function toggleAllRisks(event) {
  document.querySelectorAll(".risk-check").forEach((item) => { item.checked = event.target.checked; });
}

async function exportSelectedRisks() {
  const ids = selectedRiskIds();
  if (!ids.length) return toast("请先选择要导出的风险", "warn");
  await exportRisks({ ids });
}

async function exportAllRisks() {
  await exportRisks({});
}

async function exportRisks({ ids = [] }) {
  try {
    const params = new URLSearchParams();
    if (ids.length) {
      params.set("ids", ids.join(","));
    } else {
      params.set("status", $("riskFilter").value);
      params.set("severity", $("riskSeverity").value);
      params.set("q", $("riskSearch").value.trim());
      params.set("sort", $("riskSort").value);
      params.set("category", riskCategory);
    }
    const res = await fetch(apiUrl(`/risks/export?${params.toString()}`), {
      headers: authHeaders(),
      credentials: "same-origin",
    });
    if (!res.ok) throw new Error(readableError(await res.text()));
    await downloadBlob(res, "lippi-vcheck-risks.xlsx");
    toast("风险 Excel 已开始下载");
  } catch (err) {
    toast(`导出失败：${err.message}`, "danger");
  }
}

async function applyBulkRisks() {
  const ids = selectedRiskIds();
  if (!ids.length) return toast("请先选择风险项目", "warn");
  const status = $("bulkStatus").value || null;
  if (!status && !$("bulkOwner").value) return toast("请选择要批量修改的状态或责任人", "warn");
  await api("/api/risks-batch", { method: "PATCH", body: JSON.stringify({ ids, status, owner: $("bulkOwner").value }) });
  await loadRisks();
  await loadDashboard();
  toast(`已更新 ${ids.length} 个风险项目`);
}

async function clearBulkOwner() {
  const ids = selectedRiskIds();
  if (!ids.length) return toast("请先选择风险项目", "warn");
  await api("/api/risks-batch", { method: "PATCH", body: JSON.stringify({ ids, clear_owner: true }) });
  await loadRisks(false);
  toast(`已清空 ${ids.length} 个风险项目的责任人`);
}

async function clearBulkNote() {
  const ids = selectedRiskIds();
  if (!ids.length) return toast("请选择风险项目", "warn");
  await api("/api/risks-batch", { method: "PATCH", body: JSON.stringify({ ids, clear_note: true }) });
  await loadRisks(false);
  toast(`已清空 ${ids.length} 个风险项目的备注`);
}

async function loadVCenters() {
  const rows = await api("/api/vcenters/status");
  vcenterCache = rows;
  $("vcRows").innerHTML = rows.map((vc) => `
    <tr><td class="select-cell" data-write-only="true"><input class="vcenter-check" type="checkbox" value="${vc.id}" ${vc.enabled ? "" : "disabled"}></td><td>${vc.id}</td><td>${esc(vc.name)}</td><td>${esc(vc.host)}</td><td>${esc(vc.username)}</td><td><span class="schedule-label">${esc(scheduleText(vc.schedule_cron))}</span></td><td>${scheduleStatusText(vc)}</td><td>${vc.enabled ? "启用" : "停用"}</td>
    <td><button class="ghost" onclick="openVCenterEdit(${vc.id})">编辑</button><button class="secondary" onclick="runCheck(${vc.id}, this)">巡检</button><button class="danger" onclick="deleteVCenter(${vc.id})">删除</button></td></tr>
  `).join("");
  $("selectAllVCenters").checked = false;
}

function selectedVCenterIds() {
  return toArray(document.querySelectorAll(".vcenter-check:checked")).map((item) => Number(item.value));
}

function toggleAllVCenters(event) {
  document.querySelectorAll(".vcenter-check:not(:disabled)").forEach((item) => { item.checked = event.target.checked; });
}

async function runSelectedVCenters() {
  const ids = selectedVCenterIds();
  if (!ids.length) return toast("请先选择要巡检的 vCenter", "warn");
  await runVCenterBatch(ids);
}

async function runAllVCenters() {
  const ids = vcenterCache.filter((item) => item.enabled).map((item) => item.id);
  if (!ids.length) return toast("没有启用的 vCenter", "warn");
  await runVCenterBatch(ids);
}

async function runVCenterBatch(ids) {
  const selectedBtn = $("runSelectedVCentersBtn");
  const allBtn = $("runAllVCentersBtn");
  selectedBtn.disabled = true;
  allBtn.disabled = true;
  try {
    toast(`开始巡检 ${ids.length} 个 vCenter`);
    await api("/api/vcenters/run-batch", { method: "POST", body: JSON.stringify({ ids }) });
    await loadVCenters();
    await loadRuns();
    await loadDashboard();
    toast(`已完成 ${ids.length} 个 vCenter 巡检`);
  } catch (err) {
    toast(`批量巡检失败：${err.message}`, "danger");
  } finally {
    selectedBtn.disabled = false;
    allBtn.disabled = false;
  }
}

function scheduleToCron(form) {
  const type = form.schedule_type.value;
  const [hour, minute] = (form.schedule_time.value || "02:00").split(":").map((item) => Number(item));
  if (type === "weekly") return `${minute} ${hour} * * ${form.schedule_weekday.value}`;
  if (type === "monthly") return `${minute} ${hour} ${form.schedule_monthday.value} * *`;
  return `${minute} ${hour} * * *`;
}

function applyCronToSchedule(form, cron) {
  const parts = String(cron || "0 2 * * *").trim().split(/\s+/);
  const [minute = "0", hour = "2", day = "*", month = "*", weekday = "*"] = parts;
  form.schedule_time.value = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
  if (day !== "*" && month === "*" && weekday === "*") {
    form.schedule_type.value = "monthly";
    form.schedule_monthday.value = String(Math.min(Math.max(Number(day) || 1, 1), 28));
  } else if (day === "*" && month === "*" && weekday !== "*") {
    form.schedule_type.value = "weekly";
    form.schedule_weekday.value = String(weekday);
  } else {
    form.schedule_type.value = "daily";
  }
  updateScheduleControls(form);
}

function updateScheduleControls(form) {
  const type = form.schedule_type.value;
  form.querySelectorAll(".schedule-weekly").forEach((item) => item.classList.toggle("hidden", type !== "weekly"));
  form.querySelectorAll(".schedule-monthly").forEach((item) => item.classList.toggle("hidden", type !== "monthly"));
}

function scheduleText(cron) {
  const parts = String(cron || "").trim().split(/\s+/);
  if (parts.length !== 5) return cron || "";
  const [minute, hour, day, month, weekday] = parts;
  const time = `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
  const weeks = { 0: "周日", 1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", SUN: "周日", MON: "周一", TUE: "周二", WED: "周三", THU: "周四", FRI: "周五", SAT: "周六" };
  if (day !== "*" && month === "*" && weekday === "*") return `每月 ${day} 日 ${time}`;
  if (day === "*" && month === "*" && weekday !== "*") return `每周 ${weeks[weekday] || weekday} ${time}`;
  if (day === "*" && month === "*" && weekday === "*") return `每天 ${time}`;
  return cron;
}

function scheduleStatusText(vc) {
  if (!vc.enabled) return `<span class="status ignored">未启用</span>`;
  const state = vc.schedule_status || {};
  if (state.error) return `<span class="status new" title="${esc(state.error)}">计划异常</span>`;
  if (!state.scheduled) return `<span class="status ongoing">未调度</span>`;
  return `<span class="status acknowledged">${fmtIso(state.next_run_at)}</span>`;
}

$("vcForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target).entries());
  data.schedule_cron = scheduleToCron(event.target);
  data.verify_ssl = Boolean(data.verify_ssl);
  data.enabled = true;
  await api("/api/vcenters", { method: "POST", body: JSON.stringify(data) });
  event.target.reset();
  applyCronToSchedule(event.target, "0 2 * * *");
  await loadVCenters();
  await loadDashboard();
});

function openVCenterEdit(id) {
  const vc = vcenterCache.find((item) => item.id === id);
  if (!vc) return;
  const form = $("vcEditForm");
  form.id.value = vc.id;
  form.name.value = vc.name;
  form.host.value = vc.host;
  form.username.value = vc.username;
  form.password.value = "";
  applyCronToSchedule(form, vc.schedule_cron);
  form.enabled.checked = Boolean(vc.enabled);
  form.verify_ssl.checked = Boolean(vc.verify_ssl);
  $("vcEditModal").classList.remove("hidden");
}

$("vcEditForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const id = form.id.value;
  const data = Object.fromEntries(new FormData(form).entries());
  data.schedule_cron = scheduleToCron(form);
  data.enabled = form.enabled.checked;
  data.verify_ssl = form.verify_ssl.checked;
  delete data.id;
  await api(`/api/vcenters/${id}`, { method: "PATCH", body: JSON.stringify(data) });
  $("vcEditModal").classList.add("hidden");
  await loadVCenters();
  await loadDashboard();
});

async function testVCenterForm(form, button, hint) {
  const originalText = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.textContent = "测试中...";
  }
  if (hint) {
    hint.textContent = "正在测试 vCenter 连接...";
    hint.className = "hint";
  }
  try {
    const id = form.id?.value;
    if (id && !form.password.value) {
      const result = await api(`/api/vcenters/${id}/test`, { method: "POST" });
      const message = `连接成功：${result.name || "vCenter"} ${result.version || ""}，耗时 ${result.elapsed_ms}ms`;
      if (hint) hint.textContent = message;
      return toast(message);
    }
    const data = Object.fromEntries(new FormData(form).entries());
    data.schedule_cron = scheduleToCron(form);
    data.verify_ssl = Boolean(data.verify_ssl);
    data.enabled = true;
    if (!data.host || !data.username || !data.password) {
      if (hint) hint.textContent = "请先填写 vCenter 地址、账号和密码";
      return toast("请先填写 vCenter 地址、账号和密码", "warn");
    }
    const result = await api("/api/vcenters/test", { method: "POST", body: JSON.stringify(data) });
    const message = `连接成功：${result.name || "vCenter"} ${result.version || ""}，耗时 ${result.elapsed_ms}ms`;
    if (hint) hint.textContent = message;
    toast(message);
  } catch (err) {
    if (hint) hint.textContent = `连接测试失败：${err.message}`;
    toast(`连接测试失败：${err.message}`, "danger");
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = originalText;
    }
  }
}

async function runCheck(id, btn) {
  btn.disabled = true;
  try {
    await api(`/api/vcenters/${id}/run`, { method: "POST" });
    await loadRuns();
    await loadDashboard();
  } finally {
    btn.disabled = false;
  }
}

async function deleteVCenter(id) {
  if (!confirm("确认删除这个 vCenter 配置？关联巡检历史和风险记录也会一起清理。")) return;
  try {
    await api(`/api/vcenters/${id}`, { method: "DELETE" });
    await loadVCenters();
    await loadRuns();
    await loadDashboard();
  } catch (err) {
    toast(`删除失败：${err.message}`, "danger");
  }
}

async function loadRuns() {
  const data = await api(`/api/runs?page=${runPage}&page_size=50`);
  runsCache = data.items || data;
  runTotal = Number(data.total || runsCache.length);
  renderRuns();
}

function renderRuns() {
  const keyword = $("runSearch").value.trim().toLowerCase();
  const status = $("runStatusFilter").value;
  const riskMode = $("runRiskFilter").value;
  const rows = runsCache.filter((run) => {
    const findings = Number(run.summary.findings || 0);
    const haystack = `${run.id} ${run.vcenter_name || ""} ${run.status || ""} ${run.error || ""}`.toLowerCase();
    if (keyword && !haystack.includes(keyword)) return false;
    if (status !== "all" && run.status !== status) return false;
    if (riskMode === "has" && findings <= 0) return false;
    if (riskMode === "none" && findings > 0) return false;
    return true;
  });
  $("runRows").innerHTML = rows.length ? rows.map((run) => `
    <tr class="${run.status === "failed" ? "failed-row" : ""}"><td class="select-cell" data-write-only="true"><input class="run-check" type="checkbox" value="${run.id}"></td><td>${run.id}</td><td>${esc(run.vcenter_name)}</td><td>${badge(run.status)}</td><td>${fmt(run.started_at)}</td><td>${runRiskSummary(run)}</td><td class="error-text">${errorDiagnosis(run.error)}</td><td><div class="action-group"><button class="secondary" onclick="openRunDetail(${run.id})">详情</button>${run.has_report ? ` <button class="ghost" onclick="downloadReport(${run.id})">下载</button>` : ""}<button class="danger" onclick="deleteRun(${run.id})">删除</button></div></td></tr>
  `).join("") : `<tr><td colspan="8">没有符合条件的巡检记录</td></tr>`;
  const pageText = `第 ${runPage} 页 / 共 ${Math.max(1, Math.ceil(runTotal / 50))} 页`;
  const prevDisabled = runPage <= 1;
  const nextDisabled = runPage * 50 >= runTotal;
  $("runPageMeta").textContent = pageText;
  $("runTopPageMeta").textContent = pageText;
  $("runPrevBtn").disabled = prevDisabled;
  $("runTopPrevBtn").disabled = prevDisabled;
  $("runNextBtn").disabled = nextDisabled;
  $("runTopNextBtn").disabled = nextDisabled;
  updateRunSelectionMeta();
  applyAccess();
}

function resetRunFilters() {
  $("runSearch").value = "";
  $("runStatusFilter").value = "all";
  $("runRiskFilter").value = "all";
  runPage = 1;
  renderRuns();
}

async function deleteRun(id) {
  if (!confirm("确认删除这条巡检记录？对应报告文件也会一起删除。")) return;
  await api(`/api/runs/${id}`, { method: "DELETE" });
  await loadRuns();
  await loadDashboard();
}

async function deleteSelectedRuns() {
  const ids = selectedIds(".run-check");
  if (!ids.length) return toast("请先选择巡检记录", "warn");
  if (!confirm(`确认删除选中的 ${ids.length} 条巡检记录？`)) return;
  await api("/api/runs/delete", { method: "POST", body: JSON.stringify({ ids }) });
  await loadRuns();
  await loadDashboard();
  toast(`已删除 ${ids.length} 条巡检记录`);
}

async function downloadReport(id) {
  try {
    const res = await fetch(apiUrl(`/runs/${id}/report`), { headers: authHeaders(), credentials: "same-origin" });
    if (!res.ok) throw new Error(readableError(await res.text()));
    await downloadBlob(res, `lippi-vcheck-report-${id}.xlsx`);
  } catch (err) {
    toast(`下载失败：${err.message}`, "danger");
  }
}

async function openRunDetail(runId) {
  runDetail = await api(`/api/runs/${runId}/detail`);
  setView("runDetail");
  detailTab = "findings";
  detailSort = { key: "severity", dir: "desc" };
  $("detailSearch").value = "";
  $("detailSeverity").value = "critical_high";
  document.querySelectorAll("[data-detail-tab]").forEach((item) => item.classList.toggle("active", item.dataset.detailTab === "findings"));
  renderRunDetail();
}

function renderRunDetail() {
  if (!runDetail) {
    $("runDetailRows").innerHTML = `<tr><td colspan="9">请先从巡检中心打开详情</td></tr>`;
    return;
  }
  const run = runDetail.run;
  $("runDetailTitle").textContent = `巡检详情 #${run.id} / ${run.vcenter_name}`;
  $("runDetailSub").textContent = `${fmt(run.started_at)}，北京时间 24 小时制，点击表头可排序`;
  const allSummary = summarizeFindings(runDetail.findings);
  $("runDetailMetrics").innerHTML = [
    ["all", "全部问题", runDetail.summary.total],
    ["critical", "严重", allSummary.critical || 0],
    ["high", "高", allSummary.high || 0],
    ["medium", "中", allSummary.medium || 0],
    ["low", "低", allSummary.low || 0],
    ["templates", "模板", runDetail.summary.templates || 0],
  ].map(([key, label, value]) => `<button class="detail-metric ${$("detailSeverity").value === key ? "active" : ""}" type="button" data-detail-severity="${key}"><span>${label}</span><strong>${value}</strong></button>`).join("");

  const keyword = $("detailSearch").value.trim().toLowerCase();
  const severity = $("detailSeverity").value;
  if (detailTab === "templates") {
    const rows = [...(runDetail.templates || [])]
      .filter((item) => !keyword || JSON.stringify(item).toLowerCase().includes(keyword));
    $("runDetailRows").innerHTML = rows.length ? rows.map((item) => `
      <tr><td></td><td><span class="badge">模板</span></td><td>单独记录</td><td>虚拟机模板</td><td>${esc(item.name || "")}</td><td>模板</td><td>${esc(item.guest_full_name || item.guest_id || "")}${item.ip_address ? ` / IP: ${esc(item.ip_address)}` : ""}</td><td>模板虚拟机不纳入风险状态总表</td><td></td></tr>
    `).join("") : `<tr><td colspan="9">没有虚拟机模板</td></tr>`;
    $("selectAllDetailFindings").checked = false;
    updateDetailSelectionMeta();
    return;
  }
  const rows = [...(runDetail[detailTab] || [])]
    .filter((item) => severity === "all" || (severity === "critical_high" ? ["critical", "high"].includes(item.severity) : item.severity === severity))
    .filter((item) => !keyword || JSON.stringify(item).toLowerCase().includes(keyword))
    .sort(compareDetailRows);

  $("runDetailRows").innerHTML = rows.length ? rows.map((item) => `
    <tr>
      <td class="select-cell"><input class="detail-check" type="checkbox" value="${item.id}"></td>
      <td>${severityPill(item.severity)}</td>
      <td>${statusBadge(item.risk_status || "new")}</td>
      <td>${objectTypeText(item.object_type)}</td>
      <td><strong>${esc(item.object_name)}</strong></td>
      <td>${categoryText(item.category)}</td>
      <td>${esc(toChineseIssue(item.message))}</td>
      <td>${esc(toChineseRecommendation(item.recommendation))}</td>
      <td>${esc(item.owner || "")}</td>
    </tr>
  `).join("") : `<tr><td colspan="9">没有符合条件的问题</td></tr>`;
  $("selectAllDetailFindings").checked = false;
  updateDetailSelectionMeta();
  document.querySelectorAll("[data-detail-severity]").forEach((button) => {
    button.addEventListener("click", () => {
      if (button.dataset.detailSeverity === "templates") {
        detailTab = "templates";
        document.querySelectorAll("[data-detail-tab]").forEach((item) => item.classList.toggle("active", item.dataset.detailTab === "templates"));
        $("detailSeverity").value = "all";
        return renderRunDetail();
      }
      $("detailSeverity").value = button.dataset.detailSeverity;
      renderRunDetail();
    });
  });

  document.querySelectorAll(".sortable-table th[data-sort]").forEach((th) => {
    const base = th.dataset.label || th.textContent.replace(/[ ↑↓]+$/g, "");
    th.dataset.label = base;
    const mark = detailSort.key === th.dataset.sort ? (detailSort.dir === "asc" ? " ↑" : " ↓") : "";
    th.textContent = base + mark;
  });
}

function resetDetailFilters() {
  $("detailSearch").value = "";
  $("detailSeverity").value = "critical_high";
  $("detailExportPreset").value = "visible";
  renderRunDetail();
}

function summarizeFindings(rows) {
  const summary = { critical: 0, high: 0, medium: 0, low: 0 };
  (rows || []).forEach((row) => {
    summary[row.severity] = (summary[row.severity] || 0) + 1;
  });
  return summary;
}

function compareDetailRows(a, b) {
  const key = detailSort.key;
  const av = key === "severity" ? severityOrder[a[key]] || 0 : String(displayValue(a[key], key)).toLowerCase();
  const bv = key === "severity" ? severityOrder[b[key]] || 0 : String(displayValue(b[key], key)).toLowerCase();
  if (av === bv) return 0;
  const result = av > bv ? 1 : -1;
  return detailSort.dir === "asc" ? result : -result;
}

async function loadRules() {
  const rows = (await api("/api/rules")).filter((row) => row.key !== "notify_min_severity");
  const thresholdRules = rows.filter((row) => !isSeverityRule(row.key));
  const severityRules = rows.filter((row) => isSeverityRule(row.key));
  $("rulesForm").innerHTML = `
    <div class="rule-section"><h3>阈值规则</h3></div>
    ${thresholdRules.map(ruleItem).join("")}
    <div class="rule-section"><h3>问题级别策略</h3></div>
    ${severityRules.map(ruleItem).join("")}
  `;
}

function ruleItem(row) {
  return `
    <label class="rule-item ${isSeverityRule(row.key) ? "severity-rule" : ""}">
      <span>${ruleLabel(row.key, row.label)}</span>
      ${ruleInput(row)}
      <label class="switch"><input name="${row.key}__enabled" type="checkbox" ${row.enabled ? "checked" : ""}> 启用</label>
    </label>
  `;
}

$("rulesForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.target);
  const payload = toArray(event.target.querySelectorAll(".rule-item input:not([type=checkbox]), .rule-item select")).map((control) => ({
    key: control.name,
    value: form.get(control.name),
    enabled: form.get(`${control.name}__enabled`) === "on",
  }));
  await api("/api/rules", { method: "PUT", body: JSON.stringify(payload) });
  toast("策略已保存，下一次巡检生效");
});

async function loadNotification() {
  const data = await api("/api/notification");
  const form = $("notifyForm");
  form.enabled.checked = Boolean(data.enabled);
  form.webhook.placeholder = data.webhook_masked || "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...";
  form.min_severity.value = data.min_severity || "critical";
  form.repeat_hours.value = data.repeat_hours || 24;
  form.send_recovery.checked = data.send_recovery !== false;
  form.smtp_enabled.checked = Boolean(data.smtp_enabled);
  form.smtp_host.value = data.smtp_host || "";
  form.smtp_port.value = data.smtp_port || 465;
  form.smtp_username.value = data.smtp_username || "";
  form.smtp_password.placeholder = data.smtp_password_masked || "留空则保留原密码";
  form.smtp_use_tls.checked = data.smtp_use_tls !== false;
  form.smtp_from.value = data.smtp_from || "";
  form.smtp_to.value = data.smtp_to || "";
}

$("notifyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = formPayload(event.target);
  await api("/api/notification", { method: "PUT", body: JSON.stringify(data) });
  $("notifyHint").textContent = "配置已保存";
  toast("通知与系统设置已保存");
});

$("testNotifyBtn").addEventListener("click", async () => {
  const data = formPayload($("notifyForm"));
  await api("/api/notification/test", { method: "POST", body: JSON.stringify(data) });
  $("notifyHint").textContent = "测试消息已发送";
  toast("测试消息已发送");
});
$("previewNotifyBtn").addEventListener("click", previewNotification);
$("testNewVCenterBtn").addEventListener("click", () => testVCenterForm($("vcForm"), $("testNewVCenterBtn"), $("vcTestHint")));
$("testEditVCenterBtn").addEventListener("click", () => testVCenterForm($("vcEditForm"), $("testEditVCenterBtn"), $("vcEditTestHint")));
async function previewNotification() {
  try {
    const data = formPayload($("notifyForm"));
    const preview = await api("/api/notification/preview", { method: "POST", body: JSON.stringify(data) });
    alert(`${preview.subject}\n\n${preview.wechat}\n\nSMTP：${preview.smtp}`);
  } catch (err) {
    toast(`预览失败：${err.message}`, "danger");
  }
}

function selectedIds(selector) {
  return toArray(document.querySelectorAll(`${selector}:checked`)).map((item) => Number(item.value));
}

function toggleChecks(selector) {
  const items = toArray(document.querySelectorAll(selector));
  const checked = items.some((item) => !item.checked);
  items.forEach((item) => { item.checked = checked; });
  if (items.length) rangeAnchors[selector] = items[0];
  updateSelectionMeta(selector);
}

function handleRangeCheckClick(event) {
  const checkbox = closest(event.target, "input.run-check, input.detail-check");
  if (!checkbox) return;
  const selector = checkbox.classList.contains("run-check") ? ".run-check" : ".detail-check";
  const items = toArray(document.querySelectorAll(selector));
  const currentIndex = items.indexOf(checkbox);
  const anchor = rangeAnchors[selector];

  if (event.shiftKey && anchor && items.includes(anchor) && currentIndex >= 0) {
    const anchorIndex = items.indexOf(anchor);
    const [start, end] = [anchorIndex, currentIndex].sort((a, b) => a - b);
    const checked = checkbox.checked;
    items.slice(start, end + 1).forEach((item) => {
      item.checked = checked;
    });
  }

  rangeAnchors[selector] = checkbox;
  updateSelectionMeta(selector);
}

function toggleAllDetailFindings(event) {
  document.querySelectorAll(".detail-check").forEach((item) => {
    item.checked = event.target.checked;
  });
  updateDetailSelectionMeta();
}

function handleSelectionChange(event) {
  if (matches(event.target, ".run-check")) updateRunSelectionMeta();
  if (matches(event.target, ".detail-check")) updateDetailSelectionMeta();
}

function updateSelectionMeta(selector) {
  if (selector === ".run-check") updateRunSelectionMeta();
  if (selector === ".detail-check") updateDetailSelectionMeta();
}

function updateRunSelectionMeta() {
  const current = document.querySelectorAll(".run-check").length;
  $("runResultMeta").textContent = `当前 ${current} 条 / 共 ${runTotal} 条，已选 ${selectedIds(".run-check").length} 条`;
}

function updateDetailSelectionMeta() {
  const current = document.querySelectorAll(".detail-check").length;
  $("detailSelectionMeta").textContent = `当前 ${current} 项，已选 ${selectedIds(".detail-check").length} 项`;
}

async function exportPresetFindings() {
  try {
    if (!runDetail) return toast("请先打开一条巡检详情", "warn");
    const preset = $("detailExportPreset").value;
    if (preset === "visible") {
      const ids = selectedIdsFromAll(".detail-check");
      if (!ids.length) return toast("当前筛选结果为空，无法导出", "warn");
      return exportFindings({ ids });
    }
    if (preset === "all") return exportFindings({});
    return exportFindings({ severity: preset });
  } catch (err) {
    toast(`导出失败：${err.message}`, "danger");
  }
}

async function exportSelectedFindings() {
  try {
    if (!runDetail) return toast("请先打开一条巡检详情", "warn");
    const ids = selectedIds(".detail-check");
    if (!ids.length) return toast("请先勾选要导出的问题", "warn");
    await exportFindings({ ids });
  } catch (err) {
    toast(`导出失败：${err.message}`, "danger");
  }
}

function selectedIdsFromAll(selector) {
  return toArray(document.querySelectorAll(selector)).map((item) => Number(item.value));
}

async function exportFindings({ ids = [], severity = "" }) {
  const params = new URLSearchParams();
  if (ids.length) params.set("ids", ids.join(","));
  if (severity) params.set("severity", severity);
  const query = params.toString() ? `?${params}` : "";
  const res = await fetch(apiUrl(`/runs/${runDetail.run.id}/findings/export${query}`), {
    headers: authHeaders(),
    credentials: "same-origin",
  });
  if (!res.ok) throw new Error(readableError(await res.text()));
  await downloadBlob(res, `lippi-vcheck-findings-${runDetail.run.id}.xlsx`);
  toast("Excel 已开始下载");
}

async function downloadBlob(res, fallbackName) {
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/i);
  const filename = match ? match[1] : fallbackName;
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  removeNode(link);
  URL.revokeObjectURL(url);
}

function toast(message, type = "ok") {
  const host = $("toastHost");
  if (!host) return;
  const item = document.createElement("div");
  item.className = `toast ${type}`;
  item.textContent = message;
  host.appendChild(item);
  requestAnimationFrame(() => item.classList.add("show"));
  setTimeout(() => {
    item.classList.remove("show");
    setTimeout(() => removeNode(item), 220);
  }, 2600);
}

function formPayload(form) {
  const data = Object.fromEntries(new FormData(form).entries());
  data.enabled = form.enabled.checked;
  data.send_recovery = form.send_recovery.checked;
  data.smtp_enabled = form.smtp_enabled.checked;
  data.smtp_use_tls = form.smtp_use_tls.checked;
  data.repeat_hours = Number(data.repeat_hours || 24);
  data.smtp_port = Number(data.smtp_port || 465);
  return data;
}

function severityOptions(current) {
  return ["low", "medium", "high", "critical"].map((value) => `<option value="${value}" ${value === current ? "selected" : ""}>${severityText(value)}</option>`).join("");
}

function badge(value) {
  return `<span class="badge ${value}">${statusText(value)}</span>`;
}

function runRiskSummary(run) {
  const severity = run.summary?.severity || {};
  const total = Number(run.summary?.findings || 0);
  const templateCount = Number(run.summary?.templates?.length || run.summary?.templates || 0);
  if (run.status === "failed") return `<span class="muted-text">未生成</span>`;
  if (!total && !templateCount) return `<span class="ok-text">无风险</span>`;
  const items = [
    ["critical", "严", severity.critical || 0],
    ["high", "高", severity.high || 0],
    ["medium", "中", severity.medium || 0],
    ["low", "低", severity.low || 0],
  ].filter(([, , count]) => count > 0);
  if (templateCount) items.push(["low", "模板", templateCount]);
  return `<div class="risk-chips">${items.map(([key, label, count]) => `<span class="risk-chip ${key}">${label} ${count}</span>`).join("")}</div>`;
}

function errorDiagnosis(error) {
  if (!error) return `<span class="muted-text">-</span>`;
  const text = String(error);
  const lower = text.toLowerCase();
  let title = "巡检失败";
  let hint = "请查看完整错误并结合 vCenter 任务或日志确认。";
  if (lower.includes("invalidlogin") || lower.includes("incorrect user name or password")) {
    title = "账号或密码错误";
    hint = "请检查 vCenter 用户名、密码、账号锁定状态和登录域。";
  } else if (lower.includes("connection reset by peer") || lower.includes("errno 104")) {
    title = "TLS 连接被对端重置";
    hint = "443 端口可达但 HTTPS 握手被 vCenter、反向代理或防火墙中断。";
  } else if (lower.includes("timed out") || lower.includes("timeout")) {
    title = "连接超时";
    hint = "请检查跨网段防火墙、路由、vCenter 443 可达性和访问策略。";
  } else if (lower.includes("certificate") || lower.includes("ssl")) {
    title = "证书校验失败";
    hint = "可导入可信证书，或在 vCenter 配置中关闭证书校验。";
  } else if (lower.includes("name or service not known") || lower.includes("nodename")) {
    title = "地址解析失败";
    hint = "请检查 vCenter 地址、DNS 或 hosts 配置。";
  }
  return `<div class="error-diagnosis"><strong>${esc(title)}</strong><span>${esc(hint)}</span><small title="${esc(text)}">${esc(text)}</small></div>`;
}

function statusBadge(value) {
  return `<span class="status ${value}">${statusText(value)}</span>`;
}

function severityPill(value) {
  return `<span class="severity-pill ${value}">${severityText(value)}</span>`;
}

function severityText(value) {
  return labels.severity[value] || value || "";
}

function statusText(value) {
  return labels.status[value] || { success: "成功", failed: "失败", running: "运行中" }[value] || value || "";
}

function objectTypeText(value) {
  return labels.objectType[value] || value || "";
}

function categoryText(value) {
  return labels.category[value] || value || "";
}

function actionText(value) {
  const extended = {
    test_vcenter: "测试 vCenter",
    batch_update_risk: "批量更新风险",
    new_risk: "新发现风险",
    risk_reopen: "风险重新出现",
    risk_recovered: "风险恢复",
  };
  if (extended[value]) return extended[value];
  return {
    login: "登录",
    add_vcenter: "添加 vCenter",
    update_vcenter: "编辑 vCenter",
    delete_vcenter: "删除 vCenter",
    run_check: "手动巡检",
    run_check_batch: "批量巡检",
    export_risks: "导出风险",
    export_findings: "导出问题",
    update_risk: "更新风险",
    batch_update_risks: "批量更新风险",
    update_finding_severity: "调整问题级别",
    update_rules: "更新规则",
    update_notification: "更新通知",
    test_notification: "测试通知",
  }[value] || value;
}

function ruleLabel(key, fallback) {
  return {
    datastore_critical_free_pct: "Datastore 严重阈值，小于 N%",
    datastore_high_free_pct: "Datastore 高风险阈值，小于 N%",
    snapshot_max_days: "快照超期天数",
    powered_off_days: "长期关机提醒天数",
    severity_datastore_critical_capacity: "Datastore 剩余空间低于严重阈值时的风险级别",
    severity_datastore_high_capacity: "Datastore 剩余空间低于高风险阈值时的风险级别",
    severity_snapshot_age: "快照长时间存在的风险级别",
    severity_vmtools: "VMware Tools 异常的风险级别",
    severity_powered_off: "虚拟机长期关机的风险级别",
    severity_host_connection: "ESXi 主机连接异常的风险级别",
    severity_host_maintenance: "ESXi 主机维护模式的风险级别",
    severity_host_ntp: "ESXi 主机未配置 NTP 的风险级别",
    severity_cluster_ha: "集群 HA 未启用的风险级别",
    severity_cluster_drs: "集群 DRS 未启用的风险级别",
  }[key] || fallback;
}

function isSeverityRule(key) {
  return hasPrefix(key, "severity_");
}

function ruleInput(row) {
  if (isSeverityRule(row.key)) return `<select name="${row.key}">${severityOptions(row.value)}</select>`;
  return `<input name="${row.key}" value="${esc(row.value)}">`;
}

function displayValue(value, key) {
  if (key === "object_type") return objectTypeText(value);
  if (key === "category") return categoryText(value);
  if (key === "risk_status") return statusText(value);
  return value || "";
}

function toChineseIssue(message) {
  return String(message || "")
    .replace("Datastore free space is", "Datastore 剩余空间为")
    .replace("Host connection state is", "主机连接状态为")
    .replace("Host is in maintenance mode.", "主机处于维护模式。")
    .replace("Host has no NTP server configured.", "主机未配置 NTP 服务器。")
    .replace("Cluster HA is disabled.", "集群 HA 未启用。")
    .replace("Cluster DRS is disabled.", "集群 DRS 未启用。")
    .replace("VMware Tools status is", "VMware Tools 状态为")
    .replace("VM is powered off.", "虚拟机处于关机状态。")
    .replace("Snapshot", "快照")
    .replace("has existed for", "已存在")
    .replace("days.", "天。")
    .replace("(used", "（已使用")
    .replace(").", "）。");
}

function toChineseRecommendation(text) {
  return String(text || "")
    .replace("Expand capacity, migrate VMs, or clean invalid files immediately.", "请尽快扩容、迁移虚拟机或清理无效文件。")
    .replace("Plan capacity expansion or migration before it becomes critical.", "请提前规划扩容或迁移，避免发展为严重容量风险。")
    .replace("Check host management network, hostd/vpxa agents, and vCenter connectivity.", "请检查主机管理网络、hostd/vpxa 代理和 vCenter 连接。")
    .replace("Confirm this is planned maintenance and resources are sufficient.", "请确认是否为计划内维护，并检查集群资源是否充足。")
    .replace("Configure unified NTP to avoid log, certificate, and event timing issues.", "请配置统一 NTP，避免日志、证书和事件时间异常。")
    .replace("Confirm business continuity requirements and enable HA when needed.", "请根据业务连续性要求确认是否需要启用 HA。")
    .replace("Confirm resource balancing policy for this cluster.", "请确认该集群的资源自动均衡策略。")
    .replace("Install or upgrade VMware Tools and verify the service is running.", "请安装或升级 VMware Tools，并确认服务正常运行。")
    .replace("Confirm whether this VM is long-term idle and can be reclaimed.", "请确认该虚拟机是否长期闲置，是否可纳入资源回收。")
    .replace("Confirm backup/change status and consolidate snapshots as soon as possible.", "请确认备份或变更状态，并尽快合并快照。");
}

function fmt(value) {
  return value || "";
}

function formatBytes(value) {
  const size = Number(value || 0);
  if (size >= 1024 ** 4) return `${(size / 1024 ** 4).toFixed(1)} TB`;
  if (size >= 1024 ** 3) return `${(size / 1024 ** 3).toFixed(1)} GB`;
  if (size >= 1024 ** 2) return `${(size / 1024 ** 2).toFixed(1)} MB`;
  return `${size} B`;
}

function fmtIso(value) {
  if (!value) return "";
  const date = new Date(value);
  if (isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date).replaceAll("/", "-");
}

function esc(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}

function empty(text) {
  return `<div class="empty">${text}</div>`;
}

function debounce(fn, wait) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

function hasPrefix(value, prefix) {
  return String(value || "").indexOf(prefix) === 0;
}

function matches(element, selector) {
  if (!element) return false;
  const fn = element.matches || element.msMatchesSelector || element.webkitMatchesSelector;
  return fn ? fn.call(element, selector) : false;
}

function closest(element, selector) {
  let node = element;
  while (node && node.nodeType === 1) {
    if (matches(node, selector)) return node;
    node = node.parentElement;
  }
  return null;
}

function removeNode(node) {
  if (!node) return;
  if (node.remove) node.remove();
  else if (node.parentNode) node.parentNode.removeChild(node);
}

function toArray(value) {
  return Array.prototype.slice.call(value || []);
}

bootstrap();
