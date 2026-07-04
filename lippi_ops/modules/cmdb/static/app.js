const $ = (id) => document.getElementById(id);
const API_BASE = "/cmdb/api";

let currentUser = { username: "", role: "", display_role: "" };
let currentView = "overview";
let options = { categories: {}, departments: [], clusters: [], storages: [], hosts: [], datastores: [], datastore_candidates: [], current_year: new Date().getFullYear() };
let assets = [];
let vms = [];
let report = null;
let pulseDevices = [];
let vcheckVms = [];
let cmdbVcenters = [];
let selectedAssetIds = new Set();
let selectedVmIds = new Set();
let selectedPulseIds = new Set();
let selectedVcheckVmIds = new Set();
let selectedVcenterIds = new Set();
let assetSort = { key: "name", dir: "asc" };
let vmSort = { key: "name", dir: "asc" };
let assetPage = 1;
let assetPageSize = 100;
let vmPage = 1;
let vmPageSize = 100;
let pulsePage = 1;
let pulsePageSize = 50;
let pulseCandidateCollapsed = false;
let vcheckPage = 1;
let vcheckPageSize = 50;
let vcheckCandidateCollapsed = false;
let importSection = "vms";
let editingAssetSnapshot = null;
let editingShareAsset = null;
let optionsLoaded = false;
let assetsLoaded = false;
let vmsLoaded = false;
let reportLoaded = false;
let optionsLoadPromise = null;
let assetsLoadPromise = null;
let vmsLoadPromise = null;
let reportLoadPromise = null;
let categorySelections = { asset_groups: new Set(), departments: new Set(), locations: new Set() };
let categorySort = { asset_groups: { key: "name", dir: "asc" }, departments: { key: "name", dir: "asc" }, locations: { key: "name", dir: "asc" } };

const CATEGORY_CONFIG = {
  asset_groups: { target: "categoryAssetGroups", title: "资产分组" },
  departments: { target: "categoryDepartments", title: "部门" },
  locations: { target: "categoryLocations", title: "位置" },
};
const SHARED_VM_DEPARTMENT = "公共";

function apiUrl(path) {
  const value = String(path || "");
  return `${API_BASE}${value.startsWith("/") ? value : `/${value}`}`;
}

async function api(path, options = {}) {
  const headers = options.body instanceof FormData ? {} : { "Content-Type": "application/json" };
  const res = await fetch(apiUrl(path), { ...options, headers: { ...headers, ...(options.headers || {}) }, credentials: "same-origin" });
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

function selectedYear() {
  return Number($("yearInput").value || options.current_year || new Date().getFullYear());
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

async function bootstrap() {
  updateClock();
  setInterval(updateClock, 1000);
  $("yearInput").value = options.current_year || new Date().getFullYear();
  currentUser = await api("/auth/me");
  $("footerUser").textContent = currentUser.username || "-";
  $("footerRole").textContent = currentUser.display_role || currentUser.role || "-";
  bindEvents();
  setupListChrome();
  enhanceSearchInputs();
  applyAccess();
  if (window.location.hash === "#categories" && canWrite()) setView("categories");
  $("appView").classList.remove("hidden");
  updateExportLinks();
  runBackground(ensureOptions(), "基础配置加载失败");
  runBackground(ensureCostReport(), "CMDB 总览加载失败");
}

function bindEvents() {
  document.querySelectorAll("[data-view]").forEach((item) => item.addEventListener("click", () => setView(item.dataset.view)));
  document.querySelectorAll("[data-jump]").forEach((item) => item.addEventListener("click", () => setView(item.dataset.jump)));
  document.querySelectorAll("[data-import-section]").forEach((item) => item.addEventListener("click", () => setImportSection(item.dataset.importSection)));
  $("yearInput").addEventListener("change", refreshAll);
  $("assetTypeFilter").addEventListener("change", () => { assetPage = 1; loadAssets(); });
  $("assetSearch").addEventListener("input", debounce(() => { assetPage = 1; loadAssets(); }, 250));
  $("vmSearch").addEventListener("input", debounce(() => { vmPage = 1; loadVms(); }, 250));
  $("vcheckVmSearch").addEventListener("input", debounce(loadVcheckVmCandidates, 250));
  bindFilterControls();
  $("refreshAssetsBtn").addEventListener("click", loadAssets);
  $("refreshVmsBtn").addEventListener("click", loadVms);
  $("newAssetBtn").addEventListener("click", () => openAssetModal());
  $("assetForm").addEventListener("submit", saveAsset);
  $("assetForm").asset_type.addEventListener("change", updateAssetFormVisibility);
  document.querySelectorAll("[data-close-modal]").forEach((item) => item.addEventListener("click", closeAssetModal));
  document.querySelectorAll("[data-add-category]").forEach((item) => item.addEventListener("click", () => openCategoryModal(item.dataset.addCategory)));
  document.querySelectorAll("[data-close-category-modal]").forEach((item) => item.addEventListener("click", closeCategoryModal));
  $("categoryForm").addEventListener("submit", saveCategory);
  $("categoriesView").addEventListener("click", handleCategoryListClick);
  $("categoriesView").addEventListener("change", handleCategoryListChange);
  $("assetRows").addEventListener("click", handleAssetAction);
  $("assetRows").addEventListener("change", handleAssetSelection);
  $("vmRows").addEventListener("click", handleAssetAction);
  $("vmRows").addEventListener("change", handleVmSelection);
  document.querySelector("#assetsView thead").addEventListener("click", (event) => handleSortClick(event, "asset"));
  document.querySelector("#virtualsView thead").addEventListener("click", (event) => handleSortClick(event, "vm"));
  $("assetSelectPage").addEventListener("change", toggleAssetPageSelection);
  $("assetPageSize").addEventListener("change", () => { assetPageSize = Number($("assetPageSize").value || 20); assetPage = 1; renderAssets(); updateAssetSelectionUi(); });
  $("assetPrevPageBtn").addEventListener("click", () => { assetPage -= 1; renderAssets(); updateAssetSelectionUi(); });
  $("assetNextPageBtn").addEventListener("click", () => { assetPage += 1; renderAssets(); updateAssetSelectionUi(); });
  $("vmSelectPage").addEventListener("change", toggleVmPageSelection);
  $("vmPageSize").addEventListener("change", () => { vmPageSize = Number($("vmPageSize").value || 20); vmPage = 1; renderVms(); updateVmSelectionUi(); });
  $("vmPrevPageBtn").addEventListener("click", () => { vmPage -= 1; renderVms(); updateVmSelectionUi(); });
  $("vmNextPageBtn").addEventListener("click", () => { vmPage += 1; renderVms(); updateVmSelectionUi(); });
  $("selectAllAssetsBtn").addEventListener("click", () => selectAssetRows(assetRowsForView().map((item) => item.id)));
  $("clearAssetSelectionBtn").addEventListener("click", () => { selectedAssetIds.clear(); renderAssets(); updateAssetSelectionUi(); });
  $("deleteSelectedAssetsBtn").addEventListener("click", () => deleteSelectedAssets("asset"));
  $("downloadSelectedAssetsBtn").addEventListener("click", () => downloadAssetRows("selected"));
  $("downloadAllAssetsBtn").addEventListener("click", () => downloadAssetRows("all"));
  $("selectAllVmsBtn").addEventListener("click", () => selectVmRows(vmRowsForView().map((item) => item.id)));
  $("clearVmSelectionBtn").addEventListener("click", () => { selectedVmIds.clear(); renderVms(); updateVmSelectionUi(); });
  $("deleteSelectedVmsBtn").addEventListener("click", () => deleteSelectedAssets("vm"));
  $("downloadSelectedVmsBtn").addEventListener("click", () => downloadVmRows("selected"));
  $("downloadAllVmsBtn").addEventListener("click", () => downloadVmRows("all"));
  $("applyAssetBulkBtn").addEventListener("click", () => applyBulkUpdate("asset"));
  $("applyVmBulkBtn").addEventListener("click", () => applyBulkUpdate("vm"));
  $("maintenanceImportBtn").addEventListener("click", () => uploadImport("maintenanceImportFile", "/maintenance/import"));
  $("pulsePreviewBtn").addEventListener("click", previewPulse);
  $("pulsePageSize").addEventListener("change", () => { pulsePageSize = Number($("pulsePageSize").value || 10); pulsePage = 1; renderPulseDevices(); });
  $("pulsePrevPageBtn").addEventListener("click", () => { pulsePage -= 1; renderPulseDevices(); });
  $("pulseNextPageBtn").addEventListener("click", () => { pulsePage += 1; renderPulseDevices(); });
  $("pulseSelectPage").addEventListener("change", togglePulsePageSelection);
  $("pulseDeviceRows").addEventListener("change", handlePulseSelection);
  $("assetDeviceSelectImportableBtn").addEventListener("click", selectImportableAssetDevices);
  $("assetDeviceClearSelectionBtn").addEventListener("click", () => { selectedPulseIds.clear(); renderPulseDevices(); });
  $("pulseCandidateToggleBtn").addEventListener("click", () => toggleCandidatePanel("pulse"));
  $("pulseImportBtn").addEventListener("click", importPulse);
  $("assetDeviceAddBtn").addEventListener("click", () => openAssetModal());
  $("cmdbVcenterForm").addEventListener("submit", saveCmdbVcenter);
  $("testCmdbVcenterBtn").addEventListener("click", testCmdbVcenterForm);
  $("resetCmdbVcenterBtn").addEventListener("click", resetCmdbVcenterForm);
  $("discoverAllClustersBtn").addEventListener("click", discoverAllVmCandidates);
  $("cmdbVcenterRows").addEventListener("click", handleCmdbVcenterAction);
  $("cmdbVcenterRows").addEventListener("change", handleCmdbVcenterSelection);
  $("cmdbVcenterSelectAll").addEventListener("change", toggleAllCmdbVcenters);
  $("vcheckSyncBtn").addEventListener("click", syncVcheckVms);
  $("vcheckSelectAllBtn").addEventListener("click", () => selectVcheckRows(vcheckRowsForView().map((item) => item.id)));
  $("vcheckVmSelectPage").addEventListener("change", toggleVcheckPageSelection);
  $("vcheckVmRows").addEventListener("change", handleVcheckSelection);
  $("vcheckPageSize").addEventListener("change", () => { vcheckPageSize = Number($("vcheckPageSize").value || 10); vcheckPage = 1; renderVcheckVms(); });
  $("vcheckPrevPageBtn").addEventListener("click", () => { vcheckPage -= 1; renderVcheckVms(); });
  $("vcheckNextPageBtn").addEventListener("click", () => { vcheckPage += 1; renderVcheckVms(); });
  $("vcheckCandidateToggleBtn").addEventListener("click", () => toggleCandidatePanel("vcheck"));
  $("vcheckImportBtn").addEventListener("click", importVcheckVms);
  $("clusterForm").addEventListener("submit", saveCluster);
  $("resetClusterFormBtn").addEventListener("click", resetClusterForm);
  $("datastoreForm").addEventListener("submit", saveDatastore);
  $("datastoreForm").storage_backend.addEventListener("change", () => updateDatastoreTargetOptions());
  $("datastoreForm").datastore_keys.addEventListener("change", () => { updateDatastoreTargetOptions(); updateDatastoreSelectionMeta(); });
  $("selectAllDatastoreOptionsBtn").addEventListener("click", selectAllDatastoreOptions);
  $("clearDatastoreOptionsBtn").addEventListener("click", clearDatastoreOptions);
  $("resetDatastoreFormBtn").addEventListener("click", resetDatastoreForm);
  $("costShareForm").addEventListener("submit", saveCostShares);
  $("addCostShareRowBtn").addEventListener("click", () => addCostShareRow());
  $("costShareRows").addEventListener("input", updateCostShareTotal);
  $("costShareRows").addEventListener("click", handleCostShareRowAction);
  document.querySelectorAll("[data-close-share-modal]").forEach((item) => item.addEventListener("click", closeCostShareModal));
  document.querySelectorAll("[data-close-vm-cost-modal]").forEach((item) => item.addEventListener("click", closeVmCostModal));
  $("logoutBtn").addEventListener("click", async () => {
    await fetch("/api/core/logout", { method: "POST" });
    window.location.href = "/login";
  });
}

function bindFilterControls() {
  bindSelectFilter(["assetDepartmentFilter", "assetClusterFilter", "assetCostFilter", "assetQualityFilter"], () => {
    assetPage = 1;
    renderAssets();
    updateAssetSelectionUi();
  });
  bindSelectFilter(["vmVcenterFilter", "vmClusterFilter", "vmDepartmentFilter", "vmDiscoveryFilter", "vmCostFilter"], () => {
    vmPage = 1;
    renderVms();
    updateVmSelectionUi();
  });
  bindSelectFilter(["pulseStatusFilter", "pulseGroupFilter", "pulseQualityFilter"], () => {
    pulsePage = 1;
    renderPulseDevices();
  });
  bindSelectFilter(["vcheckStatusFilter", "vcheckVcenterFilter", "vcheckClusterFilter", "vcheckIpFilter"], () => {
    vcheckPage = 1;
    renderVcheckVms();
  });
  bindSelectFilter(["costDepartmentFilter", "costColumnFilter", "costAmountFilter", "pendingSourceFilter", "pendingCostTypeFilter"], renderCostReport);
  bindSelectFilter(["relationDatastoreBackendFilter", "relationDatastoreTargetFilter"], renderCostReport);
  $("clearAssetFiltersBtn").addEventListener("click", () => clearFilters(["assetDepartmentFilter", "assetClusterFilter", "assetCostFilter", "assetQualityFilter"], () => { assetPage = 1; renderAssets(); updateAssetSelectionUi(); }));
  $("clearVmFiltersBtn").addEventListener("click", () => clearFilters(["vmVcenterFilter", "vmClusterFilter", "vmDepartmentFilter", "vmDiscoveryFilter", "vmCostFilter"], () => { vmPage = 1; renderVms(); updateVmSelectionUi(); }));
  $("clearPulseFiltersBtn").addEventListener("click", () => clearFilters(["pulseStatusFilter", "pulseGroupFilter", "pulseQualityFilter"], () => { pulsePage = 1; renderPulseDevices(); }));
  $("clearVcheckFiltersBtn").addEventListener("click", () => clearFilters(["vcheckStatusFilter", "vcheckVcenterFilter", "vcheckClusterFilter", "vcheckIpFilter"], () => { vcheckPage = 1; renderVcheckVms(); }));
  $("clearCostFiltersBtn").addEventListener("click", () => clearFilters(["costDepartmentFilter", "costColumnFilter", "costAmountFilter"], renderCostReport));
  $("clearPendingFiltersBtn").addEventListener("click", () => clearFilters(["pendingSourceFilter", "pendingCostTypeFilter"], renderCostReport));
  $("clearRelationDatastoreFiltersBtn").addEventListener("click", () => clearFilters(["relationDatastoreBackendFilter", "relationDatastoreTargetFilter"], renderCostReport));
}

function setupListChrome() {
  const pagedTbodyMap = {
    assetRows: "asset",
    vmRows: "vm",
    pulseDeviceRows: "pulse",
    vcheckVmRows: "vcheck",
  };
  document.querySelectorAll(".page-content .view .table-wrap").forEach((tableWrap, index) => {
    if (tableWrap.dataset.listChrome === "1") return;
    const tbodyId = tableWrap.querySelector("tbody")?.id || "";
    const pagerPrefix = pagedTbodyMap[tbodyId] || "";
    const hasExistingCollapse = Boolean(tableWrap.closest("#pulseCandidateBody, #vcheckCandidateBody"));
    if (!pagerPrefix && hasExistingCollapse) return;

    tableWrap.dataset.listChrome = "1";
    const controls = document.createElement("div");
    controls.className = "list-top-controls";
    controls.dataset.listControls = tbodyId || `list-${index}`;

    if (!hasExistingCollapse) {
      const toggle = document.createElement("button");
      toggle.className = "btn";
      toggle.type = "button";
      toggle.textContent = "折叠清单";
      toggle.dataset.collapseList = tbodyId || `list-${index}`;
      toggle.addEventListener("click", () => {
        const collapsed = tableWrap.classList.toggle("collapsed-list");
        toggle.textContent = collapsed ? "展开清单" : "折叠清单";
      });
      controls.appendChild(toggle);
    }

    if (pagerPrefix) controls.appendChild(createTopPager(pagerPrefix));
    if (!controls.children.length) return;
    tableWrap.parentNode.insertBefore(controls, tableWrap);
  });
}

function createTopPager(prefix) {
  const pager = document.createElement("div");
  pager.className = "candidate-pager top-pager";
  pager.innerHTML = `
    <span data-page-info="${prefix}">共 0 条</span>
    <select data-page-size="${prefix}">
      <option value="20">20 条/页</option>
      <option value="50">50 条/页</option>
      <option value="100">100 条/页</option>
    </select>
    <button class="btn" type="button" data-page-action="${prefix}:prev">上一页</button>
    <span data-page-label="${prefix}">1 / 1</span>
    <button class="btn" type="button" data-page-action="${prefix}:next">下一页</button>
  `;
  pager.querySelector("[data-page-size]").addEventListener("change", (event) => changePagedListSize(prefix, Number(event.target.value || 20)));
  pager.querySelectorAll("[data-page-action]").forEach((button) => {
    button.addEventListener("click", () => movePagedList(prefix, button.dataset.pageAction.endsWith(":next") ? 1 : -1));
  });
  return pager;
}

function pagedListState(prefix) {
  const config = {
    asset: {
      get page() { return assetPage; },
      set page(value) { assetPage = value; },
      get size() { return assetPageSize; },
      set size(value) { assetPageSize = value; },
      render: () => { renderAssets(); updateAssetSelectionUi(); },
    },
    vm: {
      get page() { return vmPage; },
      set page(value) { vmPage = value; },
      get size() { return vmPageSize; },
      set size(value) { vmPageSize = value; },
      render: () => { renderVms(); updateVmSelectionUi(); },
    },
    pulse: {
      get page() { return pulsePage; },
      set page(value) { pulsePage = value; },
      get size() { return pulsePageSize; },
      set size(value) { pulsePageSize = value; },
      render: renderPulseDevices,
    },
    vcheck: {
      get page() { return vcheckPage; },
      set page(value) { vcheckPage = value; },
      get size() { return vcheckPageSize; },
      set size(value) { vcheckPageSize = value; },
      render: renderVcheckVms,
    },
  };
  return config[prefix];
}

function changePagedListSize(prefix, size) {
  const state = pagedListState(prefix);
  if (!state) return;
  state.size = size;
  state.page = 1;
  state.render();
}

function movePagedList(prefix, delta) {
  const state = pagedListState(prefix);
  if (!state) return;
  state.page += delta;
  state.render();
}

function bindSelectFilter(ids, handler) {
  ids.forEach((id) => $(id)?.addEventListener("change", handler));
}

function clearFilters(ids, handler) {
  ids.forEach((id) => {
    if ($(id)) $(id).value = "";
  });
  handler();
}

function applyAccess() {
  document.querySelectorAll("[data-write-only]").forEach((item) => item.classList.toggle("hidden", !canWrite()));
}

function setView(view) {
  currentView = view;
  document.querySelectorAll(".view").forEach((item) => item.classList.add("hidden"));
  $(`${view}View`).classList.remove("hidden");
  document.querySelectorAll("[data-view]").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  const titleMap = {
    overview: "资产运营中心",
    assets: "资产台账",
    virtuals: "虚拟机清单",
    relations: "资源关系",
    costs: "维保费用",
    imports: "数据导入",
    categories: "分类管理",
    settings: "基础配置",
  };
  $("pageTitle").textContent = titleMap[view] || "资产运营中心";
  if (view === "categories") window.history.replaceState(null, "", "#categories");
  else if (window.location.hash) window.history.replaceState(null, "", window.location.pathname);
  if (view === "costs") runBackground(loadCostReport(), "费用报表加载失败");
  else if (["overview", "relations"].includes(view)) runBackground(ensureCostReport(), "费用报表加载失败");
  if (["relations", "categories", "settings", "assets", "virtuals", "imports"].includes(view)) runBackground(ensureOptions(), "基础配置加载失败");
  if (view === "assets") runBackground(ensureAssets(), "资产台账加载失败");
  if (view === "virtuals") {
    runBackground(ensureVms(), "虚拟机清单加载失败");
    runBackground(ensureCostReport(), "虚拟机维保价格加载失败");
  }
  if (view === "imports") {
    setImportSection(importSection);
    renderPulseDevices();
    if (!cmdbVcenters.length) loadCmdbVcenters();
    if (!vcheckVms.length) loadVcheckVmCandidates();
  }
}

function setImportSection(section = "vms") {
  importSection = section || "vms";
  document.querySelectorAll("[data-import-section]").forEach((item) => {
    item.classList.toggle("active", item.dataset.importSection === importSection);
  });
  document.querySelectorAll("[data-import-section-panel]").forEach((item) => {
    item.classList.toggle("hidden", item.dataset.importSectionPanel !== importSection);
  });
}

async function refreshAll() {
  reportLoaded = false;
  const tasks = [loadCostReport()];
  if (assetsLoaded || currentView === "assets") tasks.push(loadAssets());
  if (vmsLoaded || currentView === "virtuals") tasks.push(loadVms());
  await Promise.all(tasks);
  updateExportLinks();
}

async function refreshChangedInventory({ reloadAssets = true, reloadVms = false, reloadReport = true, reloadOptions = true } = {}) {
  const tasks = [];
  if (reloadOptions) {
    optionsLoaded = false;
    tasks.push(loadOptions());
  }
  if (reloadAssets) assetsLoaded = false;
  if (reloadVms) vmsLoaded = false;
  if (reloadReport) reportLoaded = false;
  if (reloadAssets && currentView === "assets") tasks.push(loadAssets());
  if (reloadVms && currentView === "virtuals") tasks.push(loadVms());
  if (reloadReport && ["overview", "relations", "costs", "virtuals"].includes(currentView)) tasks.push(loadCostReport());
  await Promise.all(tasks);
  updateExportLinks();
}

function runBackground(promise, message) {
  Promise.resolve(promise).catch((err) => toast(`${message}: ${err.message}`, "error"));
}

function ensureOptions() {
  if (optionsLoaded) return Promise.resolve(options);
  if (!optionsLoadPromise) optionsLoadPromise = loadOptions().finally(() => { optionsLoadPromise = null; });
  return optionsLoadPromise;
}

function ensureAssets() {
  if (assetsLoaded) return Promise.resolve(assets);
  if (!assetsLoadPromise) assetsLoadPromise = loadAssets().finally(() => { assetsLoadPromise = null; });
  return assetsLoadPromise;
}

function ensureVms() {
  if (vmsLoaded) return Promise.resolve(vms);
  if (!vmsLoadPromise) vmsLoadPromise = loadVms().finally(() => { vmsLoadPromise = null; });
  return vmsLoadPromise;
}

function ensureCostReport() {
  if (reportLoaded) return Promise.resolve(report);
  if (!reportLoadPromise) reportLoadPromise = loadCostReport().finally(() => { reportLoadPromise = null; });
  return reportLoadPromise;
}

async function loadOptions() {
  options = await api("/options");
  optionsLoaded = true;
  if (!$("yearInput").value) $("yearInput").value = options.current_year;
  renderOptions();
  if (report) renderCostReport();
  updateExportLinks();
  return options;
}

async function loadAssets() {
  const type = encodeURIComponent($("assetTypeFilter").value || "");
  const q = encodeURIComponent($("assetSearch").value || "");
  const data = await api(`/assets?asset_type=${type}&q=${q}&year=${selectedYear()}&include_vms=false`);
  assets = data.assets || [];
  assetsLoaded = true;
  selectedAssetIds = intersectSelection(selectedAssetIds, assets);
  renderFilterOptions();
  renderAssets();
  updateAssetSelectionUi();
  return assets;
}

async function loadVms() {
  const q = encodeURIComponent($("vmSearch").value || "");
  const data = await api(`/assets?asset_type=vm&q=${q}&year=${selectedYear()}`);
  vms = data.assets || [];
  enrichVmsWithCost();
  vmsLoaded = true;
  selectedVmIds = intersectSelection(selectedVmIds, vms);
  renderFilterOptions();
  renderVms();
  updateVmSelectionUi();
  return vms;
}

async function loadCostReport() {
  report = await api(`/cost-report?year=${selectedYear()}&_=${Date.now()}`);
  reportLoaded = true;
  enrichVmsWithCost();
  renderFilterOptions();
  renderCostReport();
  if (currentView === "virtuals") renderVms();
  return report;
}

function renderOptions() {
  const categories = options.categories || {};
  const departments = categories.departments || options.departments || [];
  const clusters = options.clusters || [];
  const storages = options.storages || [];
  const hosts = options.hosts || [];
  fillChoiceSelects("departments", departments, "未归属");
  fillChoiceSelects("clusters", clusters, "未选择");
  document.querySelectorAll('select[name="storage_asset_id"], [data-bulk-field="storage_asset_id"], [data-vm-bulk-field="storage_asset_id"]').forEach((select) => {
    const current = select.value;
    select.innerHTML = `<option value="">未选择</option>${storages.map((item) => `<option value="${item.id}">${esc(item.name)}</option>`).join("")}`;
    select.value = current;
  });
  const hostSelect = $("clusterForm").elements.host_asset_ids;
  if (hostSelect) {
    const selected = Array.from(hostSelect.selectedOptions || []).map((item) => item.value);
    hostSelect.innerHTML = hosts.map((item) => `<option value="${item.id}">${esc(item.name)}${item.management_ip ? ` / ${esc(item.management_ip)}` : ""}${item.cluster_name ? ` / ${esc(item.cluster_name)}` : ""}</option>`).join("");
    selected.forEach((id) => {
      const option = Array.from(hostSelect.options).find((item) => item.value === String(id));
      if (option) option.selected = true;
    });
  }
  renderCategoryLists();
  renderClusterConfig();
  renderDatastoreFormOptions();
  renderDatastoreConfig();
  renderFilterOptions();
}

function fillChoiceSelects(kind, rows, placeholder = "未选择") {
  document.querySelectorAll(`select[data-option-kind="${kind}"]`).forEach((select) => fillChoiceSelect(select, rows, placeholder));
}

function choiceRowsForKind(kind) {
  const categories = options.categories || {};
  if (kind === "departments") return categories.departments || options.departments || [];
  if (kind === "clusters") return options.clusters || [];
  return [];
}

function renderFilterOptions() {
  const categories = options.categories || {};
  const departments = categories.departments || options.departments || [];
  const clusters = options.clusters || [];
  fillSelectOptions("assetDepartmentFilter", "全部部门", departments.map((item) => item.name || item), [{ value: "__unassigned__", label: "未归属" }]);
  fillSelectOptions("vmDepartmentFilter", "全部部门", departments.map((item) => item.name || item), [{ value: "__unassigned__", label: "未归属" }]);
  fillSelectOptions("costDepartmentFilter", "全部部门", departments.map((item) => item.name || item), [{ value: "__unassigned__", label: "未归属" }]);
  fillSelectOptions("assetClusterFilter", "全部集群", clusters.map((item) => item.name || item), [{ value: "__empty__", label: "未配置集群" }]);
  fillSelectOptions("vmClusterFilter", "全部集群", uniqueValues([...clusters.map((item) => item.name || item), ...vms.map((item) => item.cluster_name)]), [{ value: "__empty__", label: "未配置集群" }]);
  fillSelectOptions("vmVcenterFilter", "全部 vCenter", uniqueValues([...cmdbVcenters.map((item) => item.name || item.host), ...vms.map((item) => item.vcenter_name)]), [{ value: "__empty__", label: "未配置 vCenter" }]);
  fillSelectOptions("vcheckVcenterFilter", "全部 vCenter", uniqueValues([...cmdbVcenters.map((item) => item.name || item.host), ...vcheckVms.map((item) => item.vcenter_name)]), [{ value: "__empty__", label: "未配置 vCenter" }]);
  fillSelectOptions("vcheckClusterFilter", "全部集群", uniqueValues([...clusters.map((item) => item.name || item), ...vcheckVms.map((item) => item.cluster_name)]), [{ value: "__empty__", label: "未配置集群" }]);
  fillSelectOptions("pulseGroupFilter", "全部分组", uniqueValues([...(categories.asset_groups || []).map((item) => item.name || item), ...pulseDevices.map((item) => item.asset_type_label || item.asset_type)]));
  fillSelectOptions("relationDatastoreTargetFilter", "全部资源", uniqueValues((options.datastores || []).map((item) => datastoreTargetLabel(item))).filter(Boolean));
  fillSelectOptions("pendingCostTypeFilter", "全部费用类型", uniqueValues((report?.unallocated_items || []).map((item) => item.cost_type)).filter(Boolean));
}

function fillSelectOptions(id, placeholder, values, extraOptions = []) {
  const select = $(id);
  if (!select) return;
  const current = select.value;
  const seen = new Set();
  const optionsHtml = [
    `<option value="">${esc(placeholder)}</option>`,
    ...extraOptions.map((item) => {
      seen.add(String(item.value));
      return `<option value="${esc(item.value)}">${esc(item.label)}</option>`;
    }),
    ...uniqueValues(values).filter((value) => !seen.has(String(value))).map((value) => `<option value="${esc(value)}">${esc(value)}</option>`),
  ].join("");
  select.innerHTML = optionsHtml;
  if (Array.from(select.options).some((item) => item.value === current)) select.value = current;
}

function uniqueValues(values) {
  const seen = new Set();
  const result = [];
  (values || []).forEach((value) => {
    const text = String(value || "").trim();
    if (!text) return;
    const key = text.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    result.push(text);
  });
  return result.sort((a, b) => a.localeCompare(b, "zh-Hans-CN", { numeric: true, sensitivity: "base" }));
}

function fillChoiceSelect(select, rows, placeholder = "未选择", selectedValue = select.value) {
  if (!select) return;
  const current = String(selectedValue ?? "").trim();
  const placeholderText = select.dataset.placeholder || placeholder;
  const clearOption = select.dataset.clearLabel ? `<option value="__clear__">${esc(select.dataset.clearLabel)}</option>` : "";
  const seen = new Set();
  const optionsHtml = (rows || []).map((item) => {
    const value = String(typeof item === "string" ? item : (item.name ?? item.value ?? "")).trim();
    if (!value || seen.has(value)) return "";
    seen.add(value);
    const label = String(typeof item === "string" ? item : (item.name ?? item.label ?? value)).trim();
    return `<option value="${esc(value)}">${esc(label)}</option>`;
  }).join("");
  select.innerHTML = `<option value="">${esc(placeholderText)}</option>${clearOption}${optionsHtml}`;
  if (current && !seen.has(current)) {
    select.insertAdjacentHTML("beforeend", `<option value="${esc(current)}">${esc(current)}（当前）</option>`);
  }
  select.value = current;
}

function renderDatastoreFormOptions(selectedKeys = null) {
  const form = $("datastoreForm");
  if (!form) return;
  const select = form.datastore_keys;
  const selectedValues = selectedKeys === null
    ? Array.from(select.selectedOptions || []).map((item) => item.value)
    : Array.isArray(selectedKeys)
    ? selectedKeys
    : (selectedKeys ? [selectedKeys] : []);
  const current = new Set(selectedValues.filter(Boolean).map((item) => String(item)));
  const candidates = datastoreCandidatesWithSaved();
  select.innerHTML = candidates.map((item) => {
    const key = datastoreKey(item.name, item.vcenter_name);
    return `<option value="${esc(key)}" data-name="${esc(item.name)}" data-vcenter="${esc(item.vcenter_name || "")}" data-cluster="${esc(item.cluster_name || "")}">${esc(datastoreScopedLabel(item))}</option>`;
  }).join("");
  Array.from(select.options).forEach((option) => { option.selected = current.has(option.value); });
  updateDatastoreTargetOptions();
  updateDatastoreSelectionMeta();
}

function datastoreCandidatesWithSaved() {
  const rows = new Map();
  (options.datastore_candidates || []).forEach((item) => rows.set(datastoreKey(item.name, item.vcenter_name), item));
  (options.datastores || []).forEach((item) => rows.set(datastoreKey(item.name, item.vcenter_name), item));
  return Array.from(rows.values()).sort((left, right) => datastoreScopedLabel(left).localeCompare(datastoreScopedLabel(right), "zh-CN"));
}

function updateDatastoreTargetOptions(selectedValue = "") {
  const form = $("datastoreForm");
  if (!form) return;
  const backend = form.storage_backend.value || "storage";
  const target = form.storage_target;
  const current = selectedValue || target.value;
  const label = $("datastoreTargetLabel");
  if (label && label.childNodes.length) label.childNodes[0].nodeValue = backend === "vsan" ? "对应 vSAN 集群" : "对应存储设备";
  if (backend === "vsan") {
    const clusters = (options.clusters || []).filter((item) => item.has_vsan);
    target.innerHTML = `<option value="">未选择</option>${clusters.map((item) => `<option value="${esc(item.name)}">${esc(item.name)}-vSAN</option>`).join("")}`;
    const option = form.datastore_keys.selectedOptions[0];
    const hintedCluster = option?.dataset?.cluster || "";
    target.value = current && clusters.some((item) => item.name === current) ? current : (clusters.some((item) => item.name === hintedCluster) ? hintedCluster : "");
    return;
  }
  const storages = options.storages || [];
  target.innerHTML = `<option value="">未选择</option>${storages.map((item) => `<option value="${item.id}">${esc(item.name)}</option>`).join("")}`;
  target.value = current && storages.some((item) => String(item.id) === String(current)) ? current : "";
}

function selectedDatastoreOptions() {
  const form = $("datastoreForm");
  if (!form) return [];
  return Array.from(form.datastore_keys.selectedOptions || []);
}

function updateDatastoreSelectionMeta() {
  const meta = $("datastoreSelectionMeta");
  if (!meta) return;
  const count = selectedDatastoreOptions().length;
  meta.textContent = count ? `已选 ${count} 个存储卷` : "已选 0 个存储卷";
}

function selectAllDatastoreOptions() {
  const form = $("datastoreForm");
  Array.from(form.datastore_keys.options || []).forEach((option) => { option.selected = true; });
  updateDatastoreTargetOptions();
  updateDatastoreSelectionMeta();
}

function clearDatastoreOptions() {
  const form = $("datastoreForm");
  Array.from(form.datastore_keys.options || []).forEach((option) => { option.selected = false; });
  updateDatastoreSelectionMeta();
}

function renderCategoryLists() {
  const categories = options.categories || {};
  Object.entries(CATEGORY_CONFIG).forEach(([type, config]) => {
    const target = $(config.target);
    if (!target) return;
    const rows = sortedCategoryRows(categories[type] || [], type);
    const validIds = new Set(rows.map((item) => Number(item.id)));
    const selection = new Set(Array.from(categorySelections[type] || []).filter((id) => validIds.has(Number(id))));
    categorySelections[type] = selection;
    const selectableRows = rows.filter((item) => !item.is_builtin);
    const selectedCount = selectableRows.filter((item) => selection.has(Number(item.id))).length;
    const sort = categorySort[type] || { key: "name", dir: "asc" };
    target.innerHTML = `
      <div class="category-list-head">
        <label><input type="checkbox" data-category-select-all="${type}" ${selectableRows.length && selectedCount === selectableRows.length ? "checked" : ""} ${selectableRows.length ? "" : "disabled"}> 全选</label>
        <button class="category-sort ${sort.key === "name" ? "active" : ""}" type="button" data-category-sort="${type}" data-sort-key="name">名称 ${sort.key === "name" ? (sort.dir === "asc" ? "↑" : "↓") : ""}</button>
        <span>${selectedCount ? `已选 ${selectedCount} 项` : `共 ${rows.length} 项`}</span>
        <button class="btn danger" type="button" data-category-delete-selected="${type}" ${selectedCount ? "" : "disabled"}>删除所选</button>
      </div>
      ${rows.map((item) => `
        <div class="category-item">
          <label class="category-line">
            <input class="category-check" type="checkbox" value="${item.id}" data-category-type="${type}" ${selection.has(Number(item.id)) ? "checked" : ""} ${item.is_builtin ? "disabled" : ""}>
            <span>
              <strong>${esc(item.name)}</strong>
              <small>${item.is_builtin ? "内置项" : "自定义项"}</small>
            </span>
          </label>
          <div class="row-actions">
            ${item.is_builtin ? "" : `<button class="btn" type="button" data-category-edit="${type}:${item.id}">编辑</button>
            <button class="btn danger" type="button" data-category-delete="${item.id}">删除</button>`}
          </div>
        </div>
      `).join("") || `<div class="empty-card">暂无${esc(config.title)}</div>`}
    `;
  });
}

function sortedCategoryRows(rows, type) {
  const sort = categorySort[type] || { key: "name", dir: "asc" };
  const dir = sort.dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => compareValues(String(a.name || ""), String(b.name || "")) * dir);
}

function handleCategoryListClick(event) {
  const sortButton = event.target.closest("[data-category-sort]");
  if (sortButton) {
    const type = sortButton.dataset.categorySort;
    const current = categorySort[type] || { key: "name", dir: "asc" };
    categorySort[type] = { key: "name", dir: current.dir === "asc" ? "desc" : "asc" };
    renderCategoryLists();
    return;
  }
  const editButton = event.target.closest("[data-category-edit]");
  if (editButton) {
    const [type, id] = String(editButton.dataset.categoryEdit || "").split(":");
    openCategoryModal(type, Number(id));
    return;
  }
  const deleteButton = event.target.closest("[data-category-delete]");
  if (deleteButton) {
    deleteCategory(Number(deleteButton.dataset.categoryDelete));
    return;
  }
  const bulkButton = event.target.closest("[data-category-delete-selected]");
  if (bulkButton) {
    deleteSelectedCategories(bulkButton.dataset.categoryDeleteSelected);
  }
}

function handleCategoryListChange(event) {
  const selectAll = event.target.closest("[data-category-select-all]");
  if (selectAll) {
    const type = selectAll.dataset.categorySelectAll;
    const selection = categorySelections[type] || new Set();
    (options.categories?.[type] || []).filter((item) => !item.is_builtin).forEach((item) => updateSet(selection, Number(item.id), selectAll.checked));
    categorySelections[type] = selection;
    renderCategoryLists();
    return;
  }
  const checkbox = event.target.closest(".category-check");
  if (!checkbox) return;
  const type = checkbox.dataset.categoryType;
  const selection = categorySelections[type] || new Set();
  updateSet(selection, Number(checkbox.value), checkbox.checked);
  categorySelections[type] = selection;
  renderCategoryLists();
}

function openCategoryModal(categoryType, id = null) {
  const form = $("categoryForm");
  form.reset();
  const config = CATEGORY_CONFIG[categoryType] || { title: "分类" };
  const item = id ? ((options.categories?.[categoryType] || []).find((row) => Number(row.id) === Number(id))) : null;
  form.category_type.value = categoryType;
  form.id.value = item ? item.id : "";
  form.name.value = item ? item.name : "";
  $("categoryModalTitle").textContent = `${item ? "编辑" : "新增"}${config.title}`;
  $("categoryModal").classList.remove("hidden");
  $("categoryModal").setAttribute("aria-hidden", "false");
  form.name.focus();
}

function closeCategoryModal() {
  $("categoryModal").classList.add("hidden");
  $("categoryModal").setAttribute("aria-hidden", "true");
}

async function saveCategory(event) {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target).entries());
  try {
    await api("/categories", { method: "POST", body: JSON.stringify(data) });
    toast("分类已保存");
    closeCategoryModal();
    await refreshChangedInventory({ reloadAssets: false, reloadVms: false, reloadReport: true, reloadOptions: true });
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteCategory(id) {
  if (!confirm("确认删除这个分类？")) return;
  try {
    await api(`/categories/${id}`, { method: "DELETE" });
    toast("分类已删除");
    Object.values(categorySelections).forEach((selection) => selection.delete(Number(id)));
    await refreshChangedInventory({ reloadAssets: false, reloadVms: false, reloadReport: true, reloadOptions: true });
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteSelectedCategories(type) {
  const ids = Array.from(categorySelections[type] || []);
  if (!ids.length) return toast("请先选择要删除的分类", "warn");
  const title = CATEGORY_CONFIG[type]?.title || "分类";
  if (!confirm(`确认删除选中的 ${ids.length} 项${title}？`)) return;
  try {
    const result = await api("/categories/bulk-delete", { method: "POST", body: JSON.stringify({ ids }) });
    toast(`已删除 ${result.deleted || 0} 项`);
    categorySelections[type] = new Set();
    await refreshChangedInventory({ reloadAssets: false, reloadVms: false, reloadReport: true, reloadOptions: true });
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderClusterConfig() {
  const rows = options.clusters || [];
  $("clusterChips").innerHTML = rows.map((item) => `
    <div class="config-item">
      <div>
        <strong>${esc(item.name)}</strong>
        <small>${item.has_vsan ? "vSAN 集群" : "无 vSAN"} / CPU ${num(item.cpu_weight)} / 内存 ${num(item.memory_weight)} / vSAN ${num(item.vsan_weight)} / 宿主机 ${num(item.host_count || 0)} 台</small>
      </div>
      <div class="row-actions">
        <button class="btn" type="button" onclick="editCluster(${item.id})">编辑</button>
        <button class="btn danger" type="button" onclick="deleteCluster(${item.id})">删除</button>
      </div>
    </div>
  `).join("") || `<div class="empty-card">暂无集群，请先新增。</div>`;
}

function renderDatastoreConfig() {
  const rows = options.datastores || [];
  $("datastoreChips").innerHTML = rows.map((item) => `
    <div class="config-item">
      <div>
        <strong>${esc(datastoreScopedLabel(item))}</strong>
        <small>${backendLabel(item.storage_backend)}${datastoreTargetLabel(item) ? ` / ${esc(datastoreTargetLabel(item))}` : ""}</small>
      </div>
      <div class="row-actions">
        <button class="btn" type="button" onclick="editDatastore(${item.id})">编辑</button>
        <button class="btn danger" type="button" onclick="deleteDatastore(${item.id})">删除</button>
      </div>
    </div>
  `).join("") || `<div class="empty-card">暂无 Datastore 映射，请先新增。</div>`;
}

function renderAssets() {
  if (!$("assetRows")) return;
  const rowsForView = assetRowsForView();
  const pageData = pageSlice(sortedRows(rowsForView, assetSort), assetPage, assetPageSize);
  assetPage = pageData.page;
  $("assetRows").innerHTML = pageData.rows.map((item) => {
    return `
      <tr class="${selectedAssetIds.has(Number(item.id)) ? "selected-row" : ""}">
        <td data-write-only class="${canWrite() ? "" : "hidden"}"><input class="asset-check" type="checkbox" value="${item.id}" ${selectedAssetIds.has(Number(item.id)) ? "checked" : ""}></td>
        <td>${typeBadge(item.asset_type, item.asset_type_label)}</td>
        <td><strong>${esc(item.name)}</strong><small>${esc(item.management_ip || "")}</small></td>
        <td>${esc(item.serial_number || "-")}</td>
        <td>${esc(item.model || "-")}</td>
        <td>${esc(item.management_ip || "-")}</td>
        <td>${esc(item.location || "-")}</td>
        <td>${esc(item.department || "未归属")}</td>
        <td>${clusterCell(item.cluster_name)}</td>
        <td>${money(item.annual_maintenance_cost || 0)}</td>
        <td data-write-only class="${canWrite() ? "" : "hidden"}"><div class="row-actions"><button class="btn" data-edit="${item.id}" type="button">编辑</button><button class="btn danger" data-delete="${item.id}" type="button">删除</button></div></td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="11">暂无资产</td></tr>`;
  updateCandidatePager("asset", pageData);
}

function renderVms() {
  if (!$("vmRows")) return;
  const rowsForView = vmRowsForView();
  const pageData = pageSlice(sortedRows(rowsForView, vmSort), vmPage, vmPageSize);
  vmPage = pageData.page;
  $("vmRows").innerHTML = pageData.rows.map((item) => `
    <tr class="${selectedVmIds.has(Number(item.id)) ? "selected-row" : ""}">
      <td data-write-only class="${canWrite() ? "" : "hidden"}"><input class="vm-check" type="checkbox" value="${item.id}" ${selectedVmIds.has(Number(item.id)) ? "checked" : ""}></td>
      <td><strong>${esc(item.name)}</strong><small>${esc(item.asset_code || item.source_ref || "")}</small></td>
      <td>${esc(item.management_ip || "-")}</td>
      <td>${esc(item.vcenter_name || "-")}</td>
      <td>${vmDiscoveryBadge(item)}</td>
      <td>${clusterCell(item.cluster_name)}</td>
      <td>${esc(datastoreDisplay(item.datastore_name) || storageLabel(item.storage_asset_id) || backendLabel(item.storage_backend))}</td>
      <td>${resourceSummary(item)}</td>
      <td>${vmCostButton(item)}</td>
      <td>${esc(item.department || "未归属")}<small>${vmShareSummary(item)}</small></td>
      <td data-write-only class="${canWrite() ? "" : "hidden"}"><div class="row-actions">${vmShareButton(item)}<button class="btn" data-edit="${item.id}" type="button">编辑</button><button class="btn danger" data-delete="${item.id}" type="button">删除</button></div></td>
    </tr>
  `).join("") || `<tr><td colspan="11">暂无虚拟机</td></tr>`;
  updateCandidatePager("vm", pageData);
}

function assetRowsForView() {
  return assets.filter((item) => {
    if (!matchesTextFilter(item.department, $("assetDepartmentFilter")?.value, "未归属")) return false;
    if (!matchesTextFilter(item.cluster_name, $("assetClusterFilter")?.value, "未配置集群")) return false;
    const costFilter = $("assetCostFilter")?.value || "";
    if (costFilter === "with" && Number(item.annual_maintenance_cost || 0) <= 0) return false;
    if (costFilter === "without" && Number(item.annual_maintenance_cost || 0) > 0) return false;
    const quality = $("assetQualityFilter")?.value || "";
    if (quality === "missing_sn" && String(item.serial_number || "").trim()) return false;
    if (quality === "missing_ip" && String(item.management_ip || "").trim()) return false;
    if (quality === "missing_department" && String(item.department || "").trim()) return false;
    if (quality === "missing_cluster" && String(item.cluster_name || "").trim()) return false;
    return true;
  });
}

function vmRowsForView() {
  return vms.filter((item) => {
    if (!matchesTextFilter(item.vcenter_name, $("vmVcenterFilter")?.value, "未配置 vCenter")) return false;
    if (!matchesTextFilter(item.cluster_name, $("vmClusterFilter")?.value, "未配置集群")) return false;
    if (!matchesTextFilter(item.department, $("vmDepartmentFilter")?.value, "未归属")) return false;
    const discovery = $("vmDiscoveryFilter")?.value || "";
    if (discovery && vmDiscoveryStatus(item) !== discovery) return false;
    const costFilter = $("vmCostFilter")?.value || "";
    const cost = Number(item.vm_maintenance_cost || 0);
    if (costFilter === "with" && cost <= 0) return false;
    if (costFilter === "without" && cost > 0) return false;
    if (costFilter === "shared_unconfigured" && (!isSharedVmDepartment(item.department) || (item.cost_shares || []).length)) return false;
    return true;
  });
}

function matchesTextFilter(value, filter, emptyLabel = "") {
  if (!filter) return true;
  const text = String(value || "").trim();
  if (filter === "__empty__" || filter === "__unassigned__") return !text || (emptyLabel && text === emptyLabel);
  return text.toLowerCase() === String(filter).trim().toLowerCase();
}

function vmDiscoveryStatus(item) {
  const status = item.discovery_status || (item.source_system === "cmdb-vcenter" ? "unknown" : "");
  if (status === "missing" || status === "seen") return status;
  if (item.source_system === "cmdb-vcenter") return "unknown";
  return "manual";
}

function enrichVmsWithCost() {
  if (!report?.assets) return;
  const costById = new Map((report.assets || []).map((item) => [Number(item.id), item]));
  const applyCost = (item) => item.asset_type === "vm" || costById.has(Number(item.id))
    ? { ...item, cost_detail: costById.get(Number(item.id)) || null, vm_maintenance_cost: Number(costById.get(Number(item.id))?.total_cost || 0) }
    : item;
  vms = vms.map(applyCost);
  assets = assets.map(applyCost);
}

function handleSortClick(event, kind) {
  const header = event.target.closest("[data-sort]");
  if (!header) return;
  const state = kind === "vm" ? vmSort : assetSort;
  const next = state.key === header.dataset.sort && state.dir === "asc" ? "desc" : "asc";
  state.key = header.dataset.sort;
  state.dir = next;
  if (kind === "vm") {
    vmPage = 1;
    renderVms();
    updateVmSelectionUi();
  } else {
    assetPage = 1;
    renderAssets();
    updateAssetSelectionUi();
  }
}

function sortedRows(rows, state) {
  const key = state?.key || "";
  if (!key) return [...rows];
  const dir = state.dir === "desc" ? -1 : 1;
  return [...rows].sort((a, b) => compareValues(sortValue(a, key), sortValue(b, key)) * dir);
}

function sortValue(item, key) {
  if (key === "resource") return Number(item.vcpu || 0) * 1000000 + Number(item.memory_gb || 0) * 1000 + Number(totalDisk(item) || 0);
  return item[key] ?? "";
}

function compareValues(a, b) {
  const aNum = Number(a);
  const bNum = Number(b);
  if (String(a).trim() !== "" && String(b).trim() !== "" && !Number.isNaN(aNum) && !Number.isNaN(bNum)) return aNum - bNum;
  return String(a || "").localeCompare(String(b || ""), "zh-Hans-CN", { numeric: true, sensitivity: "base" });
}

function isSharedVmDepartment(department) {
  return String(department || "").replace(/\s+/g, "").toLowerCase() === SHARED_VM_DEPARTMENT.toLowerCase();
}

function vmShareButton(item) {
  if (!isSharedVmDepartment(item.department)) return "";
  const label = (item.cost_shares || []).length ? "分摊" : "配置分摊";
  return `<button class="btn" data-share="${item.id}" type="button">${label}</button>`;
}

function vmCostButton(item) {
  const amount = Number(item.vm_maintenance_cost || 0);
  const disabled = !item.cost_detail && amount <= 0;
  return `<button class="cost-detail-button" data-cost-detail="${item.id}" type="button" ${disabled ? "disabled" : ""}>${money(amount)}</button>`;
}

function vmDiscoveryBadge(item) {
  const status = item.discovery_status || (item.source_system === "cmdb-vcenter" ? "unknown" : "");
  if (status === "missing") {
    return `<span class="badge danger">vCenter 未发现</span><small>${esc(item.discovery_last_seen_at || "最近未发现")}</small>`;
  }
  if (status === "seen") {
    const power = item.discovery_power_state ? ` / ${item.discovery_power_state}` : "";
    return `<span class="badge ok">已发现</span><small>${esc((item.discovery_host_name || "-") + power)}</small>`;
  }
  if (item.source_system === "cmdb-vcenter") return `<span class="badge warn">未检查</span>`;
  return `<span class="badge">手工维护</span>`;
}

function vmShareSummary(item) {
  const shares = item.cost_shares || [];
  if (!isSharedVmDepartment(item.department)) return esc(item.business_system || "-");
  if (!shares.length) return "公共 / 未配置分摊";
  return shares.map((row) => `${esc(row.department)} ${num(row.ratio_percent)}%`).join(" / ");
}

function clusterAllocationList(items) {
  const rows = Array.isArray(items) ? items : [];
  if (!rows.length) return `<span class="muted">暂无分配</span>`;
  return `<div class="allocation-list">${rows.map((item) => `
    <span class="allocation-chip"><strong>${esc(item.cluster_name || "未配置集群")}</strong>${num(item.allocated_gb)} GB</span>
  `).join("")}</div>`;
}

function renderCostReport() {
  if (!report) return;
  const counts = report.counts || {};
  $("mPhysical").textContent = counts.physical || 0;
  $("mHost").textContent = counts.host || 0;
  $("mStorage").textContent = counts.storage || 0;
  $("mVm").textContent = counts.vm || 0;
  $("mNas").textContent = counts.nas || 0;
  $("mPool").textContent = money(report.totals.physical_pool_cost);
  if ($("poolLedger")) $("poolLedger").textContent = money(report.totals.ledger_maintenance_cost ?? report.totals.physical_pool_cost);
  $("poolSource").textContent = money(report.totals.source_maintenance_cost ?? report.totals.physical_pool_cost);
  $("poolPhysical").textContent = money(report.totals.physical_direct_cost);
  $("poolHostDirect").textContent = money(report.totals.host_direct_cost);
  $("poolHostUnassigned").textContent = money(report.totals.host_unassigned_cost);
  $("poolStorageDirect").textContent = money(report.totals.dedicated_storage_direct_cost);
  $("poolCluster").textContent = money(report.totals.cluster_host_cost);
  $("poolStorage").textContent = money(report.totals.storage_cost);
  if ($("poolVirtualDirect")) $("poolVirtualDirect").textContent = money(report.totals.virtual_direct_maintenance_cost);
  $("poolAllocated").textContent = money(report.totals.allocated_cost);
  $("poolUnallocated").textContent = money(report.totals.unallocated_cost);
  if ($("poolUnallocatedHint")) {
    const pendingCount = (report.unallocated_items || []).length;
    $("poolUnallocatedHint").textContent = pendingCount ? `${pendingCount} 项待处理，已归入未归属` : "无待处理费用";
  }
  $("overviewDepartmentRows").innerHTML = (report.departments || []).slice(0, 10).map((row) => `
    <tr>
      <td>${esc(row.department)}</td>
      <td>${money(row.physical_cost)}</td>
      <td>${money(row.host_cost)}</td>
      <td>${money(row.dedicated_storage_cost)}</td>
      <td>${money(row.vm_cost)}</td>
      <td>${money(row.storage_cost)}</td>
      <td><strong>${money(row.total_cost)}</strong></td>
    </tr>
  `).join("") || `<tr><td colspan="7">暂无费用</td></tr>`;
  $("clusterRelationRows").innerHTML = (report.clusters || []).map((row) => `
    <tr class="${row.is_mixed_storage ? "mixed-row" : ""}">
      <td>${esc(row.cluster_name)}<small>${storageModeBadge(row.storage_mode)}</small></td>
      <td>${row.has_vsan ? "是" : "否"}</td>
      <td>${money(row.host_cost)}</td>
      <td>${num(row.cpu_denominator)}<small>权重 ${num(row.cpu_weight)}</small></td>
      <td>${num(row.memory_denominator)} GB<small>权重 ${num(row.memory_weight)}</small></td>
      <td>${num(row.vsan_denominator)} GB<small>权重 ${num(row.vsan_weight)}</small></td>
    </tr>
  `).join("") || `<tr><td colspan="6">暂无集群关系</td></tr>`;
  $("storageRelationRows").innerHTML = (report.storages || []).map((row) => `
    <tr>
      <td>${esc(row.storage_name)}</td>
      <td>${money(row.storage_cost)}</td>
      <td>${clusterAllocationList(row.cluster_allocations)}</td>
      <td>${num(row.allocated_gb)} GB</td>
    </tr>
  `).join("") || `<tr><td colspan="4">暂无公共资源关系</td></tr>`;
  $("datastoreRelationRows").innerHTML = datastoreRowsForView().map((row) => `
    <tr>
      <td><strong>${esc(datastoreScopedLabel(row))}</strong></td>
      <td>${backendLabel(row.storage_backend)}</td>
      <td>${esc(datastoreTargetLabel(row) || "-")}</td>
    </tr>
  `).join("") || `<tr><td colspan="3">暂无 Datastore 映射，请在基础配置中维护。</td></tr>`;
  const costRows = costDepartmentRowsForView();
  const departmentRows = costRows.map((row) => `
    <tr>
      <td>${esc(row.department)}</td>
      <td>${money(row.physical_cost)}</td>
      <td>${money(row.host_cost)}</td>
      <td>${money(row.dedicated_storage_cost)}</td>
      <td>${money(row.vm_cost)}</td>
      <td>${money(row.storage_cost)}</td>
      <td><strong>${money(row.total_cost)}</strong></td>
    </tr>
  `).join("");
  const totals = departmentCostTotals(costRows);
  const totalRow = `
    <tr class="total-row">
      <td>合计</td>
      <td>${money(totals.physical_cost)}</td>
      <td>${money(totals.host_cost)}</td>
      <td>${money(totals.dedicated_storage_cost)}</td>
      <td>${money(totals.vm_cost)}</td>
      <td>${money(totals.storage_cost)}</td>
      <td><strong>${money(totals.total_cost)}</strong></td>
    </tr>
  `;
  $("assetCostRows").innerHTML = `${departmentRows || `<tr><td colspan="7">暂无费用明细</td></tr>`}${totalRow}`;
  $("unallocatedCostRows").innerHTML = pendingCostRowsForView().map((row) => `
    <tr>
      <td><strong>${esc(sourceTypeLabel(row.source_type))}</strong><small>${esc(row.source_name || "-")}</small></td>
      <td>${esc(row.cost_type || "-")}</td>
      <td>${money(row.amount)}</td>
      <td>${esc(row.reason || "-")}</td>
      <td>${esc(row.action || "-")}</td>
    </tr>
  `).join("") || `<tr><td colspan="5">暂无待处理费用</td></tr>`;
  renderFilterOptions();
}

function datastoreRowsForView() {
  return (options.datastores || []).filter((item) => {
    const backend = $("relationDatastoreBackendFilter")?.value || "";
    if (backend && item.storage_backend !== backend) return false;
    const target = $("relationDatastoreTargetFilter")?.value || "";
    if (target && datastoreTargetLabel(item) !== target) return false;
    return true;
  });
}

function costDepartmentRowsForView() {
  return (report?.departments || []).filter((row) => {
    if (!matchesTextFilter(row.department, $("costDepartmentFilter")?.value, "未归属")) return false;
    const amountFilter = $("costAmountFilter")?.value || "";
    const column = $("costColumnFilter")?.value || "total_cost";
    if (amountFilter === "nonzero" && Number(row[column] || 0) <= 0) return false;
    if (amountFilter === "unassigned" && row.department !== "未归属") return false;
    return true;
  });
}

function pendingCostRowsForView() {
  return (report?.unallocated_items || []).filter((row) => {
    const source = $("pendingSourceFilter")?.value || "";
    if (source && row.source_type !== source) return false;
    const costType = $("pendingCostTypeFilter")?.value || "";
    if (costType && row.cost_type !== costType) return false;
    return true;
  });
}

function departmentCostTotals(rows) {
  return rows.reduce((total, row) => {
    total.physical_cost += Number(row.physical_cost || 0);
    total.host_cost += Number(row.host_cost || 0);
    total.dedicated_storage_cost += Number(row.dedicated_storage_cost || 0);
    total.vm_cost += Number(row.vm_cost || 0);
    total.storage_cost += Number(row.storage_cost || 0);
    total.total_cost += Number(row.total_cost || 0);
    return total;
  }, { physical_cost: 0, host_cost: 0, dedicated_storage_cost: 0, vm_cost: 0, storage_cost: 0, total_cost: 0 });
}

function sourceTypeLabel(type) {
  if (type === "cluster") return "集群";
  if (type === "storage") return "存储";
  return type || "-";
}

function openAssetModal(asset = null) {
  const form = $("assetForm");
  editingAssetSnapshot = asset ? { ...asset, disks: asset.disks || [] } : null;
  form.reset();
  form.elements.id.value = asset ? asset.id : "";
  $("assetModalTitle").textContent = asset ? "编辑资产" : "新建资产";
  if (asset) {
    Object.entries(asset).forEach(([key, value]) => {
      if (form[key] && key !== "id") {
        if (form[key].tagName === "SELECT" && form[key].dataset.optionKind) {
          const kind = form[key].dataset.optionKind;
          fillChoiceSelect(form[key], choiceRowsForKind(kind), kind === "departments" ? "未归属" : "未选择", value ?? "");
        }
        form[key].value = value ?? "";
      }
    });
    form.elements.id.value = asset.id;
    form.annual_maintenance_cost.value = asset.annual_maintenance_cost || "";
  }
  updateAssetFormVisibility();
  $("assetModal").classList.remove("hidden");
  $("assetModal").setAttribute("aria-hidden", "false");
}

function closeAssetModal() {
  $("assetModal").classList.add("hidden");
  $("assetModal").setAttribute("aria-hidden", "true");
  editingAssetSnapshot = null;
}

function updateAssetFormVisibility() {
  return;
}

function collectDisks() {
  return editingAssetSnapshot?.disks || [];
}

function preserveHiddenAssetFields(data) {
  const source = editingAssetSnapshot || {};
  [
    "asset_code",
    "owner",
    "business_system",
    "storage_asset_id",
    "storage_backend",
    "datastore_name",
    "vcenter_name",
    "vcpu",
    "memory_gb",
    "disk_gb",
    "allocated_gb",
    "nas_path",
    "notes",
    "source_system",
    "source_ref",
    "cost_shares",
  ].forEach((key) => {
    if (!(key in data) && source[key] !== undefined) data[key] = source[key];
  });
  if (!data.storage_backend) data.storage_backend = source.storage_backend || "storage";
  data.maintenance_year = selectedYear();
  return data;
}

async function saveAsset(event) {
  event.preventDefault();
  const form = $("assetForm");
  const data = Object.fromEntries(new FormData(form).entries());
  preserveHiddenAssetFields(data);
  data.disks = data.asset_type === "vm" ? collectDisks() : [];
  const id = data.id;
  delete data.id;
  try {
    await api(id ? `/assets/${id}` : "/assets", { method: id ? "PATCH" : "POST", body: JSON.stringify(data) });
    toast("资产已保存");
    closeAssetModal();
    await loadOptions();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

function openCostShareModal(asset) {
  if (!isSharedVmDepartment(asset.department)) {
    toast("只有部门为公共的虚拟机需要配置成本分摊", "warn");
    return;
  }
  editingShareAsset = asset;
  const form = $("costShareForm");
  form.reset();
  form.asset_id.value = asset.id;
  $("costShareTitle").textContent = `VM 成本分摊 - ${asset.name}`;
  renderCostShareRows(asset.cost_shares || []);
  $("costShareModal").classList.remove("hidden");
  $("costShareModal").setAttribute("aria-hidden", "false");
}

function closeCostShareModal() {
  $("costShareModal").classList.add("hidden");
  $("costShareModal").setAttribute("aria-hidden", "true");
  editingShareAsset = null;
}

function renderCostShareRows(rows) {
  $("costShareRows").innerHTML = "";
  if (rows.length) rows.forEach((row) => addCostShareRow(row));
  else addCostShareRow();
  updateCostShareTotal();
}

function addCostShareRow(row = {}) {
  $("costShareRows").insertAdjacentHTML("beforeend", `
    <div class="share-row">
      <select class="share-department" data-option-kind="departments"><option value="">分摊部门</option></select>
      <input class="share-ratio" type="number" min="0" max="100" step="0.01" placeholder="占比 %" value="${row.ratio_percent ?? ""}">
      <button class="btn danger" type="button" data-remove-share-row>删除</button>
    </div>
  `);
  const select = $("costShareRows").lastElementChild?.querySelector(".share-department");
  fillChoiceSelect(select, shareTargetDepartmentRows(), "分摊部门", row.department || "");
  updateCostShareTotal();
}

function shareTargetDepartmentRows() {
  return choiceRowsForKind("departments").filter((item) => !isSharedVmDepartment(item.name ?? item));
}

function handleCostShareRowAction(event) {
  const remove = event.target.closest("[data-remove-share-row]");
  if (!remove) return;
  remove.closest(".share-row")?.remove();
  if (!$("costShareRows").querySelector(".share-row")) addCostShareRow();
  updateCostShareTotal();
}

function collectCostShares() {
  return Array.from($("costShareRows").querySelectorAll(".share-row"))
    .map((row) => ({
      department: row.querySelector(".share-department").value.trim(),
      ratio_percent: Number(row.querySelector(".share-ratio").value || 0),
    }))
    .filter((row) => row.department && row.ratio_percent > 0);
}

function sumCostShares(rows = collectCostShares()) {
  return rows.reduce((sum, row) => sum + Number(row.ratio_percent || 0), 0);
}

function updateCostShareTotal() {
  const total = sumCostShares();
  const target = $("costShareTotal");
  target.textContent = `合计 ${num(total)}%`;
  target.classList.toggle("warn-text", Math.abs(total - 100) > 0.01 && total > 0);
}

async function saveCostShares(event) {
  event.preventDefault();
  const form = $("costShareForm");
  const assetId = Number(form.asset_id.value || 0);
  const rows = collectCostShares();
  const total = sumCostShares(rows);
  if (rows.length && Math.abs(total - 100) > 0.01) return toast("分摊比例合计必须为 100%", "warn");
  try {
    const result = await api(`/assets/${assetId}/cost-shares`, { method: "PATCH", body: JSON.stringify({ cost_shares: rows }) });
    const updater = (item) => Number(item.id) === assetId ? { ...item, cost_shares: result.cost_shares || [] } : item;
    vms = vms.map(updater);
    assets = assets.map(updater);
    closeCostShareModal();
    toast("VM 成本分摊已保存");
    renderVms();
    updateVmSelectionUi();
    await loadCostReport();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleAssetAction(event) {
  const costDetail = event.target.closest("[data-cost-detail]");
  const share = event.target.closest("[data-share]");
  const edit = event.target.closest("[data-edit]");
  const del = event.target.closest("[data-delete]");
  if (costDetail) {
    const id = Number(costDetail.dataset.costDetail);
    const asset = vms.find((item) => Number(item.id) === id) || assets.find((item) => Number(item.id) === id);
    if (asset) openVmCostModal(asset);
    return;
  }
  if (share) {
    const id = Number(share.dataset.share);
    const asset = vms.find((item) => Number(item.id) === id) || assets.find((item) => Number(item.id) === id);
    if (asset) openCostShareModal(asset);
    return;
  }
  if (edit) {
    const id = Number(edit.dataset.edit);
    const asset = assets.find((item) => Number(item.id) === id) || vms.find((item) => Number(item.id) === id);
    if (asset) openAssetModal(asset);
  }
  if (del) {
    const id = Number(del.dataset.delete);
    const asset = assets.find((item) => Number(item.id) === id) || vms.find((item) => Number(item.id) === id);
    if (!asset || !confirm(`删除资产 ${asset.name}？`)) return;
    try {
      await api(`/assets/${asset.id}`, { method: "DELETE" });
      selectedAssetIds.delete(id);
      selectedVmIds.delete(id);
      toast("资产已删除");
      await refreshAll();
    } catch (err) {
      toast(err.message, "error");
    }
  }
}

function openVmCostModal(asset) {
  const detail = asset.cost_detail || (report?.assets || []).find((item) => Number(item.id) === Number(asset.id)) || {};
  const cpu = Number(detail.cpu_cost || 0);
  const memory = Number(detail.memory_cost || 0);
  const vsan = Number(detail.vsan_cost || 0);
  const externalStorage = Number(detail.external_storage_cost || 0);
  const storage = Number(detail.storage_cost || vsan + externalStorage || 0);
  const total = Number(detail.total_cost || asset.vm_maintenance_cost || 0);
  $("vmCostTitle").textContent = `VM 维保费用明细 - ${asset.name}`;
  const shareText = isSharedVmDepartment(asset.department)
    ? ((asset.cost_shares || []).length ? "公共分摊" : "未配置分摊")
    : `部门：${asset.department || "未归属"}`;
  $("vmCostHint").textContent = shareText;
  const rows = [
    ["CPU", cpu, `${asset.cluster_name || "-"} 集群 CPU 权重分摊`],
    ["内存", memory, `${asset.cluster_name || "-"} 集群内存权重分摊`],
    ["vSAN 存储", vsan, "使用 vSAN Datastore 时按 vSAN 实际分配量分摊"],
    ["专业存储", externalStorage, "使用专业存储 Datastore 时按对应存储实际分配量分摊"],
    ["存储合计", storage, "vSAN 存储 + 专业存储"],
    ["合计", total, "CPU + 内存 + 存储"],
  ];
  $("vmCostRows").innerHTML = rows.map(([label, amount, note], index) => `
    <tr class="${index === rows.length - 1 ? "total-row" : ""}">
      <td>${esc(label)}</td>
      <td>${money(amount)}</td>
      <td>${esc(note)}</td>
    </tr>
  `).join("");
  $("vmCostModal").classList.remove("hidden");
  $("vmCostModal").setAttribute("aria-hidden", "false");
}

function closeVmCostModal() {
  $("vmCostModal").classList.add("hidden");
  $("vmCostModal").setAttribute("aria-hidden", "true");
}

function handleAssetSelection(event) {
  const box = event.target.closest(".asset-check");
  if (!box) return;
  updateSet(selectedAssetIds, Number(box.value), box.checked);
  updateAssetSelectionUi();
  renderAssets();
}

function handleVmSelection(event) {
  const box = event.target.closest(".vm-check");
  if (!box) return;
  updateSet(selectedVmIds, Number(box.value), box.checked);
  updateVmSelectionUi();
  renderVms();
}

function toggleAssetPageSelection(event) {
  pageSlice(sortedRows(assetRowsForView(), assetSort), assetPage, assetPageSize).rows.forEach((item) => updateSet(selectedAssetIds, Number(item.id), event.target.checked));
  renderAssets();
  updateAssetSelectionUi();
}

function toggleVmPageSelection(event) {
  pageSlice(sortedRows(vmRowsForView(), vmSort), vmPage, vmPageSize).rows.forEach((item) => updateSet(selectedVmIds, Number(item.id), event.target.checked));
  renderVms();
  updateVmSelectionUi();
}

function selectAssetRows(ids) {
  ids.forEach((id) => selectedAssetIds.add(Number(id)));
  renderAssets();
  updateAssetSelectionUi();
}

function selectVmRows(ids) {
  ids.forEach((id) => selectedVmIds.add(Number(id)));
  renderVms();
  updateVmSelectionUi();
}

function downloadAssetRows(scope) {
  const rows = scope === "selected"
    ? assets.filter((item) => selectedAssetIds.has(Number(item.id)))
    : sortedRows(assetRowsForView(), assetSort);
  if (!rows.length) return toast(scope === "selected" ? "请先选择要下载的资产" : "当前没有资产可下载", "warn");
  const params = new URLSearchParams({ year: String(selectedYear()) });
  params.set("include_vms", "false");
  const assetType = $("assetTypeFilter").value || "";
  const q = $("assetSearch").value || "";
  if (scope === "selected" || hasAssetUiFilters()) params.set("ids", rows.map((item) => item.id).join(","));
  else {
    if (assetType) params.set("asset_type", assetType);
    if (q) params.set("q", q);
  }
  window.location.href = apiUrl(`/export/assets?${params.toString()}`);
}

function downloadVmRows(scope) {
  const rows = scope === "selected"
    ? vms.filter((item) => selectedVmIds.has(Number(item.id)))
    : sortedRows(vmRowsForView(), vmSort);
  if (!rows.length) return toast(scope === "selected" ? "请先选择要下载的虚拟机" : "当前没有虚拟机可下载", "warn");
  const params = new URLSearchParams({ year: String(selectedYear()), asset_type: "vm" });
  if (scope === "selected" || hasVmUiFilters()) params.set("ids", rows.map((item) => item.id).join(","));
  else if ($("vmSearch").value) params.set("q", $("vmSearch").value);
  window.location.href = apiUrl(`/export/assets?${params.toString()}`);
}

function updateAssetSelectionUi() {
  $("assetSelectedCount").textContent = selectedAssetIds.size;
  $("assetBulkBar").classList.toggle("hidden", !canWrite() || selectedAssetIds.size === 0);
  $("deleteSelectedAssetsBtn").classList.toggle("hidden", !canWrite() || selectedAssetIds.size === 0);
  const visibleRows = pageSlice(sortedRows(assetRowsForView(), assetSort), assetPage, assetPageSize).rows;
  $("assetSelectPage").checked = visibleRows.length > 0 && visibleRows.every((item) => selectedAssetIds.has(Number(item.id)));
}

function updateVmSelectionUi() {
  $("vmSelectedCount").textContent = selectedVmIds.size;
  $("vmBulkBar").classList.toggle("hidden", !canWrite() || selectedVmIds.size === 0);
  $("deleteSelectedVmsBtn").classList.toggle("hidden", !canWrite() || selectedVmIds.size === 0);
  const visibleRows = pageSlice(sortedRows(vmRowsForView(), vmSort), vmPage, vmPageSize).rows;
  $("vmSelectPage").checked = visibleRows.length > 0 && visibleRows.every((item) => selectedVmIds.has(Number(item.id)));
}

function hasAssetUiFilters() {
  return ["assetDepartmentFilter", "assetClusterFilter", "assetCostFilter", "assetQualityFilter"].some((id) => $(id)?.value);
}

function hasVmUiFilters() {
  return ["vmVcenterFilter", "vmClusterFilter", "vmDepartmentFilter", "vmDiscoveryFilter", "vmCostFilter"].some((id) => $(id)?.value);
}

async function applyBulkUpdate(kind) {
  const ids = kind === "vm" ? Array.from(selectedVmIds) : Array.from(selectedAssetIds);
  const fields = collectBulkFields(kind);
  if (!ids.length) return toast("请先选择资产", "warn");
  if (!Object.keys(fields).length) return toast("请选择要批量配置的字段", "warn");
  try {
    const result = await api("/assets/bulk-update", { method: "POST", body: JSON.stringify({ ids, fields, year: selectedYear() }) });
    toast(`批量配置完成：${result.updated || 0} 项`);
    if (kind === "vm") selectedVmIds.clear();
    else selectedAssetIds.clear();
    resetBulkFields(kind);
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteSelectedAssets(kind) {
  const ids = kind === "vm" ? Array.from(selectedVmIds) : Array.from(selectedAssetIds);
  if (!ids.length) return toast("请先选择要删除的资产", "warn");
  const label = kind === "vm" ? "虚拟机" : "资产";
  if (!confirm(`确认删除选中的 ${ids.length} 项${label}？`)) return;
  try {
    const result = await api("/assets/bulk-delete", { method: "POST", body: JSON.stringify({ ids }) });
    toast(`已删除 ${result.deleted || 0} 项`);
    if (kind === "vm") selectedVmIds.clear();
    else selectedAssetIds.clear();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

function collectBulkFields(kind) {
  const fieldAttr = kind === "vm" ? "data-vm-bulk-field" : "data-bulk-field";
  const fields = {};
  document.querySelectorAll(`[${fieldAttr}]`).forEach((field) => {
    const key = field.getAttribute(fieldAttr);
    const value = String(field.value ?? "").trim();
    if (!key || value === "") return;
    fields[key] = value === "__clear__" ? "" : value;
  });
  return fields;
}

function resetBulkFields(kind) {
  const fieldAttr = kind === "vm" ? "data-vm-bulk-field" : "data-bulk-field";
  document.querySelectorAll(`[${fieldAttr}]`).forEach((field) => { field.value = ""; });
}

async function saveCluster(event) {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target).entries());
  data.has_vsan = event.target.has_vsan.checked;
  data.host_asset_ids = Array.from(event.target.host_asset_ids.selectedOptions).map((item) => Number(item.value));
  try {
    await api("/clusters", { method: "POST", body: JSON.stringify(data) });
    toast("集群已保存");
    resetClusterForm();
    await loadOptions();
    await loadCostReport();
    await loadAssets();
  } catch (err) {
    toast(err.message, "error");
  }
}

function resetClusterForm() {
  const form = $("clusterForm");
  form.reset();
  form.elements.id.value = "";
  form.cpu_weight.value = 40;
  form.memory_weight.value = 60;
  form.vsan_weight.value = 0;
  Array.from(form.host_asset_ids.options).forEach((item) => { item.selected = false; });
}

function editCluster(id) {
  const item = (options.clusters || []).find((row) => Number(row.id) === Number(id));
  if (!item) return;
  const form = $("clusterForm");
  form.elements.id.value = item.id;
  form.name.value = item.name || "";
  form.has_vsan.checked = Boolean(item.has_vsan);
  form.cpu_weight.value = item.cpu_weight ?? 40;
  form.memory_weight.value = item.memory_weight ?? 60;
  form.vsan_weight.value = item.vsan_weight ?? 0;
  const ids = new Set((item.host_asset_ids || []).map((value) => String(value)));
  Array.from(form.host_asset_ids.options).forEach((option) => { option.selected = ids.has(option.value); });
  form.name.focus();
}

async function deleteCluster(id) {
  const item = (options.clusters || []).find((row) => Number(row.id) === Number(id));
  if (!item || !confirm(`删除集群 ${item.name}？关联宿主机会自动解除集群。`)) return;
  try {
    await api(`/clusters/${id}`, { method: "DELETE" });
    toast("集群已删除");
    resetClusterForm();
    await loadOptions();
    await refreshAll();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function saveDatastore(event) {
  event.preventDefault();
  const form = event.target;
  const data = {
    storage_backend: form.storage_backend.value || "storage",
  };
  const targetValue = form.storage_target.value || "";
  const selected = selectedDatastoreOptions();
  data.datastores = selected.map((option) => {
    const parsed = parseDatastoreKey(option.value);
    return {
      name: option.dataset?.name || parsed.name,
      vcenter_name: option.dataset?.vcenter || parsed.vcenter_name || "",
    };
  }).filter((item) => item.name);
  if (!data.datastores.length) {
    toast("请选择至少一个 Datastore 存储卷", "error");
    return;
  }
  if (data.storage_backend === "vsan") {
    data.cluster_name = targetValue;
    data.storage_asset_id = "";
    if (!data.cluster_name) {
      toast("请选择 vSAN 集群", "error");
      return;
    }
  } else {
    data.storage_asset_id = targetValue;
    data.cluster_name = "";
    if (!data.storage_asset_id) {
      toast("请选择对应存储设备", "error");
      return;
    }
  }
  try {
    const result = await api("/datastores", { method: "POST", body: JSON.stringify(data) });
    const count = (result.datastores || []).length || data.datastores.length;
    toast(`Datastore 映射已保存：${count} 个`);
    resetDatastoreForm();
    await loadOptions();
    await loadCostReport();
  } catch (err) {
    toast(err.message, "error");
  }
}

function resetDatastoreForm() {
  const form = $("datastoreForm");
  form.reset();
  form.elements.id.value = "";
  renderDatastoreFormOptions();
  updateDatastoreTargetOptions();
  updateDatastoreSelectionMeta();
}

function editDatastore(id) {
  const item = (options.datastores || []).find((row) => Number(row.id) === Number(id));
  if (!item) return;
  const form = $("datastoreForm");
  const key = datastoreKey(item.name, item.vcenter_name);
  form.elements.id.value = item.id;
  form.storage_backend.value = item.storage_backend || "storage";
  renderDatastoreFormOptions([key]);
  updateDatastoreTargetOptions(item.storage_backend === "vsan" ? item.cluster_name : (item.storage_asset_id || ""));
  updateDatastoreSelectionMeta();
  form.datastore_keys.focus();
}

async function deleteDatastore(id) {
  const item = (options.datastores || []).find((row) => Number(row.id) === Number(id));
  if (!item || !confirm(`删除 Datastore 映射 ${datastoreScopedLabel(item)}？`)) return;
  try {
    await api(`/datastores/${id}`, { method: "DELETE" });
    toast("Datastore 映射已删除");
    resetDatastoreForm();
    await loadOptions();
    await loadCostReport();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function uploadImport(inputId, path) {
  const file = $(inputId).files[0];
  if (!file) return toast("请先选择文件", "warn");
  const form = new FormData();
  form.append("file", file);
  try {
    const result = await api(path, { method: "POST", body: form });
    toast(`导入完成：新增 ${result.imported || 0}，更新 ${result.updated || 0}，跳过 ${(result.skipped || []).length}`);
    $(inputId).value = "";
    await refreshChangedInventory({ reloadAssets: path.includes("/assets/") || path.includes("/maintenance/"), reloadVms: false, reloadReport: true, reloadOptions: true });
  } catch (err) {
    toast(err.message, "error");
  }
}

function pageSlice(rows, page, size) {
  const total = rows.length;
  const pages = Math.max(1, Math.ceil(total / size));
  const safePage = Math.min(Math.max(Number(page) || 1, 1), pages);
  const start = (safePage - 1) * size;
  return { rows: rows.slice(start, start + size), total, pages, page: safePage, start };
}

function updateCandidatePager(prefix, pageData) {
  const infoText = pageData.total
    ? `显示 ${pageData.start + 1}-${pageData.start + pageData.rows.length} / 共 ${pageData.total} 条`
    : "共 0 条";
  const labelText = `${pageData.page} / ${pageData.pages}`;
  $(`${prefix}PageInfo`).textContent = infoText;
  $(`${prefix}PageLabel`).textContent = labelText;
  $(`${prefix}PrevPageBtn`).disabled = pageData.page <= 1;
  $(`${prefix}NextPageBtn`).disabled = pageData.page >= pageData.pages;
  document.querySelectorAll(`[data-page-info="${prefix}"]`).forEach((item) => { item.textContent = infoText; });
  document.querySelectorAll(`[data-page-label="${prefix}"]`).forEach((item) => { item.textContent = labelText; });
  document.querySelectorAll(`[data-page-action="${prefix}:prev"]`).forEach((item) => { item.disabled = pageData.page <= 1; });
  document.querySelectorAll(`[data-page-action="${prefix}:next"]`).forEach((item) => { item.disabled = pageData.page >= pageData.pages; });
  const state = pagedListState(prefix);
  if (state) {
    const pageSizeSelect = $(`${prefix}PageSize`);
    if (pageSizeSelect) pageSizeSelect.value = String(state.size);
    document.querySelectorAll(`[data-page-size="${prefix}"]`).forEach((item) => { item.value = String(state.size); });
  }
}

function toggleCandidatePanel(kind) {
  const isPulse = kind === "pulse";
  if (isPulse) pulseCandidateCollapsed = !pulseCandidateCollapsed;
  else vcheckCandidateCollapsed = !vcheckCandidateCollapsed;
  const collapsed = isPulse ? pulseCandidateCollapsed : vcheckCandidateCollapsed;
  const body = isPulse ? $("pulseCandidateBody") : $("vcheckCandidateBody");
  const button = isPulse ? $("pulseCandidateToggleBtn") : $("vcheckCandidateToggleBtn");
  body.classList.toggle("hidden", collapsed);
  button.textContent = collapsed ? (isPulse ? "展开清单" : "展开候选") : (isPulse ? "折叠清单" : "折叠候选");
}

async function previewPulse() {
  const file = $("assetDeviceImportFile").files[0];
  if (!file) {
    pulseDevices = [];
    selectedPulseIds.clear();
    renderPulseDevices();
    return toast("请先选择资产设备导入文件", "warn");
  }
  try {
    const form = new FormData();
    form.append("file", file);
    form.append("year", selectedYear());
    const data = await api("/asset-devices/preview", { method: "POST", body: form });
    const groups = data.groups || {};
    pulseDevices = [
      ...(groups.new || []),
      ...(groups.changed || []),
      ...(groups.unchanged || []),
    ];
    selectedPulseIds = new Set(pulseDevices.filter((item) => ["new", "changed"].includes(item.status)).map((item) => String(item.key).toLowerCase()));
    pulsePage = 1;
    renderFilterOptions();
    renderPulseDevices();
    const invalid = (data.invalid || []).length;
    toast(`文件解析完成：新增 ${groups.new?.length || 0}，变更 ${groups.changed?.length || 0}，无变化 ${groups.unchanged?.length || 0}${invalid ? `，无效 ${invalid}` : ""}`);
  } catch (err) {
    $("pulsePreview").textContent = err.message;
    toast(err.message, "error");
  }
}

function renderPulseDevices() {
  const rowsForView = pulseRowsForView();
  const pageData = pageSlice(rowsForView, pulsePage, pulsePageSize);
  pulsePage = pageData.page;
  const counts = rowsForView.reduce((acc, item) => {
    acc[item.status] = (acc[item.status] || 0) + 1;
    return acc;
  }, {});
  $("pulsePreview").textContent = pulseDevices.length
    ? `筛选 ${rowsForView.length} / 新增 ${counts.new || 0} / 变更 ${counts.changed || 0} / 无变化 ${counts.unchanged || 0}`
    : "暂无候选";
  $("pulseDeviceRows").innerHTML = pageData.rows.map((item) => `
    <tr class="${assetDeviceRowClass(item)}">
      <td><input class="pulse-device-check" type="checkbox" value="${esc(String(item.key || "").toLowerCase())}" ${selectedPulseIds.has(String(item.key || "").toLowerCase()) ? "checked" : ""}></td>
      <td>${assetDeviceStatusBadge(item.status)}</td>
      <td><strong>${esc(item.name || "-")}</strong><small>${esc(item.model || "")}</small></td>
      <td>${esc(item.serial_number || "-")}</td>
      <td>${esc(item.asset_type_label || item.asset_type || "-")}<small>${esc(item.department || "")}</small></td>
      <td>${esc(item.management_ip || "-")}<small>${esc(item.cluster_name || "")}</small></td>
      <td>${assetDeviceChangeSummary(item)}</td>
    </tr>
  `).join("") || `<tr><td colspan="7">暂无解析结果</td></tr>`;
  const visibleRows = pageData.rows;
  $("pulseSelectPage").checked = visibleRows.length > 0 && visibleRows.every((item) => selectedPulseIds.has(String(item.key || "").toLowerCase()));
  updateCandidatePager("pulse", pageData);
}

function pulseRowsForView() {
  return pulseDevices.filter((item) => {
    const status = $("pulseStatusFilter")?.value || "";
    if (status && item.status !== status) return false;
    const group = $("pulseGroupFilter")?.value || "";
    const itemGroup = item.asset_type_label || item.asset_type || "";
    if (group && itemGroup.toLowerCase() !== group.toLowerCase()) return false;
    const quality = $("pulseQualityFilter")?.value || "";
    if (quality === "missing_sn" && String(item.serial_number || "").trim()) return false;
    if (quality === "missing_ip" && String(item.management_ip || "").trim()) return false;
    return true;
  });
}

function assetDeviceRowClass(item) {
  if (item.status === "new") return "imported-row";
  if (item.status === "changed") return "duplicate-row";
  return "";
}

function assetDeviceStatusBadge(status) {
  if (status === "new") return `<span class="badge ok">当前没有</span>`;
  if (status === "changed") return `<span class="badge warn">有变更</span>`;
  return `<span class="badge">已导入</span>`;
}

function assetDeviceChangeSummary(item) {
  const changes = item.changes || [];
  if (!changes.length) return "<span class=\"muted\">无变化</span>";
  return changes.slice(0, 4).map((change) => `${esc(change.label)}：${esc(change.old || "-")} → ${esc(change.new ?? "-")}`).join("<br>");
}

function handlePulseSelection(event) {
  const box = event.target.closest(".pulse-device-check");
  if (!box) return;
  if (box.checked) selectedPulseIds.add(box.value);
  else selectedPulseIds.delete(box.value);
  renderPulseDevices();
}

function togglePulsePageSelection(event) {
  pageSlice(pulseRowsForView(), pulsePage, pulsePageSize).rows.forEach((item) => {
    const key = String(item.key || "").toLowerCase();
    if (event.target.checked) selectedPulseIds.add(key);
    else selectedPulseIds.delete(key);
  });
  renderPulseDevices();
}

function selectImportableAssetDevices() {
  selectedPulseIds = new Set(pulseRowsForView().filter((item) => ["new", "changed"].includes(item.status)).map((item) => String(item.key || "").toLowerCase()));
  renderPulseDevices();
}

async function importPulse() {
  const file = $("assetDeviceImportFile");
  if (!file.files.length) return toast("请选择资产设备导入文件", "warn");
  if (!selectedPulseIds.size) return toast("请先选择要导入的资产设备", "warn");
  try {
    const form = new FormData();
    form.append("file", file.files[0]);
    form.append("year", selectedYear());
    form.append("selected_serials", JSON.stringify(Array.from(selectedPulseIds)));
    const result = await api("/asset-devices/import", { method: "POST", body: form });
    toast(`资产设备导入完成：新增 ${result.imported || 0}，更新 ${result.updated || 0}，无变化 ${result.unchanged || 0}，跳过 ${(result.skipped || []).length}`);
    await refreshChangedInventory({ reloadAssets: true, reloadVms: false, reloadReport: true, reloadOptions: true });
    await previewPulse();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadVcheckVmCandidates() {
  try {
    const q = encodeURIComponent($("vcheckVmSearch").value || "");
    const data = await api(`/vm-candidates?q=${q}`);
    vcheckVms = data.vms || [];
    vcheckPage = 1;
    selectedVcheckVmIds = intersectSelection(selectedVcheckVmIds, vcheckVms);
    vcheckVms.filter((item) => item.import_status === "missing").forEach((item) => selectedVcheckVmIds.delete(Number(item.id)));
    renderFilterOptions();
    renderVcheckVms();
  } catch (err) {
    $("vcheckVmHint").textContent = err.message;
  }
}

async function loadCmdbVcenters() {
  try {
    const data = await api("/vcenters");
    cmdbVcenters = data.vcenters || [];
    selectedVcenterIds = intersectSelection(selectedVcenterIds, cmdbVcenters);
    renderFilterOptions();
    renderCmdbVcenters();
  } catch (err) {
    $("vcheckVmHint").textContent = err.message;
  }
}

async function syncVcheckVms() {
  try {
    const payload = selectedVcenterPayload();
    if (!payload.vcenter_ids.length) return toast("请先选择要检查的 vCenter", "warn");
    const result = await api("/vm-candidates/discover", { method: "POST", body: JSON.stringify(payload) });
    const errors = result.errors || [];
    $("vcheckVmSearch").value = "";
    applyDiscoveredVmCandidates(result, "vCenter 检查完成");
    toast(`vCenter 检查完成：发现 ${result.discovered || 0} 台，同步 ${result.synced || 0} 台，未发现 ${result.missing || 0} 台${errors.length ? `，${errors.length} 个 vCenter 失败` : ""}`);
    await loadCmdbVcenters();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function discoverAllVmCandidates() {
  try {
    const result = await api("/vm-candidates/discover", { method: "POST", body: JSON.stringify({ vcenter_ids: [] }) });
    const errors = result.errors || [];
    $("vcheckVmSearch").value = "";
    applyDiscoveredVmCandidates(result, "全部 vCenter 检查完成");
    toast(`全部 vCenter 检查完成：发现 ${result.discovered || 0} 台，同步 ${result.synced || 0} 台，未发现 ${result.missing || 0} 台${errors.length ? `，${errors.length} 个 vCenter 失败` : ""}`);
    await loadCmdbVcenters();
  } catch (err) {
    toast(err.message, "error");
  }
}

function applyDiscoveredVmCandidates(result, title) {
  const errors = result.errors || [];
  const skipped = result.skipped || [];
  vcheckVms = result.vms || [];
  vcheckPage = 1;
  selectedVcheckVmIds = intersectSelection(selectedVcheckVmIds, vcheckVms);
  renderFilterOptions();
  renderVcheckVms();
  const details = [];
  if (errors.length) details.push(`失败 ${errors.length} 个：${errors.map((item) => item.vcenter).join("、")}`);
  if (skipped.length) details.push(`跳过 ${skipped.length} 条：${skipped.slice(0, 2).map((item) => compactImportReason(item.reason)).join("；")}`);
  const hint = `${title}：发现 ${result.discovered || 0} / 候选 ${vcheckVms.length}${details.length ? ` / ${details.join(" / ")}` : ""}`;
  $("vcheckVmHint").textContent = hint;
}

function compactImportReason(reason) {
  const text = String(reason || "").replace(/\s+/g, " ").trim();
  return text.length > 160 ? `${text.slice(0, 160)}...` : text;
}

function renderCmdbVcenters() {
  const rows = cmdbVcenters || [];
  $("cmdbVcenterRows").innerHTML = rows.map((item) => {
    return `
      <tr>
        <td><input class="cmdb-vcenter-check" type="checkbox" value="${item.id}" ${selectedVcenterIds.has(Number(item.id)) ? "checked" : ""}></td>
        <td><strong>${esc(item.name)}</strong><small>${esc(item.host || "")}</small></td>
        <td>${esc(item.host)}</td>
        <td>${esc(item.username || "-")}</td>
        <td>${esc(item.last_scan_at || "-")}<small>${esc(item.last_error || "")}</small></td>
        <td><div class="row-actions">
          <button class="btn" type="button" data-vcenter-edit="${item.id}">编辑</button>
          <button class="btn danger" type="button" data-vcenter-delete="${item.id}">删除</button>
        </div></td>
      </tr>
    `;
  }).join("") || `<tr><td colspan="6">暂无 vCenter 配置</td></tr>`;
  $("cmdbVcenterSelectAll").checked = rows.length > 0 && rows.every((item) => selectedVcenterIds.has(Number(item.id)));
}

async function saveCmdbVcenter(event) {
  event.preventDefault();
  const form = event.target;
  const data = Object.fromEntries(new FormData(form).entries());
  data.verify_ssl = form.verify_ssl.checked;
  data.enabled = true;
  try {
    await api("/vcenters", { method: "POST", body: JSON.stringify(data) });
    toast("vCenter 已保存");
    resetCmdbVcenterForm();
    await loadCmdbVcenters();
  } catch (err) {
    toast(err.message, "error");
  }
}

function resetCmdbVcenterForm() {
  const form = $("cmdbVcenterForm");
  form.reset();
  form.elements.id.value = "";
}

async function testCmdbVcenterForm() {
  const form = $("cmdbVcenterForm");
  const data = Object.fromEntries(new FormData(form).entries());
  data.verify_ssl = form.verify_ssl.checked;
  try {
    const endpoint = data.id && !data.password ? `/vcenters/${data.id}/test` : "/vcenters/test";
    const result = await api(endpoint, { method: "POST", body: JSON.stringify(data) });
    toast(`连接成功：${result.name || "vCenter"} ${result.version || ""}，耗时 ${result.elapsed_ms || 0}ms`);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function handleCmdbVcenterAction(event) {
  const edit = event.target.closest("[data-vcenter-edit]");
  const remove = event.target.closest("[data-vcenter-delete]");
  if (edit) return editCmdbVcenter(Number(edit.dataset.vcenterEdit));
  if (remove) return deleteCmdbVcenter(Number(remove.dataset.vcenterDelete));
}

function handleCmdbVcenterSelection(event) {
  const vcenterBox = event.target.closest(".cmdb-vcenter-check");
  if (vcenterBox) {
    updateSet(selectedVcenterIds, Number(vcenterBox.value), vcenterBox.checked);
    renderCmdbVcenters();
  }
}

function toggleAllCmdbVcenters(event) {
  if (event.target.checked) cmdbVcenters.forEach((item) => selectedVcenterIds.add(Number(item.id)));
  else selectedVcenterIds.clear();
  renderCmdbVcenters();
}

function editCmdbVcenter(id) {
  const item = cmdbVcenters.find((row) => Number(row.id) === Number(id));
  if (!item) return;
  const form = $("cmdbVcenterForm");
  form.elements.id.value = item.id;
  form.name.value = item.name || "";
  form.host.value = item.host || "";
  form.username.value = item.username || "";
  form.password.value = "";
  form.verify_ssl.checked = Boolean(item.verify_ssl);
  form.name.focus();
}

async function testSavedCmdbVcenter(id) {
  try {
    const result = await api(`/vcenters/${id}/test`, { method: "POST", body: JSON.stringify({}) });
    toast(`连接成功：${result.name || "vCenter"} ${result.version || ""}，耗时 ${result.elapsed_ms || 0}ms`);
  } catch (err) {
    toast(err.message, "error");
  }
}

async function deleteCmdbVcenter(id) {
  const item = cmdbVcenters.find((row) => Number(row.id) === Number(id));
  if (!item || !confirm(`删除 vCenter ${item.name}？`)) return;
  try {
    await api(`/vcenters/${id}`, { method: "DELETE" });
    selectedVcenterIds.delete(Number(id));
    toast("vCenter 已删除");
    resetCmdbVcenterForm();
    await loadCmdbVcenters();
  } catch (err) {
    toast(err.message, "error");
  }
}

function selectedVcenterPayload() {
  return { vcenter_ids: Array.from(selectedVcenterIds) };
}

function renderVcheckVms() {
  const rowsForView = vcheckRowsForView();
  const pageData = pageSlice(rowsForView, vcheckPage, vcheckPageSize);
  vcheckPage = pageData.page;
  $("vcheckVmHint").textContent = vcheckVms.length ? `候选 ${vcheckVms.length} / 筛选 ${rowsForView.length}` : "暂无候选";
  $("vcheckVmRows").innerHTML = pageData.rows.map((item) => `
    <tr class="${item.import_status === "imported" ? "imported-row" : ""}">
      <td><input class="vcheck-vm-check" type="checkbox" value="${item.id}" ${selectedVcheckVmIds.has(Number(item.id)) ? "checked" : ""} ${item.import_status === "missing" ? "disabled" : ""}></td>
      <td><strong>${esc(item.vm_name)}</strong><small>${esc(item.guest_os || "")}</small></td>
      <td>${esc(item.management_ip || "-")}</td>
      <td>${esc(item.vcenter_name || "-")}</td>
      <td>${clusterCell(item.cluster_name)}</td>
      <td>${esc(item.host_name || "-")}</td>
      <td>${esc(datastoreDisplayList(item.datastore_names || item.datastore_name) || "-")}</td>
      <td>${num(item.vcpu)} vCPU / ${num(item.memory_gb)} GB / ${num(item.disk_gb)} GB</td>
      <td>${candidateImportBadge(item)}</td>
    </tr>
  `).join("") || `<tr><td colspan="9">暂无虚拟机候选</td></tr>`;
  const selectableRows = pageData.rows.filter((item) => item.import_status !== "missing");
  $("vcheckVmSelectPage").checked = selectableRows.length > 0 && selectableRows.every((item) => selectedVcheckVmIds.has(Number(item.id)));
  updateCandidatePager("vcheck", pageData);
}

function vcheckRowsForView() {
  return vcheckVms.filter((item) => {
    const status = $("vcheckStatusFilter")?.value || "";
    if (status && vcheckImportStatus(item) !== status) return false;
    if (!matchesTextFilter(item.vcenter_name, $("vcheckVcenterFilter")?.value, "未配置 vCenter")) return false;
    if (!matchesTextFilter(item.cluster_name, $("vcheckClusterFilter")?.value, "未配置集群")) return false;
    const ipFilter = $("vcheckIpFilter")?.value || "";
    if (ipFilter === "missing" && String(item.management_ip || "").trim()) return false;
    if (ipFilter === "present" && !String(item.management_ip || "").trim()) return false;
    return true;
  });
}

function vcheckImportStatus(item) {
  if (item.import_status === "imported" || item.import_status === "missing") return item.import_status;
  return "pending";
}

function candidateImportBadge(item) {
  if (item.import_status === "imported") return `<span class="badge ok">已导入</span>`;
  if (item.import_status === "missing") return `<span class="badge danger">vCenter 未发现</span>`;
  return `<span class="badge">待导入</span>`;
}

function handleVcheckSelection(event) {
  const box = event.target.closest(".vcheck-vm-check");
  if (!box) return;
  updateSet(selectedVcheckVmIds, Number(box.value), box.checked);
  renderVcheckVms();
}

function toggleVcheckPageSelection(event) {
  pageSlice(vcheckVms, vcheckPage, vcheckPageSize).rows
    .filter((item) => item.import_status !== "missing")
    .forEach((item) => updateSet(selectedVcheckVmIds, Number(item.id), event.target.checked));
  renderVcheckVms();
}

function selectVcheckRows(ids) {
  const missingIds = new Set(vcheckVms.filter((item) => item.import_status === "missing").map((item) => Number(item.id)));
  ids.forEach((id) => { if (!missingIds.has(Number(id))) selectedVcheckVmIds.add(Number(id)); });
  renderVcheckVms();
}

async function importVcheckVms() {
  const ids = Array.from(selectedVcheckVmIds);
  if (!ids.length) return toast("请先选择要导入虚拟机清单的虚拟机", "warn");
  try {
    const result = await api("/vm-candidates/import", { method: "POST", body: JSON.stringify({ ids }) });
    toast(`虚拟机清单导入完成：新增 ${result.imported || 0}，更新 ${result.updated || 0}`);
    selectedVcheckVmIds.clear();
    await loadVcheckVmCandidates();
    await refreshChangedInventory({ reloadAssets: true, reloadVms: true, reloadReport: true, reloadOptions: true });
  } catch (err) {
    toast(err.message, "error");
  }
}

function updateExportLinks() {
  $("exportCostLink").href = `/cmdb/api/export/cost-report?year=${selectedYear()}`;
  const maintenanceTemplate = $("maintenanceTemplateLink");
  if (maintenanceTemplate) maintenanceTemplate.href = `/cmdb/api/templates/maintenance?year=${selectedYear()}`;
}

function resourceSummary(item) {
  if (item.asset_type === "vm") return `${num(item.vcpu)} vCPU / ${num(item.memory_gb)} GB / ${num(totalDisk(item))} GB`;
  if (item.asset_type === "nas") return `${num(item.allocated_gb)} GB`;
  return item.model ? esc(item.model) : "-";
}

function totalDisk(item) {
  const disks = item.disks || [];
  if (disks.length) return disks.reduce((sum, disk) => sum + Number(disk.capacity_gb || 0), 0);
  return Number(item.disk_gb || 0);
}

function storageLabel(id) {
  if (!id) return "";
  const item = (options.storages || []).find((row) => Number(row.id) === Number(id));
  return item ? item.name : `#${id}`;
}

function datastoreKey(name, vcenterName = "") {
  return `${encodeURIComponent(vcenterName || "")}|${encodeURIComponent(name || "")}`;
}

function parseDatastoreKey(value) {
  const [vcenterName = "", name = ""] = String(value || "").split("|");
  return {
    vcenter_name: decodeURIComponent(vcenterName),
    name: decodeURIComponent(name),
  };
}

function datastoreDisplay(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  const marker = "-Datastore-";
  if (text.startsWith("VxRail-Virtual-SAN-Datastore")) return "VxRail-Virtual-SAN";
  if (text.startsWith("VxRail-Virtual-SAN") && text.includes(marker)) return text.split(marker, 1)[0];
  return text;
}

function datastoreDisplayList(value) {
  return String(value || "")
    .split(",")
    .map((item) => datastoreDisplay(item))
    .filter(Boolean)
    .join(", ");
}

function datastoreScopedLabel(item) {
  if (!item) return "-";
  return item.scoped_display_name || item.display_name || datastoreDisplay(item.name) || item.name || "-";
}

function datastoreTargetLabel(item) {
  if (!item) return "";
  if (item.storage_backend === "vsan") return item.cluster_name ? `${item.cluster_name}-vSAN` : "";
  return storageLabel(item.storage_asset_id);
}

function backendLabel(value) {
  return value === "vsan" ? "vSAN" : "专业存储";
}

function typeBadge(type, label) {
  return `<span class="type-badge ${esc(type)}">${esc(label || type)}</span>`;
}

function clusterCell(name) {
  if (!name) return "-";
  return `<span>${esc(name)}</span><small>${clusterModeBadge(name)}</small>`;
}

function clusterModeBadge(name) {
  const row = (report?.clusters || []).find((item) => item.cluster_name === name);
  if (!row) return "";
  return storageModeBadge(row.storage_mode);
}

function storageModeBadge(mode) {
  if (mode === "mixed") return `<span class="mode-badge mixed">vSAN + 专业存储</span>`;
  if (mode === "vsan") return `<span class="mode-badge vsan">vSAN</span>`;
  return `<span class="mode-badge storage">专业存储</span>`;
}

function updateClock() {
  $("systemClock").textContent = new Intl.DateTimeFormat("zh-CN", {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
  }).format(new Date()).replaceAll("/", "-");
}

function money(value) {
  return Number(value || 0).toLocaleString("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 2 });
}

function num(value) {
  return Number(value || 0).toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function esc(value) {
  return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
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

function updateSet(set, id, checked) {
  if (checked) set.add(Number(id));
  else set.delete(Number(id));
}

function intersectSelection(selection, rows) {
  const ids = new Set(rows.map((item) => Number(item.id)));
  return new Set(Array.from(selection).filter((id) => ids.has(Number(id))));
}

bootstrap().catch((err) => {
  console.error(err);
  toast(err.message || "加载失败", "error");
});
