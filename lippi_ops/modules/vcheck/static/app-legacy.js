(function () {
  if (!String.prototype.replaceAll) {
    String.prototype.replaceAll = function (search, replacement) {
      return String(this).split(search).join(replacement);
    };
  }
  if (!Array.prototype.includes) {
    Array.prototype.includes = function (value) {
      return this.indexOf(value) !== -1;
    };
  }
  if (!String.prototype.includes) {
    String.prototype.includes = function (value) {
      return this.indexOf(value) !== -1;
    };
  }
  if (!Object.fromEntries) {
    Object.fromEntries = function (entries) {
      var obj = {};
      var item;
      if (entries && typeof entries.next === "function") {
        while (!(item = entries.next()).done) {
          obj[item.value[0]] = item.value[1];
        }
        return obj;
      }
      for (var i = 0; i < entries.length; i += 1) {
        obj[entries[i][0]] = entries[i][1];
      }
      return obj;
    };
  }
  if (!window.URLSearchParams) {
    window.URLSearchParams = function (init) {
      this._pairs = [];
      if (init) {
        for (var key in init) {
          if (Object.prototype.hasOwnProperty.call(init, key)) this.set(key, init[key]);
        }
      }
    };
    URLSearchParams.prototype.set = function (key, value) {
      key = String(key);
      for (var i = 0; i < this._pairs.length; i += 1) {
        if (this._pairs[i][0] === key) {
          this._pairs[i][1] = String(value);
          return;
        }
      }
      this._pairs.push([key, String(value)]);
    };
    URLSearchParams.prototype.toString = function () {
      return this._pairs.map(function (pair) {
        return encodeURIComponent(pair[0]) + "=" + encodeURIComponent(pair[1]);
      }).join("&");
    };
  }
  if (window.NodeList && !NodeList.prototype.forEach) {
    NodeList.prototype.forEach = Array.prototype.forEach;
  }
  if (window.HTMLCollection && !HTMLCollection.prototype.forEach) {
    HTMLCollection.prototype.forEach = Array.prototype.forEach;
  }
})();
function _array_like_to_array(arr, len) {
    if (len == null || len > arr.length) len = arr.length;
    for(var i = 0, arr2 = new Array(len); i < len; i++)arr2[i] = arr[i];
    return arr2;
}
function _array_with_holes(arr) {
    if (Array.isArray(arr)) return arr;
}
function _array_without_holes(arr) {
    if (Array.isArray(arr)) return _array_like_to_array(arr);
}
function asyncGeneratorStep(gen, resolve, reject, _next, _throw, key, arg) {
    try {
        var info = gen[key](arg);
        var value = info.value;
    } catch (error) {
        reject(error);
        return;
    }
    if (info.done) {
        resolve(value);
    } else {
        Promise.resolve(value).then(_next, _throw);
    }
}
function _async_to_generator(fn) {
    return function() {
        var self = this, args = arguments;
        return new Promise(function(resolve, reject) {
            var gen = fn.apply(self, args);
            function _next(value) {
                asyncGeneratorStep(gen, resolve, reject, _next, _throw, "next", value);
            }
            function _throw(err) {
                asyncGeneratorStep(gen, resolve, reject, _next, _throw, "throw", err);
            }
            _next(undefined);
        });
    };
}
function _define_property(obj, key, value) {
    if (key in obj) {
        Object.defineProperty(obj, key, {
            value: value,
            enumerable: true,
            configurable: true,
            writable: true
        });
    } else {
        obj[key] = value;
    }
    return obj;
}
function _iterable_to_array(iter) {
    if (typeof Symbol !== "undefined" && iter[Symbol.iterator] != null || iter["@@iterator"] != null) return Array.from(iter);
}
function _iterable_to_array_limit(arr, i) {
    var _i = arr == null ? null : typeof Symbol !== "undefined" && arr[Symbol.iterator] || arr["@@iterator"];
    if (_i == null) return;
    var _arr = [];
    var _n = true;
    var _d = false;
    var _s, _e;
    try {
        for(_i = _i.call(arr); !(_n = (_s = _i.next()).done); _n = true){
            _arr.push(_s.value);
            if (i && _arr.length === i) break;
        }
    } catch (err) {
        _d = true;
        _e = err;
    } finally{
        try {
            if (!_n && _i["return"] != null) _i["return"]();
        } finally{
            if (_d) throw _e;
        }
    }
    return _arr;
}
function _non_iterable_rest() {
    throw new TypeError("Invalid attempt to destructure non-iterable instance.\\nIn order to be iterable, non-array objects must have a [Symbol.iterator]() method.");
}
function _non_iterable_spread() {
    throw new TypeError("Invalid attempt to spread non-iterable instance.\\nIn order to be iterable, non-array objects must have a [Symbol.iterator]() method.");
}
function _object_spread(target) {
    for(var i = 1; i < arguments.length; i++){
        var source = arguments[i] != null ? arguments[i] : {};
        var ownKeys = Object.keys(source);
        if (typeof Object.getOwnPropertySymbols === "function") {
            ownKeys = ownKeys.concat(Object.getOwnPropertySymbols(source).filter(function(sym) {
                return Object.getOwnPropertyDescriptor(source, sym).enumerable;
            }));
        }
        ownKeys.forEach(function(key) {
            _define_property(target, key, source[key]);
        });
    }
    return target;
}
function ownKeys(object, enumerableOnly) {
    var keys = Object.keys(object);
    if (Object.getOwnPropertySymbols) {
        var symbols = Object.getOwnPropertySymbols(object);
        if (enumerableOnly) {
            symbols = symbols.filter(function(sym) {
                return Object.getOwnPropertyDescriptor(object, sym).enumerable;
            });
        }
        keys.push.apply(keys, symbols);
    }
    return keys;
}
function _object_spread_props(target, source) {
    source = source != null ? source : {};
    if (Object.getOwnPropertyDescriptors) {
        Object.defineProperties(target, Object.getOwnPropertyDescriptors(source));
    } else {
        ownKeys(Object(source)).forEach(function(key) {
            Object.defineProperty(target, key, Object.getOwnPropertyDescriptor(source, key));
        });
    }
    return target;
}
function _sliced_to_array(arr, i) {
    return _array_with_holes(arr) || _iterable_to_array_limit(arr, i) || _unsupported_iterable_to_array(arr, i) || _non_iterable_rest();
}
function _to_consumable_array(arr) {
    return _array_without_holes(arr) || _iterable_to_array(arr) || _unsupported_iterable_to_array(arr) || _non_iterable_spread();
}
function _unsupported_iterable_to_array(o, minLen) {
    if (!o) return;
    if (typeof o === "string") return _array_like_to_array(o, minLen);
    var n = Object.prototype.toString.call(o).slice(8, -1);
    if (n === "Object" && o.constructor) n = o.constructor.name;
    if (n === "Map" || n === "Set") return Array.from(n);
    if (n === "Arguments" || /^(?:Ui|I)nt(?:8|16|32)(?:Clamped)?Array$/.test(n)) return _array_like_to_array(o, minLen);
}
function _ts_generator(thisArg, body) {
    var f, y, t, _ = {
        label: 0,
        sent: function() {
            if (t[0] & 1) throw t[1];
            return t[1];
        },
        trys: [],
        ops: []
    }, g = Object.create((typeof Iterator === "function" ? Iterator : Object).prototype), d = Object.defineProperty;
    return d(g, "next", {
        value: verb(0)
    }), d(g, "throw", {
        value: verb(1)
    }), d(g, "return", {
        value: verb(2)
    }), typeof Symbol === "function" && d(g, Symbol.iterator, {
        value: function() {
            return this;
        }
    }), g;
    function verb(n) {
        return function(v) {
            return step([
                n,
                v
            ]);
        };
    }
    function step(op) {
        if (f) throw new TypeError("Generator is already executing.");
        while(g && (g = 0, op[0] && (_ = 0)), _)try {
            if (f = 1, y && (t = op[0] & 2 ? y["return"] : op[0] ? y["throw"] || ((t = y["return"]) && t.call(y), 0) : y.next) && !(t = t.call(y, op[1])).done) return t;
            if (y = 0, t) op = [
                op[0] & 2,
                t.value
            ];
            switch(op[0]){
                case 0:
                case 1:
                    t = op;
                    break;
                case 4:
                    _.label++;
                    return {
                        value: op[1],
                        done: false
                    };
                case 5:
                    _.label++;
                    y = op[1];
                    op = [
                        0
                    ];
                    continue;
                case 7:
                    op = _.ops.pop();
                    _.trys.pop();
                    continue;
                default:
                    if (!(t = _.trys, t = t.length > 0 && t[t.length - 1]) && (op[0] === 6 || op[0] === 2)) {
                        _ = 0;
                        continue;
                    }
                    if (op[0] === 3 && (!t || op[1] > t[0] && op[1] < t[3])) {
                        _.label = op[1];
                        break;
                    }
                    if (op[0] === 6 && _.label < t[1]) {
                        _.label = t[1];
                        t = op;
                        break;
                    }
                    if (t && _.label < t[2]) {
                        _.label = t[2];
                        _.ops.push(op);
                        break;
                    }
                    if (t[2]) _.ops.pop();
                    _.trys.pop();
                    continue;
            }
            op = body.call(thisArg, _);
        } catch (e) {
            op = [
                6,
                e
            ];
            y = 0;
        } finally{
            f = t = 0;
        }
        if (op[0] & 5) throw op[1];
        return {
            value: op[0] ? op[1] : void 0,
            done: true
        };
    }
}
var $ = function $(id) {
    return document.getElementById(id);
};
var MODULE_BASE = hasPrefix(window.location.pathname, "/vcheck") ? "/vcheck" : "";
var API_BASE = "".concat(MODULE_BASE, "/api");
var USING_OPS_SESSION = MODULE_BASE === "/vcheck";
var currentView = "dashboard";
var currentUser = {
    username: "",
    role: "",
    display_role: ""
};
var runDetail = null;
var detailTab = "findings";
var detailSort = {
    key: "severity",
    dir: "desc"
};
var vcenterCache = [];
var runsCache = [];
var riskPage = 1;
var riskTotal = 0;
var riskCategory = "";
var runPage = 1;
var runTotal = 0;
var rangeAnchors = {};
var titles = {
    dashboard: "工作台",
    risks: "风险中心",
    vcenters: "vCenter 管理",
    runs: "巡检中心",
    runDetail: "巡检详情",
    rules: "策略配置",
    settings: "系统设置"
};
var labels = {
    severity: {
        critical: "严重",
        high: "高",
        medium: "中",
        low: "低"
    },
    status: {
        new: "新发现",
        ongoing: "持续中",
        acknowledged: "已确认",
        ignored: "已忽略",
        recovered: "已恢复"
    },
    objectType: {
        VM: "虚拟机",
        ESXi: "主机",
        Datastore: "存储",
        Cluster: "集群"
    },
    category: {
        capacity: "容量",
        snapshot: "快照",
        vmtools: "VMware Tools",
        inventory: "资产",
        host: "主机",
        cluster: "集群",
        baseline: "基线"
    }
};
var severityOrder = {
    critical: 4,
    high: 3,
    medium: 2,
    low: 1
};
var themes = [
    "clear",
    "cloud",
    "blue",
    "green",
    "warm",
    "dark"
];
function apiUrl(path) {
    var value = String(path || "");
    if (hasPrefix(value, "/api/")) return "".concat(API_BASE).concat(value.slice(4));
    if (hasPrefix(value, "/")) return "".concat(API_BASE).concat(value);
    return "".concat(API_BASE, "/").concat(value);
}
function authHeaders() {
    return {};
}
function api(_0) {
    return _async_to_generator(function(path) {
        var options, headers, res, text;
        var _arguments = arguments;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    options = _arguments.length > 1 && _arguments[1] !== void 0 ? _arguments[1] : {};
                    headers = _object_spread({
                        "Content-Type": "application/json"
                    }, options.headers || {});
                    return [
                        4,
                        fetch(apiUrl(path), _object_spread_props(_object_spread({}, options), {
                            headers: headers,
                            credentials: "same-origin"
                        }))
                    ];
                case 1:
                    res = _state.sent();
                    if (res.status === 401) {
                        window.location.href = "/login";
                        throw new Error("请重新登录 Lippi Ops");
                    }
                    if (!!res.ok) return [
                        3,
                        3
                    ];
                    return [
                        4,
                        res.text()
                    ];
                case 2:
                    text = _state.sent();
                    throw new Error(readableError(text));
                case 3:
                    return [
                        2,
                        res.json()
                    ];
            }
        });
    }).apply(this, arguments);
}
function readableError(text) {
    try {
        var data = JSON.parse(text);
        return data.detail || text;
    } catch (unused) {
        return text || "请求失败";
    }
}
function canOperate() {
    return [
        "superadmin",
        "admin"
    ].includes(currentUser.role);
}
function isSuper() {
    return currentUser.role === "superadmin";
}
function applyAccess() {
    document.querySelectorAll("[data-write-only]").forEach(function(item) {
        return item.classList.toggle("hidden", !canOperate());
    });
    document.querySelectorAll("[data-super-only]").forEach(function(item) {
        return item.classList.toggle("hidden", !isSuper());
    });
    if (!canOperate() && [
        "vcenters",
        "rules"
    ].includes(currentView)) setView("dashboard");
}
function setTheme(name) {
    document.documentElement.dataset.theme = name;
    localStorage.setItem("lippiTheme", name);
    document.querySelectorAll("[data-theme-choice]").forEach(function(item) {
        return item.classList.toggle("active", item.dataset.themeChoice === name);
    });
}
function preferredTheme() {
    var opsTheme = localStorage.getItem("lippi-ops-theme");
    var opsThemeMap = {
        clear: "clear",
        cloud: "cloud",
        blue: "blue",
        green: "green",
        warm: "warm",
        dark: "dark",
        paper: "warm",
        ocean: "blue",
        graphite: "dark",
        premium: "dark",
        light: "clear"
    };
    if (opsTheme) return opsThemeMap[opsTheme] || "clear";
    var migrationKey = "lippiPremiumDefaultV147";
    if (!localStorage.getItem(migrationKey)) {
        localStorage.setItem(migrationKey, "1");
        return "clear";
    }
    return opsThemeMap[localStorage.getItem("lippiTheme")] || localStorage.getItem("lippiTheme") || "clear";
}
function showApp(show) {
    $("appView").classList.toggle("hidden", !show);
}
function dispatchSearchInputEvent(input, type) {
    var event;
    if (typeof Event === "function") {
        event = new Event(type, {
            bubbles: true
        });
    } else {
        event = document.createEvent("Event");
        event.initEvent(type, true, true);
    }
    input.dispatchEvent(event);
}
function enhanceSearchInputs() {
    document.querySelectorAll('input[id$="Search"], input[placeholder*="搜索"]').forEach(function(input) {
        if (input.dataset.clearableSearch === "1") return;
        input.dataset.clearableSearch = "1";
        var wrapper = document.createElement("span");
        wrapper.className = "search-clear-wrap";
        var button = document.createElement("button");
        button.type = "button";
        button.className = "search-clear-btn hidden";
        button.setAttribute("aria-label", "清空搜索");
        button.title = "清空搜索";
        button.textContent = "×";
        input.parentNode.insertBefore(wrapper, input);
        wrapper.appendChild(input);
        wrapper.appendChild(button);
        var update = function() {
            return button.classList.toggle("hidden", !input.value);
        };
        input.addEventListener("input", update);
        button.addEventListener("click", function() {
            if (input.value) {
                input.value = "";
                dispatchSearchInputEvent(input, "input");
                dispatchSearchInputEvent(input, "change");
            }
            input.focus();
            update();
        });
        update();
    });
}
function bootstrap() {
    return _async_to_generator(function() {
        var err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    setTheme(preferredTheme());
                    applyCronToSchedule($("vcForm"), "0 2 * * *");
                    updateClock();
                    setInterval(updateClock, 1000);
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        4,
                        ,
                        5
                    ]);
                    return [
                        4,
                        api("/api/auth/me")
                    ];
                case 2:
                    currentUser = _state.sent();
                    renderCurrentUser();
                    showApp(true);
                    enhanceSearchInputs();
                    applyAccess();
                    return [
                        4,
                        refresh()
                    ];
                case 3:
                    _state.sent();
                    return [
                        3,
                        5
                    ];
                case 4:
                    err = _state.sent();
                    if (String(err && err.message || "").indexOf("请重新登录") >= 0) {
                        window.location.href = "/login";
                        return [
                            2
                        ];
                    }
                    showApp(true);
                    enhanceSearchInputs();
                    toast("vCheck 初始化失败：" + (err.message || err), "danger");
                    return [
                        3,
                        5
                    ];
                case 5:
                    return [
                        2
                    ];
            }
        });
    })();
}
$("sidebarLogoutBtn").addEventListener("click", logout);
$("riskFilter").addEventListener("change", loadRisks);
$("riskSeverity").addEventListener("change", loadRisks);
$("riskSort").addEventListener("change", loadRisks);
$("riskSearch").addEventListener("input", debounce(loadRisks, 250));
$("resetRiskFiltersBtn").addEventListener("click", resetRiskFilters);
$("riskPrevBtn").addEventListener("click", function() {
    if (riskPage > 1) {
        riskPage -= 1;
        loadRisks(false);
    }
});
$("riskNextBtn").addEventListener("click", function() {
    if (riskPage * 50 < riskTotal) {
        riskPage += 1;
        loadRisks(false);
    }
});
$("runSearch").addEventListener("input", renderRuns);
$("runStatusFilter").addEventListener("change", renderRuns);
$("runRiskFilter").addEventListener("change", renderRuns);
$("resetRunFiltersBtn").addEventListener("click", resetRunFilters);
$("runPrevBtn").addEventListener("click", function() {
    if (runPage > 1) {
        runPage -= 1;
        loadRuns();
    }
});
$("runNextBtn").addEventListener("click", function() {
    if (runPage * 50 < runTotal) {
        runPage += 1;
        loadRuns();
    }
});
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
$("selectAllRunsBtn").addEventListener("click", function() {
    return toggleChecks(".run-check");
});
$("deleteSelectedRunsBtn").addEventListener("click", deleteSelectedRuns);
$("selectAllVCenters").addEventListener("change", toggleAllVCenters);
$("runSelectedVCentersBtn").addEventListener("click", runSelectedVCenters);
$("runAllVCentersBtn").addEventListener("click", runAllVCenters);
document.addEventListener("click", handleRangeCheckClick);
document.addEventListener("change", handleSelectionChange);
$("vcForm").querySelectorAll("[name='schedule_type']").forEach(function(item) {
    return item.addEventListener("change", function() {
        return updateScheduleControls($("vcForm"));
    });
});
$("vcEditForm").querySelectorAll("[name='schedule_type']").forEach(function(item) {
    return item.addEventListener("change", function() {
        return updateScheduleControls($("vcEditForm"));
    });
});
$("vcEditClose").addEventListener("click", function() {
    return $("vcEditModal").classList.add("hidden");
});
$("vcEditModal").addEventListener("click", function(event) {
    if (event.target.id === "vcEditModal") $("vcEditModal").classList.add("hidden");
});
document.querySelectorAll("[data-risk-jump]").forEach(function(button) {
    button.addEventListener("click", function() {
        return _async_to_generator(function() {
            return _ts_generator(this, function(_state) {
                switch(_state.label){
                    case 0:
                        setView("risks");
                        $("riskFilter").value = "active";
                        $("riskSeverity").value = button.dataset.riskJump;
                        return [
                            4,
                            loadRisks()
                        ];
                    case 1:
                        _state.sent();
                        return [
                            2
                        ];
                }
            });
        })();
    });
});
document.querySelectorAll("[data-risk-category]").forEach(function(button) {
    button.addEventListener("click", function() {
        riskCategory = button.dataset.riskCategory || "";
        document.querySelectorAll("[data-risk-category]").forEach(function(item) {
            return item.classList.toggle("active", item === button);
        });
        riskPage = 1;
        loadRisks(false);
    });
});
document.querySelectorAll("[data-module-nav][data-view]").forEach(function(link) {
    link.addEventListener("click", function() {
        return _async_to_generator(function() {
            return _ts_generator(this, function(_state) {
                switch(_state.label){
                    case 0:
                        setView(link.dataset.view);
                        return [
                            4,
                            refresh()
                        ];
                    case 1:
                        _state.sent();
                        return [
                            2
                        ];
                }
            });
        })();
    });
});
document.querySelectorAll("[data-theme-choice]").forEach(function(button) {
    button.addEventListener("click", function() {
        return setTheme(button.dataset.themeChoice);
    });
});
document.querySelectorAll("[data-detail-tab]").forEach(function(button) {
    button.addEventListener("click", function() {
        detailTab = button.dataset.detailTab;
        document.querySelectorAll("[data-detail-tab]").forEach(function(item) {
            return item.classList.remove("active");
        });
        button.classList.add("active");
        renderRunDetail();
    });
});
document.querySelectorAll(".sortable-table th[data-sort]").forEach(function(th) {
    th.addEventListener("click", function() {
        var key = th.dataset.sort;
        detailSort = {
            key: key,
            dir: detailSort.key === key && detailSort.dir === "asc" ? "desc" : "asc"
        };
        renderRunDetail();
    });
});
function setView(view) {
    currentView = view;
    document.querySelectorAll("[data-module-nav][data-view]").forEach(function(item) {
        return item.classList.toggle("active", item.dataset.view === view);
    });
    document.querySelectorAll(".view").forEach(function(item) {
        return item.classList.add("hidden");
    });
    $("".concat(view, "View")).classList.remove("hidden");
    $("pageTitle").textContent = titles[view];
    document.title = "Lippi Ops - ".concat(titles[view]);
}
function logout() {
    currentUser = {
        username: "",
        role: "",
        display_role: ""
    };
    if (USING_OPS_SESSION) {
        fetch("/api/core/logout", {
            method: "POST",
            credentials: "same-origin"
        }).then(function() {
            window.location.href = "/login";
        }).catch(function() {
            window.location.href = "/login";
        });
        return;
    }
    showApp(false);
}
function refresh() {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        loadDashboard()
                    ];
                case 1:
                    _state.sent();
                    if (!(currentView === "risks")) return [
                        3,
                        3
                    ];
                    return [
                        4,
                        loadRisks()
                    ];
                case 2:
                    _state.sent();
                    _state.label = 3;
                case 3:
                    if (!(currentView === "vcenters")) return [
                        3,
                        5
                    ];
                    return [
                        4,
                        loadVCenters()
                    ];
                case 4:
                    _state.sent();
                    _state.label = 5;
                case 5:
                    if (!(currentView === "runs")) return [
                        3,
                        7
                    ];
                    return [
                        4,
                        loadRuns()
                    ];
                case 6:
                    _state.sent();
                    _state.label = 7;
                case 7:
                    if (currentView === "runDetail" && runDetail) renderRunDetail();
                    if (!(currentView === "rules")) return [
                        3,
                        9
                    ];
                    return [
                        4,
                        loadRules()
                    ];
                case 8:
                    _state.sent();
                    _state.label = 9;
                case 9:
                    if (!(currentView === "settings")) return [
                        3,
                        11
                    ];
                    renderThemeCards();
                    if (!canOperate()) return [
                        3,
                        11
                    ];
                    return [
                        4,
                        loadNotification()
                    ];
                case 10:
                    _state.sent();
                    _state.label = 11;
                case 11:
                    return [
                        2
                    ];
            }
        });
    })();
}
function renderCurrentUser() {
    $("footerUser").textContent = currentUser.username || "--";
    $("footerRole").textContent = currentUser.display_role || "--";
}
function renderThemeCards() {
    setTheme(preferredTheme());
}
function updateClock() {
    var now = new Date();
    $("systemTime").textContent = new Intl.DateTimeFormat("zh-CN", {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false
    }).format(now).replaceAll("/", "-");
}
function loadDashboard() {
    return _async_to_generator(function() {
        var _data_key_categories, _data_key_categories1, _data_key_categories2, data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/dashboard")
                    ];
                case 1:
                    data = _state.sent();
                    $("healthScore").textContent = data.health_score;
                    $("scoreRing").style.strokeDashoffset = String(301 - 301 * data.health_score / 100);
                    $("healthTitle").textContent = data.severity.critical > 0 ? "当前存在 ".concat(data.severity.critical, " 个严重风险") : "当前没有严重风险";
                    $("mVcenters").textContent = data.vcenters;
                    $("mEnabled").textContent = "".concat(data.enabled_vcenters, " 个启用");
                    $("mRuns").textContent = data.runs;
                    $("mRisks").textContent = data.active_risks;
                    $("mCritical").textContent = data.severity.critical || 0;
                    $("pCritical").textContent = data.severity.critical || 0;
                    $("pHigh").textContent = data.severity.high || 0;
                    $("pMedium").textContent = data.severity.medium || 0;
                    $("pLow").textContent = data.severity.low || 0;
                    $("insightCapacity").textContent = "".concat(((_data_key_categories = data.key_categories) === null || _data_key_categories === void 0 ? void 0 : _data_key_categories.capacity) || 0, " 项");
                    $("insightSnapshot").textContent = "".concat(((_data_key_categories1 = data.key_categories) === null || _data_key_categories1 === void 0 ? void 0 : _data_key_categories1.snapshot) || 0, " 项");
                    $("insightVmtools").textContent = "".concat(((_data_key_categories2 = data.key_categories) === null || _data_key_categories2 === void 0 ? void 0 : _data_key_categories2.vmtools) || 0, " 项");
                    $("topRisks").innerHTML = data.top_risks.length ? data.top_risks.map(riskCard).join("") : empty("暂无活跃风险");
                    $("latestRuns").innerHTML = data.latest_runs.map(function(run) {
                        return "\n    <tr><td>".concat(run.id, "</td><td>").concat(esc(run.vcenter_name), "</td><td>").concat(badge(run.status), "</td><td>").concat(runRiskSummary(run), "</td><td>").concat(fmt(run.started_at), '</td><td><button class="ghost compact-btn" onclick="openRunDetail(').concat(run.id, ')">详情</button></td></tr>\n  ');
                    }).join("");
                    return [
                        2
                    ];
            }
        });
    })();
}
function resetRiskFilters() {
    $("riskSearch").value = "";
    $("riskSeverity").value = "all";
    $("riskFilter").value = "active";
    $("riskSort").value = "severity";
    loadRisks();
}
function loadRisks() {
    var resetPage = arguments.length > 0 && arguments[0] !== void 0 ? arguments[0] : true;
    return _async_to_generator(function() {
        var params, data, rows;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    if (resetPage) riskPage = 1;
                    params = new URLSearchParams({
                        status: $("riskFilter").value,
                        severity: $("riskSeverity").value,
                        q: $("riskSearch").value.trim(),
                        sort: $("riskSort").value,
                        category: riskCategory,
                        page: riskPage,
                        page_size: 50
                    });
                    return [
                        4,
                        api("/api/risks?".concat(params.toString()))
                    ];
                case 1:
                    data = _state.sent();
                    rows = data.items || data;
                    riskTotal = Number(data.total || rows.length);
                    $("selectAllRisks").checked = false;
                    $("riskResultMeta").textContent = "当前显示 ".concat(rows.length, " 条风险 / 共 ").concat(riskTotal, " 条");
                    $("riskPageMeta").textContent = "第 ".concat(riskPage, " 页 / 共 ").concat(Math.max(1, Math.ceil(riskTotal / 50)), " 页");
                    $("riskPrevBtn").disabled = riskPage <= 1;
                    $("riskNextBtn").disabled = riskPage * 50 >= riskTotal;
                    $("riskRows").innerHTML = rows.length ? rows.map(riskCard).join("") : empty("没有符合条件的风险");
                    applyAccess();
                    return [
                        2
                    ];
            }
        });
    })();
}
function riskCard(item) {
    return '\n    <article class="risk-row '.concat(item.severity, '">\n      <label class="risk-select" data-write-only="true"><input class="risk-check" type="checkbox" value="').concat(item.id, '"></label>\n      <div class="severity">').concat(severityText(item.severity), '</div>\n      <div class="risk-main">\n        <div class="risk-title"><strong>').concat(objectTypeText(item.object_type), " / ").concat(esc(item.object_name), "</strong><span>").concat(categoryText(item.category), "</span>").concat(item.object_ip ? '<span class="ip-pill">'.concat(esc(item.object_ip), "</span>") : "", "</div>\n        <p>").concat(esc(toChineseIssue(item.message)), "</p>\n        <small>").concat(esc(toChineseRecommendation(item.recommendation)), '</small>\n      </div>\n      <div class="risk-meta">\n        ').concat(statusBadge(item.status), "\n        <span>最近：").concat(fmt(item.last_seen_at), "</span>\n        <span>首次：").concat(fmt(item.first_seen_at), "</span>\n        <span>持续：").concat(item.age_days || 0, " 天</span>\n        <span>次数：").concat(item.occurrences || 1, '</span>\n      </div>\n      <div class="risk-actions" data-write-only="true">\n        <input id="owner-').concat(item.id, '" value="').concat(esc(item.owner || ""), '" placeholder="责任人">\n        <input id="note-').concat(item.id, '" value="').concat(esc(item.note || ""), '" placeholder="备注">\n        <div>\n          <button onclick="updateRisk(').concat(item.id, ', \'acknowledged\')">确认</button>\n          <button class="secondary" onclick="updateRisk(').concat(item.id, ', \'ignored\')">忽略</button>\n          <button class="ghost" onclick="updateRisk(').concat(item.id, ', \'recovered\')">恢复</button>\n          <button class="ghost" onclick="showRiskEvents(').concat(item.id, ')">记录</button>\n        </div>\n      </div>\n    </article>\n  ');
}
function updateRisk(id, status) {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/risks/".concat(id), {
                            method: "PATCH",
                            body: JSON.stringify({
                                status: status,
                                owner: $("owner-".concat(id)).value,
                                note: $("note-".concat(id)).value
                            })
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRisks()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    applyAccess();
                    return [
                        2
                    ];
            }
        });
    })();
}
function showRiskEvents(id) {
    return _async_to_generator(function() {
        var rows, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _state.trys.push([
                        0,
                        2,
                        ,
                        3
                    ]);
                    return [
                        4,
                        api("/api/risks/".concat(id, "/events"))
                    ];
                case 1:
                    rows = _state.sent();
                    if (!rows.length) return [
                        2,
                        toast("暂无闭环记录", "warn")
                    ];
                    alert(rows.map(function(row) {
                        return "".concat(row.created_at, " ").concat(row.username, " ").concat(actionText(row.action), " ").concat(row.detail || "");
                    }).join("\n"));
                    return [
                        3,
                        3
                    ];
                case 2:
                    err = _state.sent();
                    toast("读取记录失败：".concat(err.message), "danger");
                    return [
                        3,
                        3
                    ];
                case 3:
                    return [
                        2
                    ];
            }
        });
    })();
}
function selectedRiskIds() {
    return toArray(document.querySelectorAll(".risk-check:checked")).map(function(item) {
        return Number(item.value);
    });
}
function toggleAllRisks(event) {
    document.querySelectorAll(".risk-check").forEach(function(item) {
        item.checked = event.target.checked;
    });
}
function exportSelectedRisks() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedRiskIds();
                    if (!ids.length) return [
                        2,
                        toast("请先选择要导出的风险", "warn")
                    ];
                    return [
                        4,
                        exportRisks({
                            ids: ids
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
}
function exportAllRisks() {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        exportRisks({})
                    ];
                case 1:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
}
function exportRisks(_0) {
    return _async_to_generator(function(param) {
        var _param_ids, ids, params, res, _, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _param_ids = param.ids, ids = _param_ids === void 0 ? [] : _param_ids;
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        6,
                        ,
                        7
                    ]);
                    params = new URLSearchParams();
                    if (ids.length) {
                        params.set("ids", ids.join(","));
                    } else {
                        params.set("status", $("riskFilter").value);
                        params.set("severity", $("riskSeverity").value);
                        params.set("q", $("riskSearch").value.trim());
                        params.set("sort", $("riskSort").value);
                        params.set("category", riskCategory);
                    }
                    return [
                        4,
                        fetch(apiUrl("/risks/export?".concat(params.toString())), {
                            headers: authHeaders(),
                            credentials: "same-origin"
                        })
                    ];
                case 2:
                    res = _state.sent();
                    if (!!res.ok) return [
                        3,
                        4
                    ];
                    _ = Error.bind;
                    return [
                        4,
                        res.text()
                    ];
                case 3:
                    throw new (_.apply(Error, [
                        void 0,
                        readableError.apply(void 0, [
                            _state.sent()
                        ])
                    ]));
                case 4:
                    return [
                        4,
                        downloadBlob(res, "lippi-vcheck-risks.xlsx")
                    ];
                case 5:
                    _state.sent();
                    toast("风险 Excel 已开始下载");
                    return [
                        3,
                        7
                    ];
                case 6:
                    err = _state.sent();
                    toast("导出失败：".concat(err.message), "danger");
                    return [
                        3,
                        7
                    ];
                case 7:
                    return [
                        2
                    ];
            }
        });
    }).apply(this, arguments);
}
function applyBulkRisks() {
    return _async_to_generator(function() {
        var ids, status;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedRiskIds();
                    if (!ids.length) return [
                        2,
                        toast("请先选择风险项目", "warn")
                    ];
                    status = $("bulkStatus").value || null;
                    if (!status && !$("bulkOwner").value) return [
                        2,
                        toast("请选择要批量修改的状态或责任人", "warn")
                    ];
                    return [
                        4,
                        api("/api/risks-batch", {
                            method: "PATCH",
                            body: JSON.stringify({
                                ids: ids,
                                status: status,
                                owner: $("bulkOwner").value
                            })
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRisks()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    toast("已更新 ".concat(ids.length, " 个风险项目"));
                    return [
                        2
                    ];
            }
        });
    })();
}
function clearBulkOwner() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedRiskIds();
                    if (!ids.length) return [
                        2,
                        toast("请先选择风险项目", "warn")
                    ];
                    return [
                        4,
                        api("/api/risks-batch", {
                            method: "PATCH",
                            body: JSON.stringify({
                                ids: ids,
                                clear_owner: true
                            })
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRisks(false)
                    ];
                case 2:
                    _state.sent();
                    toast("已清空 ".concat(ids.length, " 个风险项目的责任人"));
                    return [
                        2
                    ];
            }
        });
    })();
}
function clearBulkNote() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedRiskIds();
                    if (!ids.length) return [
                        2,
                        toast("请选择风险项目", "warn")
                    ];
                    return [
                        4,
                        api("/api/risks-batch", {
                            method: "PATCH",
                            body: JSON.stringify({
                                ids: ids,
                                clear_note: true
                            })
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRisks(false)
                    ];
                case 2:
                    _state.sent();
                    toast("已清空 ".concat(ids.length, " 个风险项目的备注"));
                    return [
                        2
                    ];
            }
        });
    })();
}
function loadVCenters() {
    return _async_to_generator(function() {
        var rows;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/vcenters/status")
                    ];
                case 1:
                    rows = _state.sent();
                    vcenterCache = rows;
                    $("vcRows").innerHTML = rows.map(function(vc) {
                        return '\n    <tr><td class="select-cell" data-write-only="true"><input class="vcenter-check" type="checkbox" value="'.concat(vc.id, '" ').concat(vc.enabled ? "" : "disabled", "></td><td>").concat(vc.id, "</td><td>").concat(esc(vc.name), "</td><td>").concat(esc(vc.host), "</td><td>").concat(esc(vc.username), '</td><td><span class="schedule-label">').concat(esc(scheduleText(vc.schedule_cron)), "</span></td><td>").concat(scheduleStatusText(vc), "</td><td>").concat(vc.enabled ? "启用" : "停用", '</td>\n    <td><button class="ghost" onclick="openVCenterEdit(').concat(vc.id, ')">编辑</button><button class="secondary" onclick="runCheck(').concat(vc.id, ', this)">巡检</button><button class="danger" onclick="deleteVCenter(').concat(vc.id, ')">删除</button></td></tr>\n  ');
                    }).join("");
                    $("selectAllVCenters").checked = false;
                    return [
                        2
                    ];
            }
        });
    })();
}
function selectedVCenterIds() {
    return toArray(document.querySelectorAll(".vcenter-check:checked")).map(function(item) {
        return Number(item.value);
    });
}
function toggleAllVCenters(event) {
    document.querySelectorAll(".vcenter-check:not(:disabled)").forEach(function(item) {
        item.checked = event.target.checked;
    });
}
function runSelectedVCenters() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedVCenterIds();
                    if (!ids.length) return [
                        2,
                        toast("请先选择要巡检的 vCenter", "warn")
                    ];
                    return [
                        4,
                        runVCenterBatch(ids)
                    ];
                case 1:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
}
function runAllVCenters() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = vcenterCache.filter(function(item) {
                        return item.enabled;
                    }).map(function(item) {
                        return item.id;
                    });
                    if (!ids.length) return [
                        2,
                        toast("没有启用的 vCenter", "warn")
                    ];
                    return [
                        4,
                        runVCenterBatch(ids)
                    ];
                case 1:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
}
function runVCenterBatch(ids) {
    return _async_to_generator(function() {
        var selectedBtn, allBtn, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    selectedBtn = $("runSelectedVCentersBtn");
                    allBtn = $("runAllVCentersBtn");
                    selectedBtn.disabled = true;
                    allBtn.disabled = true;
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        6,
                        7,
                        8
                    ]);
                    toast("开始巡检 ".concat(ids.length, " 个 vCenter"));
                    return [
                        4,
                        api("/api/vcenters/run-batch", {
                            method: "POST",
                            body: JSON.stringify({
                                ids: ids
                            })
                        })
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadVCenters()
                    ];
                case 3:
                    _state.sent();
                    return [
                        4,
                        loadRuns()
                    ];
                case 4:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 5:
                    _state.sent();
                    toast("已完成 ".concat(ids.length, " 个 vCenter 巡检"));
                    return [
                        3,
                        8
                    ];
                case 6:
                    err = _state.sent();
                    toast("批量巡检失败：".concat(err.message), "danger");
                    return [
                        3,
                        8
                    ];
                case 7:
                    selectedBtn.disabled = false;
                    allBtn.disabled = false;
                    return [
                        7
                    ];
                case 8:
                    return [
                        2
                    ];
            }
        });
    })();
}
function scheduleToCron(form) {
    var type = form.schedule_type.value;
    var _split_map = _sliced_to_array((form.schedule_time.value || "02:00").split(":").map(function(item) {
        return Number(item);
    }), 2), hour = _split_map[0], minute = _split_map[1];
    if (type === "weekly") return "".concat(minute, " ").concat(hour, " * * ").concat(form.schedule_weekday.value);
    if (type === "monthly") return "".concat(minute, " ").concat(hour, " ").concat(form.schedule_monthday.value, " * *");
    return "".concat(minute, " ").concat(hour, " * * *");
}
function applyCronToSchedule(form, cron) {
    var parts = String(cron || "0 2 * * *").trim().split(/\s+/);
    var _parts = _sliced_to_array(parts, 5), tmp = _parts[0], minute = tmp === void 0 ? "0" : tmp, tmp1 = _parts[1], hour = tmp1 === void 0 ? "2" : tmp1, tmp2 = _parts[2], day = tmp2 === void 0 ? "*" : tmp2, tmp3 = _parts[3], month = tmp3 === void 0 ? "*" : tmp3, tmp4 = _parts[4], weekday = tmp4 === void 0 ? "*" : tmp4;
    form.schedule_time.value = "".concat(String(hour).padStart(2, "0"), ":").concat(String(minute).padStart(2, "0"));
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
    var type = form.schedule_type.value;
    form.querySelectorAll(".schedule-weekly").forEach(function(item) {
        return item.classList.toggle("hidden", type !== "weekly");
    });
    form.querySelectorAll(".schedule-monthly").forEach(function(item) {
        return item.classList.toggle("hidden", type !== "monthly");
    });
}
function scheduleText(cron) {
    var parts = String(cron || "").trim().split(/\s+/);
    if (parts.length !== 5) return cron || "";
    var _parts = _sliced_to_array(parts, 5), minute = _parts[0], hour = _parts[1], day = _parts[2], month = _parts[3], weekday = _parts[4];
    var time = "".concat(String(hour).padStart(2, "0"), ":").concat(String(minute).padStart(2, "0"));
    var weeks = {
        0: "周日",
        1: "周一",
        2: "周二",
        3: "周三",
        4: "周四",
        5: "周五",
        6: "周六",
        SUN: "周日",
        MON: "周一",
        TUE: "周二",
        WED: "周三",
        THU: "周四",
        FRI: "周五",
        SAT: "周六"
    };
    if (day !== "*" && month === "*" && weekday === "*") return "每月 ".concat(day, " 日 ").concat(time);
    if (day === "*" && month === "*" && weekday !== "*") return "每周 ".concat(weeks[weekday] || weekday, " ").concat(time);
    if (day === "*" && month === "*" && weekday === "*") return "每天 ".concat(time);
    return cron;
}
function scheduleStatusText(vc) {
    if (!vc.enabled) return '<span class="status ignored">未启用</span>';
    var state = vc.schedule_status || {};
    if (state.error) return '<span class="status new" title="'.concat(esc(state.error), '">计划异常</span>');
    if (!state.scheduled) return '<span class="status ongoing">未调度</span>';
    return '<span class="status acknowledged">'.concat(fmtIso(state.next_run_at), "</span>");
}
$("vcForm").addEventListener("submit", function(event) {
    return _async_to_generator(function() {
        var data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    event.preventDefault();
                    data = Object.fromEntries(new FormData(event.target).entries());
                    data.schedule_cron = scheduleToCron(event.target);
                    data.verify_ssl = Boolean(data.verify_ssl);
                    data.enabled = true;
                    return [
                        4,
                        api("/api/vcenters", {
                            method: "POST",
                            body: JSON.stringify(data)
                        })
                    ];
                case 1:
                    _state.sent();
                    event.target.reset();
                    applyCronToSchedule(event.target, "0 2 * * *");
                    return [
                        4,
                        loadVCenters()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
});
function openVCenterEdit(id) {
    var vc = vcenterCache.find(function(item) {
        return item.id === id;
    });
    if (!vc) return;
    var form = $("vcEditForm");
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
$("vcEditForm").addEventListener("submit", function(event) {
    return _async_to_generator(function() {
        var form, id, data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    event.preventDefault();
                    form = event.target;
                    id = form.id.value;
                    data = Object.fromEntries(new FormData(form).entries());
                    data.schedule_cron = scheduleToCron(form);
                    data.enabled = form.enabled.checked;
                    data.verify_ssl = form.verify_ssl.checked;
                    delete data.id;
                    return [
                        4,
                        api("/api/vcenters/".concat(id), {
                            method: "PATCH",
                            body: JSON.stringify(data)
                        })
                    ];
                case 1:
                    _state.sent();
                    $("vcEditModal").classList.add("hidden");
                    return [
                        4,
                        loadVCenters()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
});
function testVCenterForm(form, button, hint) {
    return _async_to_generator(function() {
        var originalText, _form_id, id, result, message, data, result1, message1, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    originalText = button ? button.textContent : "";
                    if (button) {
                        button.disabled = true;
                        button.textContent = "测试中...";
                    }
                    if (hint) {
                        hint.textContent = "正在测试 vCenter 连接...";
                        hint.className = "hint";
                    }
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        5,
                        6,
                        7
                    ]);
                    id = (_form_id = form.id) === null || _form_id === void 0 ? void 0 : _form_id.value;
                    if (!(id && !form.password.value)) return [
                        3,
                        3
                    ];
                    return [
                        4,
                        api("/api/vcenters/".concat(id, "/test"), {
                            method: "POST"
                        })
                    ];
                case 2:
                    result = _state.sent();
                    message = "连接成功：".concat(result.name || "vCenter", " ").concat(result.version || "", "，耗时 ").concat(result.elapsed_ms, "ms");
                    if (hint) hint.textContent = message;
                    return [
                        2,
                        toast(message)
                    ];
                case 3:
                    data = Object.fromEntries(new FormData(form).entries());
                    data.schedule_cron = scheduleToCron(form);
                    data.verify_ssl = Boolean(data.verify_ssl);
                    data.enabled = true;
                    if (!data.host || !data.username || !data.password) {
                        if (hint) hint.textContent = "请先填写 vCenter 地址、账号和密码";
                        return [
                            2,
                            toast("请先填写 vCenter 地址、账号和密码", "warn")
                        ];
                    }
                    return [
                        4,
                        api("/api/vcenters/test", {
                            method: "POST",
                            body: JSON.stringify(data)
                        })
                    ];
                case 4:
                    result1 = _state.sent();
                    message1 = "连接成功：".concat(result1.name || "vCenter", " ").concat(result1.version || "", "，耗时 ").concat(result1.elapsed_ms, "ms");
                    if (hint) hint.textContent = message1;
                    toast(message1);
                    return [
                        3,
                        7
                    ];
                case 5:
                    err = _state.sent();
                    if (hint) hint.textContent = "连接测试失败：".concat(err.message);
                    toast("连接测试失败：".concat(err.message), "danger");
                    return [
                        3,
                        7
                    ];
                case 6:
                    if (button) {
                        button.disabled = false;
                        button.textContent = originalText;
                    }
                    return [
                        7
                    ];
                case 7:
                    return [
                        2
                    ];
            }
        });
    })();
}
function runCheck(id, btn) {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    btn.disabled = true;
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        ,
                        5,
                        6
                    ]);
                    return [
                        4,
                        api("/api/vcenters/".concat(id, "/run"), {
                            method: "POST"
                        })
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadRuns()
                    ];
                case 3:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 4:
                    _state.sent();
                    return [
                        3,
                        6
                    ];
                case 5:
                    btn.disabled = false;
                    return [
                        7
                    ];
                case 6:
                    return [
                        2
                    ];
            }
        });
    })();
}
function deleteVCenter(id) {
    return _async_to_generator(function() {
        var err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    if (!confirm("确认删除这个 vCenter 配置？关联巡检历史和风险记录也会一起清理。")) return [
                        2
                    ];
                    _state.label = 1;
                case 1:
                    _state.trys.push([
                        1,
                        6,
                        ,
                        7
                    ]);
                    return [
                        4,
                        api("/api/vcenters/".concat(id), {
                            method: "DELETE"
                        })
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadVCenters()
                    ];
                case 3:
                    _state.sent();
                    return [
                        4,
                        loadRuns()
                    ];
                case 4:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 5:
                    _state.sent();
                    return [
                        3,
                        7
                    ];
                case 6:
                    err = _state.sent();
                    toast("删除失败：".concat(err.message), "danger");
                    return [
                        3,
                        7
                    ];
                case 7:
                    return [
                        2
                    ];
            }
        });
    })();
}
function loadRuns() {
    return _async_to_generator(function() {
        var data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/runs?page=".concat(runPage, "&page_size=50"))
                    ];
                case 1:
                    data = _state.sent();
                    runsCache = data.items || data;
                    runTotal = Number(data.total || runsCache.length);
                    renderRuns();
                    return [
                        2
                    ];
            }
        });
    })();
}
function renderRuns() {
    var keyword = $("runSearch").value.trim().toLowerCase();
    var status = $("runStatusFilter").value;
    var riskMode = $("runRiskFilter").value;
    var rows = runsCache.filter(function(run) {
        var findings = Number(run.summary.findings || 0);
        var haystack = "".concat(run.id, " ").concat(run.vcenter_name || "", " ").concat(run.status || "", " ").concat(run.error || "").toLowerCase();
        if (keyword && !haystack.includes(keyword)) return false;
        if (status !== "all" && run.status !== status) return false;
        if (riskMode === "has" && findings <= 0) return false;
        if (riskMode === "none" && findings > 0) return false;
        return true;
    });
    $("runRows").innerHTML = rows.length ? rows.map(function(run) {
        return '\n    <tr class="'.concat(run.status === "failed" ? "failed-row" : "", '"><td class="select-cell" data-write-only="true"><input class="run-check" type="checkbox" value="').concat(run.id, '"></td><td>').concat(run.id, "</td><td>").concat(esc(run.vcenter_name), "</td><td>").concat(badge(run.status), "</td><td>").concat(fmt(run.started_at), "</td><td>").concat(runRiskSummary(run), '</td><td class="error-text">').concat(errorDiagnosis(run.error), '</td><td><div class="action-group"><button class="secondary" onclick="openRunDetail(').concat(run.id, ')">详情</button>').concat(run.has_report ? ' <button class="ghost" onclick="downloadReport('.concat(run.id, ')">下载</button>') : "", '<button class="danger" onclick="deleteRun(').concat(run.id, ')">删除</button></div></td></tr>\n  ');
    }).join("") : '<tr><td colspan="8">没有符合条件的巡检记录</td></tr>';
    $("runPageMeta").textContent = "第 ".concat(runPage, " 页 / 共 ").concat(Math.max(1, Math.ceil(runTotal / 50)), " 页");
    $("runPrevBtn").disabled = runPage <= 1;
    $("runNextBtn").disabled = runPage * 50 >= runTotal;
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
function deleteRun(id) {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    if (!confirm("确认删除这条巡检记录？对应报告文件也会一起删除。")) return [
                        2
                    ];
                    return [
                        4,
                        api("/api/runs/".concat(id), {
                            method: "DELETE"
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRuns()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    return [
                        2
                    ];
            }
        });
    })();
}
function deleteSelectedRuns() {
    return _async_to_generator(function() {
        var ids;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    ids = selectedIds(".run-check");
                    if (!ids.length) return [
                        2,
                        toast("请先选择巡检记录", "warn")
                    ];
                    if (!confirm("确认删除选中的 ".concat(ids.length, " 条巡检记录？"))) return [
                        2
                    ];
                    return [
                        4,
                        api("/api/runs/delete", {
                            method: "POST",
                            body: JSON.stringify({
                                ids: ids
                            })
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        4,
                        loadRuns()
                    ];
                case 2:
                    _state.sent();
                    return [
                        4,
                        loadDashboard()
                    ];
                case 3:
                    _state.sent();
                    toast("已删除 ".concat(ids.length, " 条巡检记录"));
                    return [
                        2
                    ];
            }
        });
    })();
}
function downloadReport(id) {
    return _async_to_generator(function() {
        var res, _, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _state.trys.push([
                        0,
                        5,
                        ,
                        6
                    ]);
                    return [
                        4,
                        fetch(apiUrl("/runs/".concat(id, "/report")), {
                            headers: authHeaders(),
                            credentials: "same-origin"
                        })
                    ];
                case 1:
                    res = _state.sent();
                    if (!!res.ok) return [
                        3,
                        3
                    ];
                    _ = Error.bind;
                    return [
                        4,
                        res.text()
                    ];
                case 2:
                    throw new (_.apply(Error, [
                        void 0,
                        readableError.apply(void 0, [
                            _state.sent()
                        ])
                    ]));
                case 3:
                    return [
                        4,
                        downloadBlob(res, "lippi-vcheck-report-".concat(id, ".xlsx"))
                    ];
                case 4:
                    _state.sent();
                    return [
                        3,
                        6
                    ];
                case 5:
                    err = _state.sent();
                    toast("下载失败：".concat(err.message), "danger");
                    return [
                        3,
                        6
                    ];
                case 6:
                    return [
                        2
                    ];
            }
        });
    })();
}
function openRunDetail(runId) {
    return _async_to_generator(function() {
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/runs/".concat(runId, "/detail"))
                    ];
                case 1:
                    runDetail = _state.sent();
                    setView("runDetail");
                    detailTab = "findings";
                    detailSort = {
                        key: "severity",
                        dir: "desc"
                    };
                    $("detailSearch").value = "";
                    $("detailSeverity").value = "critical_high";
                    document.querySelectorAll("[data-detail-tab]").forEach(function(item) {
                        return item.classList.toggle("active", item.dataset.detailTab === "findings");
                    });
                    renderRunDetail();
                    return [
                        2
                    ];
            }
        });
    })();
}
function renderRunDetail() {
    if (!runDetail) {
        $("runDetailRows").innerHTML = '<tr><td colspan="9">请先从巡检中心打开详情</td></tr>';
        return;
    }
    var run = runDetail.run;
    $("runDetailTitle").textContent = "巡检详情 #".concat(run.id, " / ").concat(run.vcenter_name);
    $("runDetailSub").textContent = "".concat(fmt(run.started_at), "，北京时间 24 小时制，点击表头可排序");
    var allSummary = summarizeFindings(runDetail.findings);
    $("runDetailMetrics").innerHTML = [
        [
            "all",
            "全部问题",
            runDetail.summary.total
        ],
        [
            "critical",
            "严重",
            allSummary.critical || 0
        ],
        [
            "high",
            "高",
            allSummary.high || 0
        ],
        [
            "medium",
            "中",
            allSummary.medium || 0
        ],
        [
            "low",
            "低",
            allSummary.low || 0
        ],
        [
            "templates",
            "模板",
            runDetail.summary.templates || 0
        ]
    ].map(function(param) {
        var _param = _sliced_to_array(param, 3), key = _param[0], label = _param[1], value = _param[2];
        return '<button class="detail-metric '.concat($("detailSeverity").value === key ? "active" : "", '" type="button" data-detail-severity="').concat(key, '"><span>').concat(label, "</span><strong>").concat(value, "</strong></button>");
    }).join("");
    var keyword = $("detailSearch").value.trim().toLowerCase();
    var severity = $("detailSeverity").value;
    if (detailTab === "templates") {
        var rows = _to_consumable_array(runDetail.templates || []).filter(function(item) {
            return !keyword || JSON.stringify(item).toLowerCase().includes(keyword);
        });
        $("runDetailRows").innerHTML = rows.length ? rows.map(function(item) {
            return '\n      <tr><td></td><td><span class="badge">模板</span></td><td>单独记录</td><td>虚拟机模板</td><td>'.concat(esc(item.name || ""), "</td><td>模板</td><td>").concat(esc(item.guest_full_name || item.guest_id || "")).concat(item.ip_address ? " / IP: ".concat(esc(item.ip_address)) : "", "</td><td>模板虚拟机不纳入风险状态总表</td><td></td></tr>\n    ");
        }).join("") : '<tr><td colspan="9">没有虚拟机模板</td></tr>';
        $("selectAllDetailFindings").checked = false;
        updateDetailSelectionMeta();
        return;
    }
    var rows1 = _to_consumable_array(runDetail[detailTab] || []).filter(function(item) {
        return severity === "all" || (severity === "critical_high" ? [
            "critical",
            "high"
        ].includes(item.severity) : item.severity === severity);
    }).filter(function(item) {
        return !keyword || JSON.stringify(item).toLowerCase().includes(keyword);
    }).sort(compareDetailRows);
    $("runDetailRows").innerHTML = rows1.length ? rows1.map(function(item) {
        return '\n    <tr>\n      <td class="select-cell"><input class="detail-check" type="checkbox" value="'.concat(item.id, '"></td>\n      <td>').concat(severityPill(item.severity), "</td>\n      <td>").concat(statusBadge(item.risk_status || "new"), "</td>\n      <td>").concat(objectTypeText(item.object_type), "</td>\n      <td><strong>").concat(esc(item.object_name), "</strong></td>\n      <td>").concat(categoryText(item.category), "</td>\n      <td>").concat(esc(toChineseIssue(item.message)), "</td>\n      <td>").concat(esc(toChineseRecommendation(item.recommendation)), "</td>\n      <td>").concat(esc(item.owner || ""), "</td>\n    </tr>\n  ");
    }).join("") : '<tr><td colspan="9">没有符合条件的问题</td></tr>';
    $("selectAllDetailFindings").checked = false;
    updateDetailSelectionMeta();
    document.querySelectorAll("[data-detail-severity]").forEach(function(button) {
        button.addEventListener("click", function() {
            if (button.dataset.detailSeverity === "templates") {
                detailTab = "templates";
                document.querySelectorAll("[data-detail-tab]").forEach(function(item) {
                    return item.classList.toggle("active", item.dataset.detailTab === "templates");
                });
                $("detailSeverity").value = "all";
                return renderRunDetail();
            }
            $("detailSeverity").value = button.dataset.detailSeverity;
            renderRunDetail();
        });
    });
    document.querySelectorAll(".sortable-table th[data-sort]").forEach(function(th) {
        var base = th.dataset.label || th.textContent.replace(/[ ↑↓]+$/g, "");
        th.dataset.label = base;
        var mark = detailSort.key === th.dataset.sort ? detailSort.dir === "asc" ? " ↑" : " ↓" : "";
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
    var summary = {
        critical: 0,
        high: 0,
        medium: 0,
        low: 0
    };
    (rows || []).forEach(function(row) {
        summary[row.severity] = (summary[row.severity] || 0) + 1;
    });
    return summary;
}
function compareDetailRows(a, b) {
    var key = detailSort.key;
    var av = key === "severity" ? severityOrder[a[key]] || 0 : String(displayValue(a[key], key)).toLowerCase();
    var bv = key === "severity" ? severityOrder[b[key]] || 0 : String(displayValue(b[key], key)).toLowerCase();
    if (av === bv) return 0;
    var result = av > bv ? 1 : -1;
    return detailSort.dir === "asc" ? result : -result;
}
function loadRules() {
    return _async_to_generator(function() {
        var rows, thresholdRules, severityRules;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/rules")
                    ];
                case 1:
                    rows = _state.sent().filter(function(row) {
                        return row.key !== "notify_min_severity";
                    });
                    thresholdRules = rows.filter(function(row) {
                        return !isSeverityRule(row.key);
                    });
                    severityRules = rows.filter(function(row) {
                        return isSeverityRule(row.key);
                    });
                    $("rulesForm").innerHTML = '\n    <div class="rule-section"><h3>阈值规则</h3></div>\n    '.concat(thresholdRules.map(ruleItem).join(""), '\n    <div class="rule-section"><h3>问题级别策略</h3></div>\n    ').concat(severityRules.map(ruleItem).join(""), "\n  ");
                    return [
                        2
                    ];
            }
        });
    })();
}
function ruleItem(row) {
    return '\n    <label class="rule-item '.concat(isSeverityRule(row.key) ? "severity-rule" : "", '">\n      <span>').concat(ruleLabel(row.key, row.label), "</span>\n      ").concat(ruleInput(row), '\n      <label class="switch"><input name="').concat(row.key, '__enabled" type="checkbox" ').concat(row.enabled ? "checked" : "", "> 启用</label>\n    </label>\n  ");
}
$("rulesForm").addEventListener("submit", function(event) {
    return _async_to_generator(function() {
        var form, payload;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    event.preventDefault();
                    form = new FormData(event.target);
                    payload = toArray(event.target.querySelectorAll(".rule-item input:not([type=checkbox]), .rule-item select")).map(function(control) {
                        return {
                            key: control.name,
                            value: form.get(control.name),
                            enabled: form.get("".concat(control.name, "__enabled")) === "on"
                        };
                    });
                    return [
                        4,
                        api("/api/rules", {
                            method: "PUT",
                            body: JSON.stringify(payload)
                        })
                    ];
                case 1:
                    _state.sent();
                    toast("策略已保存，下一次巡检生效");
                    return [
                        2
                    ];
            }
        });
    })();
});
function loadNotification() {
    return _async_to_generator(function() {
        var data, form;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        api("/api/notification")
                    ];
                case 1:
                    data = _state.sent();
                    form = $("notifyForm");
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
                    return [
                        2
                    ];
            }
        });
    })();
}
$("notifyForm").addEventListener("submit", function(event) {
    return _async_to_generator(function() {
        var data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    event.preventDefault();
                    data = formPayload(event.target);
                    return [
                        4,
                        api("/api/notification", {
                            method: "PUT",
                            body: JSON.stringify(data)
                        })
                    ];
                case 1:
                    _state.sent();
                    $("notifyHint").textContent = "配置已保存";
                    toast("通知与系统设置已保存");
                    return [
                        2
                    ];
            }
        });
    })();
});
$("testNotifyBtn").addEventListener("click", function() {
    return _async_to_generator(function() {
        var data;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    data = formPayload($("notifyForm"));
                    return [
                        4,
                        api("/api/notification/test", {
                            method: "POST",
                            body: JSON.stringify(data)
                        })
                    ];
                case 1:
                    _state.sent();
                    $("notifyHint").textContent = "测试消息已发送";
                    toast("测试消息已发送");
                    return [
                        2
                    ];
            }
        });
    })();
});
$("previewNotifyBtn").addEventListener("click", previewNotification);
$("testNewVCenterBtn").addEventListener("click", function() {
    return testVCenterForm($("vcForm"), $("testNewVCenterBtn"), $("vcTestHint"));
});
$("testEditVCenterBtn").addEventListener("click", function() {
    return testVCenterForm($("vcEditForm"), $("testEditVCenterBtn"), $("vcEditTestHint"));
});
function previewNotification() {
    return _async_to_generator(function() {
        var data, preview, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _state.trys.push([
                        0,
                        2,
                        ,
                        3
                    ]);
                    data = formPayload($("notifyForm"));
                    return [
                        4,
                        api("/api/notification/preview", {
                            method: "POST",
                            body: JSON.stringify(data)
                        })
                    ];
                case 1:
                    preview = _state.sent();
                    alert("".concat(preview.subject, "\n\n").concat(preview.wechat, "\n\nSMTP：").concat(preview.smtp));
                    return [
                        3,
                        3
                    ];
                case 2:
                    err = _state.sent();
                    toast("预览失败：".concat(err.message), "danger");
                    return [
                        3,
                        3
                    ];
                case 3:
                    return [
                        2
                    ];
            }
        });
    })();
}
function selectedIds(selector) {
    return toArray(document.querySelectorAll("".concat(selector, ":checked"))).map(function(item) {
        return Number(item.value);
    });
}
function toggleChecks(selector) {
    var items = toArray(document.querySelectorAll(selector));
    var checked = items.some(function(item) {
        return !item.checked;
    });
    items.forEach(function(item) {
        item.checked = checked;
    });
    if (items.length) rangeAnchors[selector] = items[0];
    updateSelectionMeta(selector);
}
function handleRangeCheckClick(event) {
    var checkbox = closest(event.target, "input.run-check, input.detail-check");
    if (!checkbox) return;
    var selector = checkbox.classList.contains("run-check") ? ".run-check" : ".detail-check";
    var items = toArray(document.querySelectorAll(selector));
    var currentIndex = items.indexOf(checkbox);
    var anchor = rangeAnchors[selector];
    if (event.shiftKey && anchor && items.includes(anchor) && currentIndex >= 0) {
        var anchorIndex = items.indexOf(anchor);
        var _sort = _sliced_to_array([
            anchorIndex,
            currentIndex
        ].sort(function(a, b) {
            return a - b;
        }), 2), start = _sort[0], end = _sort[1];
        var checked = checkbox.checked;
        items.slice(start, end + 1).forEach(function(item) {
            item.checked = checked;
        });
    }
    rangeAnchors[selector] = checkbox;
    updateSelectionMeta(selector);
}
function toggleAllDetailFindings(event) {
    document.querySelectorAll(".detail-check").forEach(function(item) {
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
    var current = document.querySelectorAll(".run-check").length;
    $("runResultMeta").textContent = "当前 ".concat(current, " 条 / 共 ").concat(runTotal, " 条，已选 ").concat(selectedIds(".run-check").length, " 条");
}
function updateDetailSelectionMeta() {
    var current = document.querySelectorAll(".detail-check").length;
    $("detailSelectionMeta").textContent = "当前 ".concat(current, " 项，已选 ").concat(selectedIds(".detail-check").length, " 项");
}
function exportPresetFindings() {
    return _async_to_generator(function() {
        var preset, ids;
        return _ts_generator(this, function(_state) {
            try {
                if (!runDetail) return [
                    2,
                    toast("请先打开一条巡检详情", "warn")
                ];
                preset = $("detailExportPreset").value;
                if (preset === "visible") {
                    ids = selectedIdsFromAll(".detail-check");
                    if (!ids.length) return [
                        2,
                        toast("当前筛选结果为空，无法导出", "warn")
                    ];
                    return [
                        2,
                        exportFindings({
                            ids: ids
                        })
                    ];
                }
                if (preset === "all") return [
                    2,
                    exportFindings({})
                ];
                return [
                    2,
                    exportFindings({
                        severity: preset
                    })
                ];
            } catch (err) {
                toast("导出失败：".concat(err.message), "danger");
            }
            return [
                2
            ];
        });
    })();
}
function exportSelectedFindings() {
    return _async_to_generator(function() {
        var ids, err;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _state.trys.push([
                        0,
                        2,
                        ,
                        3
                    ]);
                    if (!runDetail) return [
                        2,
                        toast("请先打开一条巡检详情", "warn")
                    ];
                    ids = selectedIds(".detail-check");
                    if (!ids.length) return [
                        2,
                        toast("请先勾选要导出的问题", "warn")
                    ];
                    return [
                        4,
                        exportFindings({
                            ids: ids
                        })
                    ];
                case 1:
                    _state.sent();
                    return [
                        3,
                        3
                    ];
                case 2:
                    err = _state.sent();
                    toast("导出失败：".concat(err.message), "danger");
                    return [
                        3,
                        3
                    ];
                case 3:
                    return [
                        2
                    ];
            }
        });
    })();
}
function selectedIdsFromAll(selector) {
    return toArray(document.querySelectorAll(selector)).map(function(item) {
        return Number(item.value);
    });
}
function exportFindings(_0) {
    return _async_to_generator(function(param) {
        var _param_ids, ids, _param_severity, severity, params, query, res, _;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    _param_ids = param.ids, ids = _param_ids === void 0 ? [] : _param_ids, _param_severity = param.severity, severity = _param_severity === void 0 ? "" : _param_severity;
                    params = new URLSearchParams();
                    if (ids.length) params.set("ids", ids.join(","));
                    if (severity) params.set("severity", severity);
                    query = params.toString() ? "?".concat(params) : "";
                    return [
                        4,
                        fetch(apiUrl("/runs/".concat(runDetail.run.id, "/findings/export").concat(query)), {
                            headers: authHeaders(),
                            credentials: "same-origin"
                        })
                    ];
                case 1:
                    res = _state.sent();
                    if (!!res.ok) return [
                        3,
                        3
                    ];
                    _ = Error.bind;
                    return [
                        4,
                        res.text()
                    ];
                case 2:
                    throw new (_.apply(Error, [
                        void 0,
                        readableError.apply(void 0, [
                            _state.sent()
                        ])
                    ]));
                case 3:
                    return [
                        4,
                        downloadBlob(res, "lippi-vcheck-findings-".concat(runDetail.run.id, ".xlsx"))
                    ];
                case 4:
                    _state.sent();
                    toast("Excel 已开始下载");
                    return [
                        2
                    ];
            }
        });
    }).apply(this, arguments);
}
function downloadBlob(res, fallbackName) {
    return _async_to_generator(function() {
        var blob, disposition, match, filename, url, link;
        return _ts_generator(this, function(_state) {
            switch(_state.label){
                case 0:
                    return [
                        4,
                        res.blob()
                    ];
                case 1:
                    blob = _state.sent();
                    disposition = res.headers.get("Content-Disposition") || "";
                    match = disposition.match(/filename="?([^"]+)"?/i);
                    filename = match ? match[1] : fallbackName;
                    url = URL.createObjectURL(blob);
                    link = document.createElement("a");
                    link.href = url;
                    link.download = filename;
                    document.body.appendChild(link);
                    link.click();
                    removeNode(link);
                    URL.revokeObjectURL(url);
                    return [
                        2
                    ];
            }
        });
    })();
}
function toast(message) {
    var type = arguments.length > 1 && arguments[1] !== void 0 ? arguments[1] : "ok";
    var host = $("toastHost");
    if (!host) return;
    var item = document.createElement("div");
    item.className = "toast ".concat(type);
    item.textContent = message;
    host.appendChild(item);
    requestAnimationFrame(function() {
        return item.classList.add("show");
    });
    setTimeout(function() {
        item.classList.remove("show");
        setTimeout(function() {
            return removeNode(item);
        }, 220);
    }, 2600);
}
function formPayload(form) {
    var data = Object.fromEntries(new FormData(form).entries());
    data.enabled = form.enabled.checked;
    data.send_recovery = form.send_recovery.checked;
    data.smtp_enabled = form.smtp_enabled.checked;
    data.smtp_use_tls = form.smtp_use_tls.checked;
    data.repeat_hours = Number(data.repeat_hours || 24);
    data.smtp_port = Number(data.smtp_port || 465);
    return data;
}
function severityOptions(current) {
    return [
        "low",
        "medium",
        "high",
        "critical"
    ].map(function(value) {
        return '<option value="'.concat(value, '" ').concat(value === current ? "selected" : "", ">").concat(severityText(value), "</option>");
    }).join("");
}
function badge(value) {
    return '<span class="badge '.concat(value, '">').concat(statusText(value), "</span>");
}
function runRiskSummary(run) {
    var _run_summary, _run_summary1, _run_summary_templates, _run_summary2, _run_summary3;
    var severity = ((_run_summary = run.summary) === null || _run_summary === void 0 ? void 0 : _run_summary.severity) || {};
    var total = Number(((_run_summary1 = run.summary) === null || _run_summary1 === void 0 ? void 0 : _run_summary1.findings) || 0);
    var templateCount = Number(((_run_summary2 = run.summary) === null || _run_summary2 === void 0 ? void 0 : (_run_summary_templates = _run_summary2.templates) === null || _run_summary_templates === void 0 ? void 0 : _run_summary_templates.length) || ((_run_summary3 = run.summary) === null || _run_summary3 === void 0 ? void 0 : _run_summary3.templates) || 0);
    if (run.status === "failed") return '<span class="muted-text">未生成</span>';
    if (!total && !templateCount) return '<span class="ok-text">无风险</span>';
    var items = [
        [
            "critical",
            "严",
            severity.critical || 0
        ],
        [
            "high",
            "高",
            severity.high || 0
        ],
        [
            "medium",
            "中",
            severity.medium || 0
        ],
        [
            "low",
            "低",
            severity.low || 0
        ]
    ].filter(function(param) {
        var _param = _sliced_to_array(param, 3), count = _param[2];
        return count > 0;
    });
    if (templateCount) items.push([
        "low",
        "模板",
        templateCount
    ]);
    return '<div class="risk-chips">'.concat(items.map(function(param) {
        var _param = _sliced_to_array(param, 3), key = _param[0], label = _param[1], count = _param[2];
        return '<span class="risk-chip '.concat(key, '">').concat(label, " ").concat(count, "</span>");
    }).join(""), "</div>");
}
function errorDiagnosis(error) {
    if (!error) return '<span class="muted-text">-</span>';
    var text = String(error);
    var lower = text.toLowerCase();
    var title = "巡检失败";
    var hint = "请查看完整错误并结合 vCenter 任务或日志确认。";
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
    return '<div class="error-diagnosis"><strong>'.concat(esc(title), "</strong><span>").concat(esc(hint), '</span><small title="').concat(esc(text), '">').concat(esc(text), "</small></div>");
}
function statusBadge(value) {
    return '<span class="status '.concat(value, '">').concat(statusText(value), "</span>");
}
function severityPill(value) {
    return '<span class="severity-pill '.concat(value, '">').concat(severityText(value), "</span>");
}
function severityText(value) {
    return labels.severity[value] || value || "";
}
function statusText(value) {
    return labels.status[value] || ({
        success: "成功",
        failed: "失败",
        running: "运行中"
    })[value] || value || "";
}
function objectTypeText(value) {
    return labels.objectType[value] || value || "";
}
function categoryText(value) {
    return labels.category[value] || value || "";
}
function actionText(value) {
    var extended = {
        test_vcenter: "测试 vCenter",
        batch_update_risk: "批量更新风险",
        new_risk: "新发现风险",
        risk_reopen: "风险重新出现",
        risk_recovered: "风险恢复"
    };
    if (extended[value]) return extended[value];
    return ({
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
        test_notification: "测试通知"
    })[value] || value;
}
function ruleLabel(key, fallback) {
    return ({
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
        severity_cluster_drs: "集群 DRS 未启用的风险级别"
    })[key] || fallback;
}
function isSeverityRule(key) {
    return hasPrefix(key, "severity_");
}
function ruleInput(row) {
    if (isSeverityRule(row.key)) return '<select name="'.concat(row.key, '">').concat(severityOptions(row.value), "</select>");
    return '<input name="'.concat(row.key, '" value="').concat(esc(row.value), '">');
}
function displayValue(value, key) {
    if (key === "object_type") return objectTypeText(value);
    if (key === "category") return categoryText(value);
    if (key === "risk_status") return statusText(value);
    return value || "";
}
function toChineseIssue(message) {
    return String(message || "").replace("Datastore free space is", "Datastore 剩余空间为").replace("Host connection state is", "主机连接状态为").replace("Host is in maintenance mode.", "主机处于维护模式。").replace("Host has no NTP server configured.", "主机未配置 NTP 服务器。").replace("Cluster HA is disabled.", "集群 HA 未启用。").replace("Cluster DRS is disabled.", "集群 DRS 未启用。").replace("VMware Tools status is", "VMware Tools 状态为").replace("VM is powered off.", "虚拟机处于关机状态。").replace("Snapshot", "快照").replace("has existed for", "已存在").replace("days.", "天。").replace("(used", "（已使用").replace(").", "）。");
}
function toChineseRecommendation(text) {
    return String(text || "").replace("Expand capacity, migrate VMs, or clean invalid files immediately.", "请尽快扩容、迁移虚拟机或清理无效文件。").replace("Plan capacity expansion or migration before it becomes critical.", "请提前规划扩容或迁移，避免发展为严重容量风险。").replace("Check host management network, hostd/vpxa agents, and vCenter connectivity.", "请检查主机管理网络、hostd/vpxa 代理和 vCenter 连接。").replace("Confirm this is planned maintenance and resources are sufficient.", "请确认是否为计划内维护，并检查集群资源是否充足。").replace("Configure unified NTP to avoid log, certificate, and event timing issues.", "请配置统一 NTP，避免日志、证书和事件时间异常。").replace("Confirm business continuity requirements and enable HA when needed.", "请根据业务连续性要求确认是否需要启用 HA。").replace("Confirm resource balancing policy for this cluster.", "请确认该集群的资源自动均衡策略。").replace("Install or upgrade VMware Tools and verify the service is running.", "请安装或升级 VMware Tools，并确认服务正常运行。").replace("Confirm whether this VM is long-term idle and can be reclaimed.", "请确认该虚拟机是否长期闲置，是否可纳入资源回收。").replace("Confirm backup/change status and consolidate snapshots as soon as possible.", "请确认备份或变更状态，并尽快合并快照。");
}
function fmt(value) {
    return value || "";
}
function formatBytes(value) {
    var size = Number(value || 0);
    if (size >= Math.pow(1024, 4)) return "".concat((size / Math.pow(1024, 4)).toFixed(1), " TB");
    if (size >= Math.pow(1024, 3)) return "".concat((size / Math.pow(1024, 3)).toFixed(1), " GB");
    if (size >= Math.pow(1024, 2)) return "".concat((size / Math.pow(1024, 2)).toFixed(1), " MB");
    return "".concat(size, " B");
}
function fmtIso(value) {
    if (!value) return "";
    var date = new Date(value);
    if (isNaN(date.getTime())) return value;
    return new Intl.DateTimeFormat("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false
    }).format(date).replaceAll("/", "-");
}
function esc(value) {
    return String(value !== null && value !== void 0 ? value : "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#039;");
}
function empty(text) {
    return '<div class="empty">'.concat(text, "</div>");
}
function debounce(fn, wait) {
    var timer = null;
    return function() {
        for(var _len = arguments.length, args = new Array(_len), _key = 0; _key < _len; _key++){
            args[_key] = arguments[_key];
        }
        clearTimeout(timer);
        timer = setTimeout(function() {
            return fn.apply(void 0, _to_consumable_array(args));
        }, wait);
    };
}
function hasPrefix(value, prefix) {
    return String(value || "").indexOf(prefix) === 0;
}
function matches(element, selector) {
    if (!element) return false;
    var fn = element.matches || element.msMatchesSelector || element.webkitMatchesSelector;
    return fn ? fn.call(element, selector) : false;
}
function closest(element, selector) {
    var node = element;
    while(node && node.nodeType === 1){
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


