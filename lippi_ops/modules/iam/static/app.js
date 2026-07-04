const $ = (id) => document.getElementById(id);
const API_BASE = "/iam/api";

let currentUser = { username: "", role: "", display_role: "" };
let currentView = "overview";
let optionsData = { departments: [], ous: [], groups: [], risk_types: [] };
let thresholds = {
  normal_inactive_days: 90,
  privileged_inactive_days: 30,
  password_expiring_days: 7,
  account_expiring_days: 14,
  stale_password_days: 180,
};

const state = {
  account: { page: 1, pageSize: 100, total: 0 },
  group: { page: 1, pageSize: 100, total: 0 },
  privileged: { page: 1, pageSize: 100, total: 0 },
  risk: { page: 1, pageSize: 100, total: 0 },
};

function apiUrl(path) {
  const value = String(path || "");
  return `${API_BASE}${value.startsWith("/") ? value : `/${value}`}`;
}

async function api(path, options = {}) {
  const headers = options.body instanceof FormData ? {} : { "Content-Type": "application/json" };
  const res = await fetch(apiUrl(path), {
    ...options,
    headers: { ...headers, ...(options.headers || {}) },
    credentials: "same-origin",
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("需要重新登录");
  }
  const contentType = res.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await res.json() : {};
  if (!res.ok) throw new Error(data.error || `请求失败 ${res.status}`);
  return data;
}

function canWrite() {
  return ["superadmin", "admin"].includes(currentUser.role);
}

async function bootstrap() {
  applyTheme();
  updateClock();
  setInterval(updateClock, 1000);
  currentUser = await api("/auth/me");
  $("footerUser").textContent = currentUser.username || "-";
  $("footerRole").textContent = currentUser.display_role || currentUser.role || "-";
  applyAccess();
  bindEvents();
  $("appView").classList.remove("hidden");
  await Promise.all([loadOptions(), loadSummary(), loadConfig()]);
  await loadCurrentView();
}

function bindEvents() {
  document.querySelectorAll("[data-view]").forEach((item) => item.addEventListener("click", () => setView(item.dataset.view)));
  document.querySelectorAll("[data-jump]").forEach((item) => item.addEventListener("click", () => setView(item.dataset.jump)));

  $("logoutBtn").addEventListener("click", async () => {
    await fetch("/api/core/logout", { method: "POST", credentials: "same-origin" });
    window.location.href = "/login";
  });

  bindFilters([
    "accountSearch",
    "accountDepartmentFilter",
    "accountOuFilter",
    "accountGroupFilter",
    "accountStatusFilter",
    "accountPrivilegedFilter",
    "accountRiskFilter",
    "accountLockedFilter",
    "accountPasswordFilter",
    "accountLoginFilter",
    "accountExpiryFilter",
  ], "account", loadAccounts);
  bindFilters(["groupSearch", "groupOuFilter", "groupPrivilegedFilter", "groupScopeFilter", "groupMemberFilter"], "group", loadGroups);
  bindFilters(["privilegedSearch", "privilegedLockedFilter", "privilegedPasswordFilter", "privilegedLoginFilter"], "privileged", loadPrivileged);
  bindFilters(["riskSearch", "riskSeverityFilter", "riskTypeFilter", "riskPrivilegedFilter", "riskEnabledFilter", "riskDueFilter"], "risk", loadRisks);

  bindPager("account", "account", loadAccounts);
  bindPager("group", "group", loadGroups);
  bindPager("privileged", "privileged", loadPrivileged);
  bindPager("risk", "risk", loadRisks);

  bindClick("clearAccountFiltersBtn", () => clearFilters([
    "accountSearch",
    "accountDepartmentFilter",
    "accountOuFilter",
    "accountGroupFilter",
    "accountStatusFilter",
    "accountPrivilegedFilter",
    "accountRiskFilter",
    "accountLockedFilter",
    "accountPasswordFilter",
    "accountLoginFilter",
    "accountExpiryFilter",
  ], "account", loadAccounts));
  bindClick("clearGroupFiltersBtn", () => clearFilters(["groupSearch", "groupOuFilter", "groupPrivilegedFilter", "groupScopeFilter", "groupMemberFilter"], "group", loadGroups));
  bindClick("clearPrivilegedFiltersBtn", () => clearFilters(["privilegedSearch", "privilegedLockedFilter", "privilegedPasswordFilter", "privilegedLoginFilter"], "privileged", loadPrivileged));
  bindClick("clearRiskFiltersBtn", () => clearFilters(["riskSearch", "riskSeverityFilter", "riskTypeFilter", "riskPrivilegedFilter", "riskEnabledFilter", "riskDueFilter"], "risk", loadRisks));
  bindChange("logStatusFilter", loadLogs);
  bindClick("refreshLogsBtn", loadLogs);
  bindClick("overviewSyncBtn", manualSync);
  bindClick("manualSyncBtn", manualSync);
  bindSubmit("configForm", saveConfig);
  bindClick("testConfigBtn", testConfig);
  bindSubmit("thresholdForm", saveThresholds);
}

function bindClick(id, handler) {
  if ($(id)) $(id).addEventListener("click", handler);
}

function bindChange(id, handler) {
  if ($(id)) $(id).addEventListener("change", handler);
}

function bindSubmit(id, handler) {
  if ($(id)) $(id).addEventListener("submit", handler);
}

function bindFilters(ids, key, loader) {
  ids.forEach((id) => {
    const el = $(id);
    if (!el) return;
    const eventName = id.endsWith("Search") ? "input" : "change";
    const handler = () => {
      state[key].page = 1;
      loader();
    };
    el.addEventListener(eventName, eventName === "input" ? debounce(handler, 260) : handler);
  });
}

function bindPager(prefix, key, loader) {
  bindChange(`${prefix}PageSize`, () => {
    state[key].pageSize = Number($(`${prefix}PageSize`).value || 100);
    state[key].page = 1;
    loader();
  });
  bindClick(`${prefix}PrevBtn`, () => {
    if (state[key].page > 1) {
      state[key].page -= 1;
      loader();
    }
  });
  bindClick(`${prefix}NextBtn`, () => {
    const maxPage = Math.max(1, Math.ceil(state[key].total / state[key].pageSize));
    if (state[key].page < maxPage) {
      state[key].page += 1;
      loader();
    }
  });
}

function clearFilters(ids, key, loader) {
  ids.forEach((id) => {
    const el = $(id);
    if (el) el.value = "";
  });
  state[key].page = 1;
  loader();
}

function applyAccess() {
  document.querySelectorAll("[data-write-only]").forEach((item) => item.classList.toggle("hidden", !canWrite()));
  if (!canWrite() && currentView === "settings") setView("overview");
}

async function setView(view) {
  if (!view || (view === "settings" && !canWrite())) return;
  currentView = view;
  document.querySelectorAll(".view").forEach((item) => item.classList.add("hidden"));
  $(`${view}View`).classList.remove("hidden");
  document.querySelectorAll("[data-view]").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  const titles = {
    overview: "Lippi IAM",
    accounts: "AD 账号台账",
    groups: "AD 组",
    privileged: "高权限账号",
    risks: "风险账号",
    logs: "同步日志",
    settings: "LDAP 与阈值设置",
  };
  $("pageTitle").textContent = titles[view] || "Lippi IAM";
  document.title = `Lippi Ops - ${titles[view] || "Lippi IAM"}`;
  await loadCurrentView();
}

async function loadCurrentView() {
  if (currentView === "overview") return loadSummary();
  if (currentView === "accounts") return loadAccounts();
  if (currentView === "groups") return loadGroups();
  if (currentView === "privileged") return loadPrivileged();
  if (currentView === "risks") return loadRisks();
  if (currentView === "logs") return loadLogs();
  if (currentView === "settings") return loadConfig();
  return null;
}

async function loadSummary() {
  const data = await api("/summary");
  thresholds = { ...thresholds, ...(data.thresholds || {}) };
  $("mAccounts").textContent = num(data.accounts);
  $("mEnabled").textContent = num(data.enabled_accounts);
  $("mGroups").textContent = num(data.groups);
  $("mPrivileged").textContent = num(data.privileged_accounts);
  $("mRisks").textContent = num(data.risks);
  $("riskHigh").textContent = num(data.risk_counts?.high || 0);
  $("riskMedium").textContent = num(data.risk_counts?.medium || 0);
  $("riskLow").textContent = num(data.risk_counts?.low || 0);
  const last = data.last_sync || null;
  $("lastSyncStatus").textContent = statusLabel(last?.status || "-");
  $("lastSyncAccounts").textContent = num(last?.account_count || 0);
  $("lastSyncGroups").textContent = num(last?.group_count || 0);
  $("lastSyncTime").textContent = dateText(last?.finished_at || last?.started_at || "");
  updateSyncState(last);
}

async function loadOptions() {
  optionsData = await api("/options");
  fillSelect("accountDepartmentFilter", optionsData.departments || [], "全部部门");
  fillSelect("accountOuFilter", optionsData.ous || [], "全部 OU");
  fillSelect("accountGroupFilter", optionsData.groups || [], "全部组");
  fillSelect("groupOuFilter", optionsData.ous || [], "全部 OU");
  fillSelect("riskTypeFilter", (optionsData.risk_types || []).map((value) => ({ value, label: riskTypeLabel(value) })), "全部风险类型");
}

async function loadAccounts() {
  const s = state.account;
  const params = new URLSearchParams({
    q: field("accountSearch"),
    department: field("accountDepartmentFilter"),
    ou: field("accountOuFilter"),
    group: field("accountGroupFilter"),
    status: field("accountStatusFilter"),
    privileged: field("accountPrivilegedFilter"),
    risk: field("accountRiskFilter"),
    locked: field("accountLockedFilter"),
    password_policy: field("accountPasswordFilter"),
    last_login: field("accountLoginFilter"),
    account_expiry: field("accountExpiryFilter"),
    page: s.page,
    page_size: s.pageSize,
  });
  const data = await api(`/accounts?${params.toString()}`);
  syncPageState("account", data);
  renderAccounts(data.accounts || []);
  renderAccountSummary();
  updateExportLink("exportAccountsLink", "/iam/api/export/accounts", params);
}

function renderAccounts(rows) {
  $("accountRows").innerHTML = rows.map((item) => `
    <tr class="${item.has_risk ? "row-risk" : ""}">
      <td>
        ${identityBlock(item, "account")}
        ${accountDetails(item)}
      </td>
      <td>${orgCell(item)}</td>
      <td>${statusCell(item)}</td>
      <td>${privilegeCell(item)}</td>
      <td>${loginCell(item)}</td>
      <td>${passwordAndExpiryCell(item)}</td>
    </tr>
  `).join("") || emptyRow(6, "没有匹配的账号");
  renderPager("account", "account");
}

async function loadGroups() {
  const s = state.group;
  const params = new URLSearchParams({
    q: field("groupSearch"),
    ou: field("groupOuFilter"),
    privileged: field("groupPrivilegedFilter"),
    scope: field("groupScopeFilter"),
    member_bucket: field("groupMemberFilter"),
    page: s.page,
    page_size: s.pageSize,
  });
  const data = await api(`/groups?${params.toString()}`);
  syncPageState("group", data);
  renderGroups(data.groups || []);
  renderGroupSummary();
}

function renderGroups(rows) {
  $("groupRows").innerHTML = rows.map((item) => `
    <tr class="${item.is_privileged_group ? "row-privileged" : ""}">
      <td>
        <div class="identity group-identity">
          <span class="avatar">${esc(initials(item.name || item.sam_account_name || "G"))}</span>
          <span>
            <strong>${esc(item.name || "-")}</strong>
            <small>${esc([item.sam_account_name, item.description].filter(Boolean).join(" / "))}</small>
          </span>
        </div>
      </td>
      <td>${scopeCell(item)}</td>
      <td>${memberCell(item)}</td>
      <td>${item.is_privileged_group ? '<span class="badge danger">高权限组</span>' : '<span class="badge">普通组</span>'}</td>
      <td>
        <strong>${esc(item.ou_path || "-")}</strong>
        <small>${esc(item.dn || "")}</small>
      </td>
    </tr>
  `).join("") || emptyRow(5, "没有匹配的 AD 组");
  renderPager("group", "group");
}

async function loadPrivileged() {
  const s = state.privileged;
  const params = new URLSearchParams({
    privileged: "true",
    q: field("privilegedSearch"),
    locked: field("privilegedLockedFilter"),
    password_policy: field("privilegedPasswordFilter"),
    last_login: field("privilegedLoginFilter"),
    page: s.page,
    page_size: s.pageSize,
  });
  const data = await api(`/accounts?${params.toString()}`);
  syncPageState("privileged", data);
  renderPrivileged(data.accounts || []);
  renderPrivilegedSummary();
}

function renderPrivileged(rows) {
  $("privilegedRows").innerHTML = rows.map((item) => `
    <tr class="row-privileged">
      <td>${identityBlock(item, "privileged")}</td>
      <td>
        <div class="inline-tags">${privilegeSourceTags(item)}</div>
        <small>${esc(item.primary_group_id ? `PrimaryGroupID ${item.primary_group_id}` : "")}</small>
      </td>
      <td>${statusCell(item)}</td>
      <td>${loginCell(item)}</td>
      <td>${passwordAndExpiryCell(item)}</td>
    </tr>
  `).join("") || emptyRow(5, "没有匹配的高权限账号");
  renderPager("privileged", "privileged");
}

async function loadRisks() {
  const s = state.risk;
  const params = new URLSearchParams({
    q: field("riskSearch"),
    severity: field("riskSeverityFilter"),
    risk_type: field("riskTypeFilter"),
    privileged: field("riskPrivilegedFilter"),
    enabled: field("riskEnabledFilter"),
    due: field("riskDueFilter"),
    page: s.page,
    page_size: s.pageSize,
  });
  const data = await api(`/risks?${params.toString()}`);
  syncPageState("risk", data);
  renderRisks(data.risks || []);
  renderRiskSummary();
}

function renderRisks(rows) {
  $("riskRows").innerHTML = rows.map((item) => `
    <tr class="severity-${esc(item.severity || "medium")}">
      <td>${severityBadge(item.severity)}</td>
      <td>${riskAccountBlock(item)}</td>
      <td>
        <strong>${esc(riskTypeLabel(item.risk_type))}</strong>
        <small>${esc(item.description || "")}</small>
        <div class="inline-tags">
          ${item.is_privileged ? '<span class="badge danger">高权限</span>' : '<span class="badge">普通</span>'}
          ${item.enabled ? '<span class="badge ok">启用</span>' : '<span class="badge">禁用</span>'}
        </div>
      </td>
      <td><div class="risk-evidence">${evidenceBadges(item.evidence || {})}</div></td>
      <td>${riskTimeCell(item)}</td>
    </tr>
  `).join("") || emptyRow(5, "没有匹配的风险账号");
  renderPager("risk", "risk");
}

async function loadLogs() {
  const params = new URLSearchParams({ status: field("logStatusFilter"), limit: 200 });
  const data = await api(`/sync-logs?${params.toString()}`);
  $("logRows").innerHTML = (data.logs || []).map((item) => `
    <tr>
      <td>${dateStack(item.started_at, item.finished_at)}</td>
      <td>${item.sync_type === "auto" ? "自动" : "手动"}</td>
      <td>${logStatusBadge(item.status)}</td>
      <td>${num(item.account_count)}</td>
      <td>${num(item.group_count)}</td>
      <td>${num(item.risk_count)}</td>
      <td>${esc(item.triggered_by || "-")}</td>
      <td><small>${esc(item.error || "")}</small></td>
    </tr>
  `).join("") || emptyRow(8, "暂无同步日志");
}

async function loadConfig() {
  const data = await api("/config");
  thresholds = { ...thresholds, ...(data.thresholds || {}) };
  const config = data.config || {};
  const form = $("configForm");
  if (!form) return;
  form.domain_host.value = config.domain_host || "";
  form.port.value = config.port || 636;
  form.use_ssl.checked = config.use_ssl !== false;
  form.bind_dn.value = config.bind_dn || "";
  form.bind_password.value = config.bind_password || "";
  form.base_dn.value = config.base_dn || "";
  form.timeout_seconds.value = config.timeout_seconds || 8;
  form.sync_enabled.checked = config.sync_enabled !== false;
  $("scheduleTime").value = cronToTime(config.schedule_cron || "0 2 * * *");
  $("configHint").textContent = config.last_test_at ? `最近测试：${statusLabel(config.last_test_status)} / ${dateText(config.last_test_at)} ${config.last_test_error || ""}` : "";
  fillThresholds(data.thresholds || {});
}

async function saveConfig(event) {
  event.preventDefault();
  const form = $("configForm");
  const payload = Object.fromEntries(new FormData(form).entries());
  payload.use_ssl = form.use_ssl.checked;
  payload.sync_enabled = form.sync_enabled.checked;
  payload.schedule_cron = timeToCron($("scheduleTime").value || "02:00");
  try {
    await api("/config", { method: "POST", body: JSON.stringify(payload) });
    toast("IAM 配置已保存");
    await Promise.all([loadConfig(), loadSummary()]);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function testConfig() {
  const form = $("configForm");
  const payload = Object.fromEntries(new FormData(form).entries());
  payload.use_ssl = form.use_ssl.checked;
  payload.sync_enabled = form.sync_enabled.checked;
  payload.schedule_cron = timeToCron($("scheduleTime").value || "02:00");
  try {
    await api("/config/test", { method: "POST", body: JSON.stringify(payload) });
    toast("LDAP 连接成功");
    await loadConfig();
  } catch (err) {
    toast(err.message, "error");
    await loadConfig();
  }
}

async function manualSync() {
  if (!canWrite()) return;
  try {
    setBusy(true);
    const result = await api("/sync", { method: "POST", body: JSON.stringify({}) });
    toast(`同步完成：账号 ${num(result.account_count)}，组 ${num(result.group_count)}，风险 ${num(result.risk_count)}`);
    await Promise.all([loadOptions(), loadSummary(), loadCurrentView()]);
  } catch (err) {
    toast(err.message, "error");
    await loadSummary();
  } finally {
    setBusy(false);
  }
}

function fillThresholds(values) {
  const form = $("thresholdForm");
  if (!form) return;
  Object.entries(values).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value;
  });
}

async function saveThresholds(event) {
  event.preventDefault();
  const payload = Object.fromEntries(new FormData($("thresholdForm")).entries());
  try {
    const data = await api("/thresholds", { method: "POST", body: JSON.stringify(payload) });
    thresholds = { ...thresholds, ...(data.thresholds || {}) };
    fillThresholds(data.thresholds || {});
    toast("风险阈值已保存");
    await Promise.all([loadSummary(), currentView === "risks" ? loadRisks() : Promise.resolve()]);
  } catch (err) {
    toast(err.message, "error");
  }
}

function syncPageState(key, data) {
  state[key].total = data.total || 0;
  state[key].page = data.page || state[key].page;
  state[key].pageSize = data.page_size || state[key].pageSize;
}

function renderPager(prefix, key) {
  const s = state[key];
  const maxPage = Math.max(1, Math.ceil(s.total / s.pageSize));
  $(`${prefix}PageInfo`).textContent = `共 ${num(s.total)} 条`;
  $(`${prefix}PageLabel`).textContent = `${s.page} / ${maxPage}`;
  $(`${prefix}PageSize`).value = String(s.pageSize);
  $(`${prefix}PrevBtn`).disabled = s.page <= 1;
  $(`${prefix}NextBtn`).disabled = s.page >= maxPage;
}

function renderAccountSummary() {
  renderFilterSummary("accountFilterSummary", [
    { label: "关键字", value: field("accountSearch") },
    { label: "部门", id: "accountDepartmentFilter" },
    { label: "OU", id: "accountOuFilter" },
    { label: "组", id: "accountGroupFilter" },
    { label: "状态", id: "accountStatusFilter" },
    { label: "权限", id: "accountPrivilegedFilter" },
    { label: "风险", id: "accountRiskFilter" },
    { label: "锁定", id: "accountLockedFilter" },
    { label: "密码", id: "accountPasswordFilter" },
    { label: "登录", id: "accountLoginFilter" },
    { label: "账号到期", id: "accountExpiryFilter" },
  ]);
}

function renderGroupSummary() {
  renderFilterSummary("groupFilterSummary", [
    { label: "关键字", value: field("groupSearch") },
    { label: "OU", id: "groupOuFilter" },
    { label: "权限", id: "groupPrivilegedFilter" },
    { label: "作用域", id: "groupScopeFilter" },
    { label: "成员规模", id: "groupMemberFilter" },
  ]);
}

function renderPrivilegedSummary() {
  renderFilterSummary("privilegedFilterSummary", [
    { label: "关键字", value: field("privilegedSearch") },
    { label: "锁定", id: "privilegedLockedFilter" },
    { label: "密码", id: "privilegedPasswordFilter" },
    { label: "登录", id: "privilegedLoginFilter" },
  ]);
}

function renderRiskSummary() {
  renderFilterSummary("riskFilterSummary", [
    { label: "关键字", value: field("riskSearch") },
    { label: "级别", id: "riskSeverityFilter" },
    { label: "类型", id: "riskTypeFilter" },
    { label: "账号", id: "riskPrivilegedFilter" },
    { label: "状态", id: "riskEnabledFilter" },
    { label: "依据", id: "riskDueFilter" },
  ]);
}

function renderFilterSummary(id, items) {
  const host = $(id);
  if (!host) return;
  const active = items
    .map((item) => ({ label: item.label, value: item.value ?? selectedLabel(item.id) }))
    .filter((item) => String(item.value || "").trim());
  host.innerHTML = active.length
    ? active.map((item) => `<span class="filter-chip"><b>${esc(item.label)}</b>${esc(item.value)}</span>`).join("")
    : '<span class="filter-chip muted">全部数据</span>';
}

function updateExportLink(id, base, params) {
  const link = $(id);
  if (!link) return;
  const exportParams = new URLSearchParams(params);
  exportParams.delete("page");
  exportParams.delete("page_size");
  const query = exportParams.toString();
  link.href = query ? `${base}?${query}` : base;
}

function updateSyncState(last) {
  const pill = $("syncState");
  pill.className = "state-pill";
  if (!last) {
    pill.textContent = "未同步";
    pill.classList.add("warn");
    return;
  }
  pill.textContent = statusLabel(last.status);
  pill.classList.add(last.status === "success" ? "ok" : last.status === "failed" ? "danger" : "warn");
}

function setBusy(busy) {
  ["overviewSyncBtn", "manualSyncBtn"].forEach((id) => {
    if ($(id)) $(id).disabled = busy;
  });
}

function fillSelect(id, values, label) {
  const select = $(id);
  if (!select) return;
  const current = select.value;
  const items = values.map((item) => (typeof item === "string" ? { value: item, label: item } : item));
  select.innerHTML = `<option value="">${esc(label)}</option>` + items.map((item) => `<option value="${esc(item.value)}">${esc(item.label)}</option>`).join("");
  select.value = items.some((item) => item.value === current) ? current : "";
}

function identityBlock(item, tone) {
  const label = item.display_name || item.cn || item.sam_account_name || "-";
  const meta = [item.cn && item.cn !== label ? item.cn : "", item.description || "", item.mail || item.department || ""].filter(Boolean).join(" / ");
  return `
    <div class="identity ${tone ? `identity-${tone}` : ""}">
      <span class="avatar">${esc(initials(label))}</span>
      <span>
        <strong>${esc(item.sam_account_name || "-")}</strong>
        <small>${esc(label)}</small>
        <small>${esc(meta)}</small>
      </span>
    </div>
  `;
}

function riskAccountBlock(item) {
  return `
    <div class="identity identity-risk">
      <span class="avatar">${esc(initials(item.display_name || item.sam_account_name || "R"))}</span>
      <span>
        <strong>${esc(item.sam_account_name || "-")}</strong>
        <small>${esc(item.display_name || item.department || "")}</small>
        <small>${esc(item.ou_path || "")}</small>
      </span>
    </div>
  `;
}

function accountDetails(item) {
  const groups = (item.member_of || []).join("; ");
  return `
    <details class="row-details">
      <summary>完整字段</summary>
      <dl>
        <dt>UPN</dt><dd>${esc(item.user_principal_name || "-")}</dd>
        <dt>中文名</dt><dd>${esc(item.cn || "-")}</dd>
        <dt>描述</dt><dd>${esc(item.description || "-")}</dd>
        <dt>DN</dt><dd>${esc(item.dn || "-")}</dd>
        <dt>SID</dt><dd>${esc(item.sid || "-")}</dd>
        <dt>GUID</dt><dd>${esc(item.object_guid || "-")}</dd>
        <dt>职务</dt><dd>${esc(item.title || "-")}</dd>
        <dt>公司</dt><dd>${esc(item.company || "-")}</dd>
        <dt>手机</dt><dd>${esc(item.mobile || "-")}</dd>
        <dt>所属组</dt><dd>${esc(groups || "-")}</dd>
        <dt>密码修改</dt><dd>${dateText(item.pwd_last_set_at)}</dd>
        <dt>同步时间</dt><dd>${dateText(item.last_synced_at)}</dd>
        <dt>UAC</dt><dd>${esc(item.user_account_control || 0)}</dd>
      </dl>
    </details>
  `;
}

function orgCell(item) {
  return `
    <div class="cell-stack">
      <strong>${esc(item.department || "-")}</strong>
      <small>${esc(item.ou_path || item.dn || "")}</small>
      ${item.title || item.company ? `<small>${esc([item.title, item.company].filter(Boolean).join(" / "))}</small>` : ""}
    </div>
  `;
}

function statusCell(item) {
  return `
    <div class="cell-stack">
      <span>${statusBadge(item.enabled)}</span>
      <div class="inline-tags">${item.locked ? '<span class="badge warn">已锁定</span>' : '<span class="badge ok">未锁定</span>'}</div>
    </div>
  `;
}

function privilegeCell(item) {
  return `
    <div class="cell-stack">
      <span>${item.is_privileged ? '<span class="badge danger">高权限</span>' : '<span class="badge">普通</span>'}</span>
      <div class="inline-tags">${privilegeSourceTags(item)}</div>
      ${item.has_risk ? '<small class="danger-text">命中风险</small>' : ""}
    </div>
  `;
}

function privilegeSourceTags(item) {
  const sources = item.privileged_via && item.privileged_via.length ? item.privileged_via : (item.is_privileged ? ["administrator"] : []);
  return sources.length ? sources.map((value) => `<span class="mini-tag">${esc(value)}</span>`).join("") : '<span class="mini-tag muted">无</span>';
}

function loginCell(item) {
  const days = daysAgo(item.last_logon_at);
  const tone = days === null ? "warn" : days > 90 ? "danger" : days > 30 ? "warn" : "ok";
  const label = days === null ? "从未登录" : `${days} 天前`;
  return `
    <div class="time-cell ${tone}">
      <strong>${esc(label)}</strong>
      <small>${dateText(item.last_logon_at)}</small>
    </div>
  `;
}

function passwordAndExpiryCell(item) {
  return `
    <div class="cell-stack">
      ${passwordPolicy(item)}
      ${accountExpiryText(item)}
    </div>
  `;
}

function passwordPolicy(item) {
  const passwordExpires = normalizeDate(item.password_expires_at);
  const days = passwordExpires ? Math.ceil((passwordExpires.getTime() - Date.now()) / 86400000) : null;
  let badge = '<span class="badge ok">按策略</span>';
  let detail = item.password_expires_at ? `密码到期：${dateText(item.password_expires_at)}` : "密码到期：未读取";
  if (item.password_never_expires) {
    badge = '<span class="badge warn">密码永不过期</span>';
    detail = "密码策略：永不过期";
  } else if (item.password_expired || (days !== null && days < 0)) {
    badge = '<span class="badge danger">密码已过期</span>';
    detail = `密码到期：${dateText(item.password_expires_at)}`;
  } else if (days !== null && days <= Number(thresholds.password_expiring_days || 7)) {
    badge = '<span class="badge warn">密码即将到期</span>';
    detail = `剩余 ${Math.max(days, 0)} 天`;
  }
  return `<div>${badge}<small>${esc(detail)}</small></div>`;
}

function accountExpiryText(item) {
  const expires = normalizeDate(item.account_expires_at);
  if (!expires) return '<div><span class="badge">账号永不过期</span><small>账号到期：永不过期</small></div>';
  const days = Math.ceil((expires.getTime() - Date.now()) / 86400000);
  if (days < 0) return `<div><span class="badge danger">账号已过期</span><small>${dateText(item.account_expires_at)}</small></div>`;
  if (days <= Number(thresholds.account_expiring_days || 14)) return `<div><span class="badge warn">账号即将到期</span><small>剩余 ${Math.max(days, 0)} 天</small></div>`;
  return `<div><span class="badge ok">账号有效</span><small>${dateText(item.account_expires_at)}</small></div>`;
}

function scopeCell(item) {
  return `
    <div class="cell-stack">
      <span>${scopePill(item.scope)}</span>
      <small>${esc(item.group_type || "")}</small>
    </div>
  `;
}

function memberCell(item) {
  const members = item.members || [];
  const preview = members.slice(0, 3).join("; ");
  return `
    <div class="cell-stack">
      <span class="count-pill">${num(item.member_count)}</span>
      ${item.member_count === 0 ? '<span class="badge warn">空组</span>' : ""}
      <small>${esc(preview)}${members.length > 3 ? ` 等 ${members.length} 个成员` : ""}</small>
    </div>
  `;
}

function riskTimeCell(item) {
  const values = [
    item.last_logon_at ? `登录：${dateText(item.last_logon_at)}` : "",
    item.password_expires_at ? `密码：${dateText(item.password_expires_at)}` : "",
    item.account_expires_at ? `账号：${dateText(item.account_expires_at)}` : "",
  ].filter(Boolean);
  return `<div class="cell-stack">${values.map((value) => `<small>${esc(value)}</small>`).join("") || "<small>-</small>"}</div>`;
}

function dateStack(start, finish) {
  return `
    <div class="cell-stack">
      <strong>${dateText(start)}</strong>
      <small>${finish ? `完成：${dateText(finish)}` : ""}</small>
    </div>
  `;
}

function evidenceBadges(evidence) {
  const labels = {
    inactive_days: "未登录天数",
    days_left: "剩余天数",
    stale_days: "未改密天数",
    account_expires_at: "账号到期",
    password_expires_at: "密码到期",
    user_account_control: "UAC",
  };
  const entries = Object.entries(evidence || {});
  return entries.length
    ? entries.map(([key, value]) => `<span class="mini-tag"><b>${esc(labels[key] || key)}</b>${esc(value)}</span>`).join("")
    : '<span class="mini-tag muted">无</span>';
}

function statusBadge(enabled) {
  return enabled ? '<span class="badge ok">启用</span>' : '<span class="badge">禁用</span>';
}

function severityBadge(value) {
  if (value === "high") return '<span class="badge danger">高</span>';
  if (value === "medium") return '<span class="badge warn">中</span>';
  return '<span class="badge">低</span>';
}

function logStatusBadge(value) {
  if (value === "success") return '<span class="badge ok">成功</span>';
  if (value === "failed") return '<span class="badge danger">失败</span>';
  return '<span class="badge warn">运行中</span>';
}

function scopePill(value) {
  const label = scopeLabel(value) || "-";
  return `<span class="scope-pill">${esc(label)}</span>`;
}

function statusLabel(value) {
  return { success: "成功", failed: "失败", running: "运行中" }[value] || value || "-";
}

function scopeLabel(value) {
  return { universal: "通用", domain_local: "域本地", global: "全局" }[value] || value;
}

function riskTypeLabel(value) {
  return {
    account_expired_enabled: "账号已过期仍启用",
    password_expired_enabled: "密码已过期仍启用",
    privileged_password_never_expires: "高权限密码永不过期",
    privileged_inactive: "高权限长期未登录",
    normal_inactive: "普通账号长期未登录",
    password_expiring: "密码即将到期",
    account_expiring: "账号即将到期",
    stale_password: "长期未改密码",
  }[value] || value || "-";
}

function dateText(value, empty = "-") {
  const date = normalizeDate(value);
  if (!date) return empty;
  if (typeof date === "string") return date;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date).replaceAll("/", "-");
}

function normalizeDate(value) {
  const text = String(value || "").trim();
  if (!text || text === "0" || text === "9223372036854775807" || text.startsWith("1601-01-01")) return null;
  if (/^\d{14}(?:\.0)?Z$/i.test(text)) {
    const match = text.match(/^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})/);
    if (!match) return null;
    const [, year, month, day, hour, minute, second] = match;
    return new Date(Date.UTC(Number(year), Number(month) - 1, Number(day), Number(hour), Number(minute), Number(second)));
  }
  if (/^\d{12,}$/.test(text)) {
    try {
      const ticks = BigInt(text);
      if (ticks <= 0n || ticks >= 9223372036854775807n) return null;
      const unixMs = Number((ticks - 116444736000000000n) / 10000n);
      const date = new Date(unixMs);
      return Number.isNaN(date.getTime()) ? null : date;
    } catch (_err) {
      return text;
    }
  }
  const date = new Date(text);
  return Number.isNaN(date.getTime()) ? text : date;
}

function daysAgo(value) {
  const date = normalizeDate(value);
  if (!date || typeof date === "string") return null;
  return Math.max(0, Math.floor((Date.now() - date.getTime()) / 86400000));
}

function timeToCron(value) {
  const [hour, minute] = String(value || "02:00").split(":").map((item) => Number(item || 0));
  return `${Math.max(0, Math.min(59, minute))} ${Math.max(0, Math.min(23, hour))} * * *`;
}

function cronToTime(cron) {
  const parts = String(cron || "0 2 * * *").trim().split(/\s+/);
  if (parts.length !== 5) return "02:00";
  const minute = String(Number(parts[0] || 0)).padStart(2, "0");
  const hour = String(Number(parts[1] || 2)).padStart(2, "0");
  return `${hour}:${minute}`;
}

function updateClock() {
  $("systemClock").textContent = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date()).replaceAll("/", "-");
}

function applyTheme() {
  const legacy = { light: "clear", default: "clear", enterprise: "blue", calm: "green" };
  const theme = localStorage.getItem("lippi-ops-theme") || localStorage.getItem("lippiTheme") || "clear";
  document.documentElement.dataset.theme = ["clear", "cloud", "blue", "green", "warm", "dark"].includes(theme) ? theme : (legacy[theme] || "clear");
}

function selectedLabel(id) {
  const el = $(id);
  if (!el || !el.value) return "";
  const selected = el.options?.[el.selectedIndex];
  return selected ? selected.textContent : el.value;
}

function field(id) {
  return $(id)?.value || "";
}

function initials(value) {
  const text = String(value || "").trim();
  if (!text) return "-";
  if (/^[A-Za-z0-9_.-]+$/.test(text)) return text.slice(0, 2).toUpperCase();
  return Array.from(text).slice(0, 2).join("");
}

function num(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function emptyRow(colspan, text) {
  return `<tr><td class="empty-cell" colspan="${colspan}">${esc(text)}</td></tr>`;
}

function toast(message, type = "ok") {
  const item = document.createElement("div");
  item.className = `toast ${type}`;
  item.textContent = message;
  $("toastHost").appendChild(item);
  setTimeout(() => item.remove(), 3600);
}

function debounce(fn, wait) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

bootstrap().catch((err) => {
  console.error(err);
  toast(err.message || "加载失败", "error");
});
