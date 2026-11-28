const COLUMN_KEYS = [
  "phone",
  "name",
  "age",
  "gender",
  "estimated_value",
  "estimated_equity",
  "last_sale_amount",
  "last_sale_date",
  "email",
  "ownership_type",
  "occupancy_type",
  "lead_score",
  "score_band"
];
const MONEY_KEYS = /* @__PURE__ */ new Set([
  "estimated_value",
  "estimated_equity",
  "last_sale_amount"
]);
const PAGE_SIZE = 10;
const moneyFormat = new Intl.NumberFormat("en-US");
const EMPTY_MESSAGE = "\u{1F937}\u200D\u2642\uFE0F \u6CA1\u8FD9\u53F7\u4EBA\uFF0C\u8001\u677F\u786E\u8BA4\u4E0B\u53F7\u7801\uFF1F";
const ERROR_MESSAGE = "\u{1F4A5} \u540E\u7AEF\u5C0F\u54E5\u7761\u7740\u4E86\uFF0C\u5FEB\u68C7\u67E5\u7EC4\u7EC8\u7AEF\uFF01";
const EXPORT_MESSAGE = "\u{1F69A} \u6B63\u5728\u6253\u5305\u6570\u636E\uFF0C\u8BF7\u52FF\u5237\u65B0\u9875\u9762...";
const SEARCH_LABEL = "\u{1F50D} \u6B63\u5728\u5927\u6D77\u635E\u9488...";
const UPLOAD_MESSAGE = "\u{1F4E4} \u6B63\u5728\u4E0A\u4F20\u5E76\u5904\u7406...";
const BASE_UPLOAD_MESSAGE = "\u{1F4E4} \u6B63\u5728\u75AF\u72C2\u541E\u5410\u5E95\u5E93\u6570\u636E\uFF0C\u8BF7\u52FF\u5173\u95ED\u7F51\u9875...";
const UPLOAD_OK = "\u2705 \u5904\u7406\u6210\u529F\uFF01";
function requiredElement(selector) {
  const element = document.querySelector(selector);
  if (!element) {
    throw new Error(`\u9875\u9762\u7F3A\u5C11 ${selector}`);
  }
  return element;
}
const form = requiredElement("#lookup-form");
const summary = requiredElement("#summary");
const tbody = requiredElement("#rows");
const submitButton = requiredElement("#submit");
const exportButton = requiredElement("#export");
const exportStateButton = requiredElement("#export-state-btn");
const exportStateSelect = requiredElement("#export-state");
const exportLimitInput = requiredElement("#export-limit");
const pager = requiredElement("#pager");
const pagePrev = requiredElement("#page-prev");
const pageNext = requiredElement("#page-next");
const pageNumbers = requiredElement("#page-numbers");
let loadedRows = [];
let page = 1;
function inputValue(id) {
  return requiredElement(id).value.trim();
}
function currentParams() {
  const params = new URLSearchParams();
  const userId = inputValue("#user-id");
  const phone = inputValue("#phone");
  const gender = inputValue("#gender");
  const ageMin = inputValue("#age-min");
  const ageMax = inputValue("#age-max");
  const profile = requiredElement("#profile").value;
  const limit = inputValue("#export-limit") || "10000";
  const scoreMin = inputValue("#score-min");
  const scoreMax = inputValue("#score-max");
  const scoreBand = requiredElement("#score-band").value;
  if (userId) params.set("user_id", userId);
  if (phone) params.set("phone", phone);
  if (gender) params.set("gender", gender);
  if (ageMin) params.set("age_min", ageMin);
  if (ageMax) params.set("age_max", ageMax);
  if (scoreMin) params.set("score_min", scoreMin);
  if (scoreMax) params.set("score_max", scoreMax);
  if (scoreBand) params.set("score_band", scoreBand);
  params.set("profile", profile);
  params.set("limit", limit);
  return params;
}
function setBusy(busy) {
  submitButton.disabled = busy;
  exportButton.disabled = busy;
  exportStateButton.disabled = busy || !exportStateSelect.value;
}
function isBlank(value) {
  return value.trim() === "";
}
function isUnknownOwner(row) {
  return isBlank(row.name) && isBlank(row.gender) && isBlank(row.email) && isBlank(row.last_sale_date) && isBlank(row.ownership_type) && isBlank(row.occupancy_type) && row.age === 0 && row.estimated_value === 0 && row.estimated_equity === 0 && row.last_sale_amount === 0;
}
function formatCell(row, key) {
  if (key === "name" && isUnknownOwner(row)) {
    return { text: "Unknown (\u672A\u77E5\u53F7\u4E3B)", muted: true };
  }
  if (key === "age") {
    return row.age === 0 ? { text: "\u2014", muted: true } : { text: String(row.age), muted: false };
  }
  if (key === "lead_score") {
    const score = Number(row.lead_score);
    const band = row.score_band || "";
    const badge = document.createElement("span");
    badge.className = `tag ${scoreBandClass(band)}`;
    badge.textContent = `${score} (${band || "\u2014"})`;
    return { element: badge };
  }
  if (key === "score_band") {
    return { text: "", muted: true };
  }
  if (MONEY_KEYS.has(key)) {
    const amount = Number(row[key]);
    return amount === 0 ? { text: "\u2014", muted: true } : { text: `$${moneyFormat.format(amount)}`, muted: false };
  }
  const text = String(row[key] ?? "").trim();
  return text === "" ? { text: "\u2014", muted: true } : { text, muted: false };
}
function pageCount() {
  return Math.max(1, Math.ceil(loadedRows.length / PAGE_SIZE));
}
function renderPager() {
  pageNumbers.replaceChildren();
  const pages = pageCount();
  pagePrev.disabled = page <= 1;
  pageNext.disabled = page >= pages;
  for (let number = 1; number <= pages; number += 1) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.page = String(number);
    button.textContent = String(number);
    if (number === page) {
      button.setAttribute("aria-current", "page");
    }
    pageNumbers.append(button);
  }
}
function statusTone(status) {
  if (status === "\u89E6\u8FBE\u65E0\u6548") return "tag-red";
  if (status === "\u89E6\u8FBE\u6709\u6548") return "tag-blue";
  if (status === "\u89E6\u8FBE\u5DF2\u5F00\u5BA2") return "tag-green";
  return "tag-gray";
}
function scoreBandClass(band) {
  if (band === "\u4F18\u8D28") return "tag-green";
  if (band === "\u826F\u597D") return "tag-blue";
  if (band === "\u4E00\u822C") return "tag-gray";
  return "tag-red";
}
function renderStatus(status) {
  const label = status.trim() || "\u672A\u89E6\u8FBE";
  const tag = document.createElement("span");
  tag.className = `tag ${statusTone(label)}`;
  tag.textContent = label;
  return tag;
}
function renderTable() {
  tbody.replaceChildren();
  if (loadedRows.length === 0) {
    pager.hidden = true;
    return;
  }
  pager.hidden = false;
  const start = (page - 1) * PAGE_SIZE;
  for (const row of loadedRows.slice(start, start + PAGE_SIZE)) {
    const tr = document.createElement("tr");
    const statusCell = document.createElement("td");
    statusCell.append(renderStatus(row.status));
    tr.append(statusCell);
    for (const key of COLUMN_KEYS) {
      const td = document.createElement("td");
      const cell = formatCell(row, key);
      if (cell.element) {
        td.append(cell.element);
      } else {
        td.textContent = cell.text;
        if (cell.muted) {
          td.classList.add("muted");
        }
      }
      tr.append(td);
    }
    tbody.append(tr);
  }
  renderPager();
}
function showResult(result) {
  if (result.total === 0 || result.rows.length === 0) {
    loadedRows = [];
    page = 1;
    summary.textContent = EMPTY_MESSAGE;
    renderTable();
    return;
  }
  loadedRows = result.rows;
  page = 1;
  const shown = Math.min(result.rows.length, 100);
  const tier = result.profile_label ? `（口径：${result.profile_label}）` : "";
  summary.textContent = `\u{1F3AF} \u635E\u5230\u4E86\uFF01\u5171\u627E\u5230 ${result.total.toLocaleString("zh-CN")} \u6761\u8BB0\u5F55${tier}\uFF0C\u5F53\u524D\u5C55\u793A\u524D ${shown} \u6761\u3002`;
  renderTable();
}
function clearResults() {
  loadedRows = [];
  page = 1;
  summary.textContent = "";
  renderTable();
}
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const params = currentParams();
  setBusy(true);
  submitButton.textContent = SEARCH_LABEL;
  clearResults();
  try {
    const response = await fetch(`/lookup?${params.toString()}`);
    if (!response.ok) {
      summary.textContent = ERROR_MESSAGE;
      return;
    }
    showResult(await response.json());
  } catch {
    summary.textContent = ERROR_MESSAGE;
  } finally {
    submitButton.textContent = "\u67E5\u8BE2";
    setBusy(false);
  }
});
exportButton.addEventListener("click", async () => {
  setBusy(true);
  summary.textContent = EXPORT_MESSAGE;
  try {
    const params = currentParams();
    const response = await fetch(`/export?${params.toString()}`);
    if (!response.ok) {
      summary.textContent = ERROR_MESSAGE;
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `phone_records_${params.get("profile") || "all"}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  } catch {
    summary.textContent = ERROR_MESSAGE;
  } finally {
    setBusy(false);
  }
});
pagePrev.addEventListener("click", () => {
  if (page <= 1) return;
  page -= 1;
  renderTable();
});
pageNext.addEventListener("click", () => {
  if (page >= pageCount()) return;
  page += 1;
  renderTable();
});
pageNumbers.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLButtonElement) || !target.dataset.page) return;
  page = Number(target.dataset.page);
  renderTable();
});

async function loadExportStates() {
  try {
    const response = await fetch("/export/states");
    if (!response.ok) return;
    const data = await response.json();
    exportStateSelect.innerHTML = '<option value="">选择州…</option>';
    for (const state of data.states) {
      const option = document.createElement("option");
      option.value = state.code;
      option.textContent = `${state.code} (${state.count.toLocaleString("zh-CN")})`;
      exportStateSelect.append(option);
    }
  } catch {
    // Ignore errors, keep dropdown empty
  }
}
loadExportStates();

exportStateSelect.addEventListener("change", () => {
  setBusy(false);
});

exportStateButton.addEventListener("click", async () => {
  const state = exportStateSelect.value;
  if (!state) return;
  setBusy(true);
  summary.textContent = EXPORT_MESSAGE;
  try {
    const params = currentParams();
    const response = await fetch(`/export/by-state?${params.toString()}&state=${state}`);
    if (!response.ok) {
      summary.textContent = ERROR_MESSAGE;
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `phone_records_export_${state}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  } catch {
    summary.textContent = ERROR_MESSAGE;
  } finally {
    setBusy(false);
  }
});

let genderChart = null;
let ageChart = null;
let scoreChart = null;
function echartsApi() {
  const value = window.echarts;
  return value ?? null;
}
const GENDER_ORDER = [
  { name: "Female", color: "#22d3ee" },
  { name: "Male", color: "#6366f1" },
  { name: "\u672A\u77E5", color: "#475569" }
];
const countFormat = new Intl.NumberFormat("zh-CN");
function compact(value) {
  if (value >= 1e8) return `${(value / 1e8).toFixed(1)}亿`;
  if (value >= 1e4) return `${Math.round(value / 1e4)}万`;
  return String(value);
}
function genderOption(data) {
  const gender = data?.gender ?? {};
  return {
    backgroundColor: "transparent",
    tooltip: { trigger: "item" },
    legend: { bottom: 0, textStyle: { color: "#cbd5e1" } },
    series: [{
      type: "pie",
      radius: ["48%", "72%"],
      center: ["50%", "44%"],
      label: { color: "#e2e8f0", formatter: "{b}\n{d}%" },
      data: GENDER_ORDER.map(({ name, color }) => ({
        name,
        value: gender[name] ?? 0,
        itemStyle: { color }
      }))
    }]
  };
}
function ageOption(data) {
  const buckets = data?.age ?? [];
  return {
    backgroundColor: "transparent",
    tooltip: { trigger: "axis" },
    grid: { left: 56, right: 12, top: 24, bottom: 28 },
    xAxis: {
      type: "category",
      data: buckets.map((bucket) => bucket.label),
      axisLabel: { color: "#94a3b8" },
      axisLine: { lineStyle: { color: "rgba(148,163,184,0.35)" } }
    },
    yAxis: {
      type: "value",
      axisLabel: { color: "#94a3b8", formatter: (value) => compact(value) },
      splitLine: { lineStyle: { color: "rgba(148,163,184,0.15)" } }
    },
    series: [{
      type: "bar",
      barWidth: 28,
      data: buckets.map((bucket) => bucket.value),
      itemStyle: {
        borderRadius: [8, 8, 0, 0],
        color: "#22d3ee"
      }
    }]
  };
}
function scoreOption(data) {
  const dist = data?.score_distribution ?? [];
  const bandOrder = ["优质", "良好", "一般", "较弱"];
  const bandColors = {
    "优质": "#22c55e",
    "良好": "#3b82f6",
    "一般": "#94a3b8",
    "较弱": "#ef4444"
  };
  const labels = bandOrder.filter(b => dist.some(d => d.band === b));
  const values = labels.map(l => dist.find(d => d.band === l)?.count ?? 0);
  return {
    backgroundColor: "transparent",
    tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
    legend: { bottom: 0, textStyle: { color: "#cbd5e1" } },
    series: [{
      type: "pie",
      radius: ["40%", "70%"],
      center: ["50%", "44%"],
      label: { color: "#e2e8f0", formatter: "{b}\n{c} ({d}%)" },
      data: labels.map((name, i) => ({
        name,
        value: values[i],
        itemStyle: { color: bandColors[name] }
      }))
    }]
  };
}
function renderCharts() {
  const charts = echartsApi();
  if (!charts) return;
  const gender = charts.init(requiredElement("#chart-gender"));
  genderChart = gender;
  gender.setOption(genderOption(null));
  const age = charts.init(requiredElement("#chart-age"));
  ageChart = age;
  age.setOption(ageOption(null));
  const score = charts.init(requiredElement("#chart-score"));
  scoreChart = score;
  score.setOption(scoreOption(null));
  window.addEventListener("resize", () => {
    gender.resize();
    age.resize();
    score.resize();
  });
}
renderCharts();
const dashboardStatus = requiredElement("#dashboard-status");
const dashboardRefresh = requiredElement("#dashboard-refresh");
const statTotal = requiredElement("#stat-total");
const statTouched = requiredElement("#stat-touched");
const statValid = requiredElement("#stat-valid");
const statInvalid = requiredElement("#stat-invalid");
const statOpened = requiredElement("#stat-opened");
const genderNote = requiredElement("#gender-note");
const ageNote = requiredElement("#age-note");
const scoreNote = requiredElement("#score-note");
const funnelNote = requiredElement("#funnel-note");
const poolNote = requiredElement("#pool-note");
let statsLoading = false;
function setStat(node, value) {
  node.textContent = countFormat.format(value);
  node.title = `${value} 条`;
}
function applyDashboard(data) {
  if (data.pool) {
    const p = data.pool;
    const pct = p.all ? (p.blank_only / p.all * 100).toFixed(1) : "0.0";
    poolNote.textContent = `号码池口径：全量 ${countFormat.format(p.all)} · 有姓名 ${countFormat.format(p.named)} · 完整档案 ${countFormat.format(p.verified)} · 纯号码空壳 ${countFormat.format(p.blank_only)}（${pct}%）。看板总量是库存口径；reachable 只按质量筛（可能含已触达号码），生成待呼名单请用 untouched。`;
  }
  setStat(statTotal, data.total_records);
  setStat(statTouched, data.touched);
  setStat(statValid, data.touch_valid);
  setStat(statInvalid, data.touch_invalid ?? 0);
  setStat(statOpened, data.touch_opened);
  genderChart?.setOption(genderOption(data), true);
  ageChart?.setOption(ageOption(data), true);
  scoreChart?.setOption(scoreOption(data), true);
  const unknownGender = data.gender?.["未知"] ?? 0;
  const genderPct = data.total_records ? (unknownGender / data.total_records * 100).toFixed(1) : "0.0";
  genderNote.textContent = `未知（空值 / 异常编码）${countFormat.format(unknownGender)} 条，占 ${genderPct}%`;
  ageNote.textContent = `另有年龄未填写 ${countFormat.format(data.age_unknown)} 条、不满 18 岁 ${countFormat.format(data.age_under18)} 条，未计入图中`;
  const dist = data.score_distribution ?? [];
  const totalScored = dist.reduce((sum, d) => sum + d.count, 0);
  scoreNote.textContent = `评分分布：${dist.map(d => `${d.band} ${countFormat.format(d.count)}`).join(" · ")}（共 ${countFormat.format(totalScored)} 条已评分）`;
  const inv = data.touch_invalid ?? 0;
  const undecided = data.touch_undecided ?? 0;
  const undecidedText = undecided > 0
    ? ` · 结果未定 ${countFormat.format(undecided)} 个（已触达但没聊成，不算三类）`
    : "";
  if (data.touched === 0) {
    funnelNote.textContent = "触达类指标来自 number_pool / touch_results 表；尚未上传标记文件，当前为 0";
  } else {
    funnelNote.textContent = `已触达 ${countFormat.format(data.touched)} 个（触达池 ∪ 结果表去重）；结果：有效 ${countFormat.format(data.touch_valid)} · 无效 ${countFormat.format(inv)} · 开客 ${countFormat.format(data.touch_opened)}` + undecidedText;
  }
  const clock = data.updated_at ? data.updated_at.slice(11, 19) : "--:--:--";
  const flags = [];
  if (!data.exact) flags.push("FINAL 失败，已回退物理行统计");
  if (data.stale) flags.push("缓存已过期，后台刷新中");
  if (data.error) flags.push(data.error);
  dashboardStatus.textContent = `实时读取 ClickHouse · 更新于 ${clock} · 统计耗时 ${(data.query_ms / 1000).toFixed(1)}s` + (flags.length ? ` · ${flags.join(" / ")}` : "");
}
async function loadDashboard(force = false) {
  if (statsLoading) return;
  statsLoading = true;
  dashboardRefresh.disabled = true;
  if (force) dashboardStatus.textContent = "正在重新统计全表（约 5 秒）…";
  try {
    const response = await fetch(force ? "/stats?refresh=true" : "/stats", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.loading) {
      dashboardStatus.textContent = "首次统计全表中，请稍候…";
      window.setTimeout(() => {
        void loadDashboard();
      }, 1500);
      return;
    }
    applyDashboard(data);
  } catch {
    dashboardStatus.textContent = "读取失败，点击「刷新」重试";
  } finally {
    statsLoading = false;
    dashboardRefresh.disabled = false;
  }
}
dashboardRefresh.addEventListener("click", () => {
  void loadDashboard(true);
});
const importStatus = requiredElement("#import-status");
const uploadButtons = [...document.querySelectorAll("[data-upload]")];
function setUploading(busy) {
  for (const button of uploadButtons) {
    button.disabled = busy;
  }
}
async function sendUpload(url, input) {
  const files = Array.from(input.files ?? []);
  if (!files.length) {
    alert(url === "/upload_base" ? "\u8BF7\u5148\u9009\u62E9 CSV \u6216 TXT \u6587\u4EF6" : "\u8BF7\u5148\u9009\u62E9 TXT\u3001CSV \u6216 Excel \u6587\u4EF6");
    return;
  }
  const fmt = (value) => countFormat.format(value ?? 0);
  const totals = {
    ok: 0, failed: 0, failedNames: [], accepted: 0,
    new: 0, upgraded: 0, unchanged: 0, blocked: 0,
    removed_from_lower: 0, label: "", ranked: false, refresh: false,
  };
  setUploading(true);
  try {
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      importStatus.textContent = `\u{1F4E4} \u6B63\u5728\u4E0A\u4F20 ${index + 1}/${files.length}\uFF1A${file.name}`;
      const body = new FormData();
      body.append("file", file);
      try {
        const response = await fetch(url, { method: "POST", body });
        if (!response.ok) {
          let detail = `HTTP ${response.status}`;
          try {
            const payload = await response.json();
            if (typeof payload.detail === "string" && payload.detail) detail = payload.detail;
          } catch {
            detail = ERROR_MESSAGE;
          }
          throw new Error(detail);
        }
        const payload = await response.json();
        totals.ok += 1;
        totals.accepted += Number(payload.accepted ?? 0);
        if (payload.label) totals.label = payload.label;
        if (payload.ranked) {
          totals.ranked = true;
          totals.refresh = true;
          for (const key of ["new", "upgraded", "unchanged", "blocked", "removed_from_lower"]) {
            totals[key] += Number(payload[key] ?? 0);
          }
        } else if (payload.refresh_stats) {
          totals.refresh = true;
        }
      } catch (error) {
        totals.failed += 1;
        totals.failedNames.push(`${file.name}\uFF1A${error?.message ?? String(error)}`);
      }
    }
  } finally {
    setUploading(false);
    importStatus.textContent = "";
  }

  if (!totals.label) totals.label = url === "/upload_base" ? "\u5E95\u5E93" : "\u5DF2\u89E6\u8FBE";
  const lines = [`\u6279\u91CF\u4E0A\u4F20\u5B8C\u6210\uFF1A${fmt(totals.ok)} \u4E2A\u6210\u529F / ${fmt(totals.failed)} \u4E2A\u5931\u8D25`];
  if (totals.ranked) {
    lines.push(`${totals.label}\uFF1A\u5199\u5165 ${fmt(totals.accepted)} \u4E2A\uFF08\u65B0\u589E ${fmt(totals.new)} \u00B7 \u5347\u7EA7 ${fmt(totals.upgraded)}\uFF09`);
    lines.push(`\u5DF2\u662F\u672C\u7C7B ${fmt(totals.unchanged)} \u4E2A \u00B7 \u88AB\u66F4\u9AD8\u7C7B\u522B\u62E6\u622A ${fmt(totals.blocked)} \u4E2A`);
    lines.push(`\u5DF2\u4ECE\u4F4E\u7C7B\u522B\u5254\u9664 ${fmt(totals.removed_from_lower)} \u4E2A\uFF08\u4E09\u7C7B\u4E25\u683C\u4E92\u65A5\uFF09`);
  } else {
    lines.push(`${totals.label}\uFF1A\u5199\u5165 ${fmt(totals.accepted)} \u4E2A`);
  }
  if (totals.failed) {
    const preview = totals.failedNames.slice(0, 5).join("\uFF1B");
    lines.push(`\u5931\u8D25\u6587\u4EF6\uFF1A${preview}${totals.failedNames.length > 5 ? ` \u7B49 ${totals.failedNames.length} \u4E2A` : ""}`);
  }
  alert(lines.join("\n"));
  input.value = "";
  if (totals.refresh && totals.ok) void loadDashboard(true);
}
for (const button of uploadButtons) {
  button.addEventListener("click", () => {
    const selector = button.dataset.upload;
    const url = button.dataset.url;
    if (!selector || !url) return;
    void sendUpload(url, requiredElement(selector));
  });
}
const panels = {
  dashboard: requiredElement("#panel-dashboard"),
  lookup: requiredElement("#panel-lookup"),
  recommend: requiredElement("#panel-recommend"),
  history: requiredElement("#panel-history"),
  preview: requiredElement("#panel-preview"),
  import: requiredElement("#panel-import"),
  scoring: requiredElement("#panel-scoring")
};
const tabButtons = [...document.querySelectorAll("[data-tab]")];
const panels = {
  dashboard: requiredElement("#panel-dashboard"),
  lookup: requiredElement("#panel-lookup"),
  recommend: requiredElement("#panel-recommend"),
  history: requiredElement("#panel-history"),
  preview: requiredElement("#panel-preview"),
  import: requiredElement("#panel-import"),
  scoring: requiredElement("#panel-scoring"),
  tags: requiredElement("#panel-tags"),
  batch: requiredElement("#panel-batch"),
};

const PANEL_ORDER = [
  "dashboard",
  "lookup",
  "recommend",
  "history",
  "preview",
  "tags",
  "batch",
  "import",
  "scoring",
];

function getPanelFromHash() {
  const hash = window.location.hash.slice(1);
  if (hash && panels[hash]) {
    return hash;
  }
  return "dashboard";
}

function updateHash(panelName) {
  if (window.location.hash.slice(1) !== panelName) {
    history.pushState(null, "", `#${panelName}`);
  }
}

function showPanel(name) {
  for (const button of tabButtons) {
    if (button.dataset.tab === name) {
      button.setAttribute("aria-current", "page");
    } else {
      button.removeAttribute("aria-current");
    }
  }
  for (const [key, panel] of Object.entries(panels)) {
    panel.hidden = key !== name;
  }
  if (name === "dashboard") {
    requestAnimationFrame(() => {
      genderChart?.resize();
      ageChart?.resize();
      scoreChart?.resize();
    });
    void loadDashboard();
  }
  updateHash(name);
}

function handlePopState() {
  const panel = getPanelFromHash();
  showPanel(panel);
}

function initRouting() {
  window.addEventListener("popstate", handlePopState);
  // Initialize from hash on load
  showPanel(getPanelFromHash());
}

const tabButtons = [...document.querySelectorAll("[data-tab]")];
for (const button of tabButtons) {
  button.addEventListener("click", (e) => {
    e.preventDefault();
    const name = button.dataset.tab;
    if (!name || !(name in panels)) return;
    showPanel(name);
  });
}

initRouting();

// ==================== 评分权重管理 ====================
const scoringStatus = requiredElement("#scoring-status");
const weightsForm = requiredElement("#weights-form");
const weightTotalEl = requiredElement("#weight-total");
const saveWeightsBtn = requiredElement("#save-weights");
const resetWeightsBtn = requiredElement("#reset-weights");

const WEIGHT_DESC = {
  profile_complete: "档案完整度：姓名+邮箱+年龄+估值",
  equity: "房产权益：0-500k 线性映射到 0-25",
  age_fit: "年龄适配度：45 岁峰值，30-65 递减",
  touch_history: "触达历史：已开客20/有效15/已触达10/未触达5/无效0",
  line_type: "号码类型：手机10/固话/VoIP5/未知0"
};

const WEIGHT_LABELS = {
  profile_complete: "档案完整度",
  equity: "房产权益",
  age_fit: "年龄适配度",
  touch_history: "触达历史",
  line_type: "号码类型"
};

async function loadWeights() {
  try {
    const response = await fetch("/scoring/weights", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    renderWeightsForm(data.weights);
    updateWeightTotal(data.weights);
    scoringStatus.textContent = `已加载 ${data.weights.length} 项权重配置，总分 ${data.total}`;
  } catch (err) {
    scoringStatus.textContent = `加载失败: ${err.message}`;
  }
}

function renderWeightsForm(weights) {
  weightsForm.innerHTML = "";
  for (const w of weights) {
    const div = document.createElement("div");
    div.className = "flex items-center gap-3";
    div.innerHTML = `
      <label class="flex flex-col w-full min-w-0 gap-1">
        <span class="text-xs font-semibold text-slate-300">${WEIGHT_LABELS[w.name] || w.name}</span>
        <input type="number" min="0" max="100" value="${w.weight}" data-name="${w.name}"
               class="h-9 w-20 rounded-xl border border-white/10 bg-[#0b1020] px-3 text-sm text-white outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-500/30" />
      </label>
      <span class="text-xs text-slate-500 whitespace-nowrap">${WEIGHT_DESC[w.name] || ""}</span>
    `;
    weightsForm.append(div);
  }
  weightsForm.querySelectorAll("input").forEach(input => {
    input.addEventListener("input", () => updateWeightTotal(
      Array.from(weightsForm.querySelectorAll("input")).map(i => ({name: i.dataset.name, weight: parseInt(i.value) || 0}))
    ));
  });
}

function updateWeightTotal(weights) {
  const total = weights.reduce((sum, w) => sum + (w.weight || 0), 0);
  weightTotalEl.textContent = `总计: ${total}`;
  weightTotalEl.classList.toggle("text-red-400", total !== 100);
  weightTotalEl.classList.toggle("text-slate-400", total === 100);
}

saveWeightsBtn.addEventListener("click", async () => {
  const inputs = weightsForm.querySelectorAll("input");
  const updates = Array.from(inputs).map(i => ({
    name: i.dataset.name,
    weight: parseInt(i.value) || 0
  }));
  const total = updates.reduce((sum, w) => sum + w.weight, 0);
  if (total !== 100) {
    alert(`权重总和必须为 100，当前为 ${total}`);
    return;
  }
  saveWeightsBtn.disabled = true;
  saveWeightsBtn.textContent = "保存中...";
  scoringStatus.textContent = "正在保存...";
  try {
    for (const u of updates) {
      const response = await fetch("/scoring/weights", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(u)
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
    }
    scoringStatus.textContent = "✅ 保存成功，下次评分计算即时生效";
    await loadWeights();
  } catch (err) {
    scoringStatus.textContent = `保存失败: ${err.message}`;
  } finally {
    saveWeightsBtn.disabled = false;
    saveWeightsBtn.textContent = "保存权重";
  }
});

resetWeightsBtn.addEventListener("click", async () => {
  if (!confirm("确定要重置为默认权重吗？")) return;
  resetWeightsBtn.disabled = true;
  resetWeightsBtn.textContent = "重置中...";
  scoringStatus.textContent = "正在重置...";
  try {
    const response = await fetch("/scoring/weights/reset", { method: "POST" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    scoringStatus.textContent = "✅ 已重置为默认权重";
    await loadWeights();
  } catch (err) {
    scoringStatus.textContent = `重置失败: ${err.message}`;
  } finally {
    resetWeightsBtn.disabled = false;
    resetWeightsBtn.textContent = "重置默认";
  }
});

// ==================== 名单推荐 ====================
const recommendStatus = requiredElement("#recommend-status");
const recommendForm = requiredElement("#recommend-form");
const recommendSummary = requiredElement("#rec-summary");
const recRows = requiredElement("#rec-rows");
const recPager = requiredElement("#rec-pager");
const recPagePrev = requiredElement("#rec-page-prev");
const recPageNext = requiredElement("#rec-page-next");
const recPageNumbers = requiredElement("#rec-page-numbers");
const recFetchBtn = requiredElement("#rec-fetch");
const recExportBtn = requiredElement("#rec-export");
const recStateSelect = requiredElement("#rec-state");

let recLoadedRows = [];
let recPage = 1;
const REC_PAGE_SIZE = 20;

function recInputValue(id) {
  return requiredElement(id).value.trim();
}

function recCurrentParams() {
  const params = new URLSearchParams();
  const count = recInputValue("#rec-count") || "100";
  const profile = requiredElement("#rec-profile").value;
  const scoreMin = recInputValue("#rec-score-min") || "60";
  const scoreMax = recInputValue("#rec-score-max") || "100";
  const scoreBand = requiredElement("#rec-score-band").value;
  const state = requiredElement("#rec-state").value;
  const gender = requiredElement("#rec-gender").value;
  const ageMin = recInputValue("#rec-age-min");
  const ageMax = recInputValue("#rec-age-max");
  params.set("count", count);
  params.set("profile", profile);
  params.set("score_min", scoreMin);
  params.set("score_max", scoreMax);
  if (scoreBand) params.set("score_band", scoreBand);
  if (state) params.set("state", state);
  if (gender) params.set("gender", gender);
  if (ageMin) params.set("age_min", ageMin);
  if (ageMax) params.set("age_max", ageMax);
  return params;
}

function recSetBusy(busy) {
  recFetchBtn.disabled = busy;
  recExportBtn.disabled = busy || recLoadedRows.length === 0;
  recFetchBtn.textContent = busy ? "获取中..." : "获取名单";
}

function recPageCount() {
  return Math.max(1, Math.ceil(recLoadedRows.length / REC_PAGE_SIZE));
}

function recRenderPager() {
  recPageNumbers.replaceChildren();
  const pages = recPageCount();
  recPagePrev.disabled = recPage <= 1;
  recPageNext.disabled = recPage >= pages;
  for (let number = 1; number <= pages; number += 1) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.page = String(number);
    button.textContent = String(number);
    if (number === recPage) {
      button.setAttribute("aria-current", "page");
    }
    recPageNumbers.append(button);
  }
}

function recRenderTable() {
  recRows.replaceChildren();
  if (recLoadedRows.length === 0) {
    recPager.hidden = true;
    return;
  }
  recPager.hidden = false;
  const start = (recPage - 1) * REC_PAGE_SIZE;
  for (const row of recLoadedRows.slice(start, start + REC_PAGE_SIZE)) {
    const tr = document.createElement("tr");
    const statusCell = document.createElement("td");
    statusCell.append(renderStatus(row.status));
    tr.append(statusCell);
    for (const key of COLUMN_KEYS) {
      const td = document.createElement("td");
      const cell = formatCell(row, key);
      if (cell.element) {
        td.append(cell.element);
      } else {
        td.textContent = cell.text;
        if (cell.muted) {
          td.classList.add("muted");
        }
      }
      tr.append(td);
    }
    recRows.append(tr);
  }
  recRenderPager();
}

function recShowResult(result) {
  if (result.total === 0 || result.rows.length === 0) {
    recLoadedRows = [];
    recPage = 1;
    recommendSummary.textContent = "🤷‍♂️ 没找到符合条件的号码，试着放宽条件？";
    recRenderTable();
    return;
  }
  recLoadedRows = result.rows;
  recPage = 1;
  recommendSummary.textContent = `🎯 推荐到 ${result.returned.toLocaleString("zh-CN")} 条（共 ${result.total.toLocaleString("zh-CN")} 条符合条件），按评分降序排列`;
  recRenderTable();
}

async function loadRecommendStates() {
  try {
    const response = await fetch("/export/states");
    if (!response.ok) return;
    const data = await response.json();
    recStateSelect.innerHTML = '<option value="">全部</option>';
    for (const state of data.states) {
      const option = document.createElement("option");
      option.value = state.code;
      option.textContent = `${state.code} (${state.count.toLocaleString("zh-CN")})`;
      recStateSelect.append(option);
    }
  } catch {
    // Ignore errors
  }
}

recommendForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  recSetBusy(true);
  recommendSummary.textContent = "🎯 正在获取推荐名单...";
  try {
    const params = recCurrentParams();
    const response = await fetch(`/recommend?${params.toString()}`);
    if (!response.ok) {
      recommendSummary.textContent = "💥 后端小哥睡着了，快检查终端！";
      return;
    }
    recShowResult(await response.json());
  } catch {
    recommendSummary.textContent = "💥 后端小哥睡着了，快检查终端！";
  } finally {
    recSetBusy(false);
  }
});

recPagePrev.addEventListener("click", () => {
  if (recPage <= 1) return;
  recPage -= 1;
  recRenderTable();
});

recPageNext.addEventListener("click", () => {
  if (recPage >= recPageCount()) return;
  recPage += 1;
  recRenderTable();
});

recPageNumbers.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLButtonElement) || !target.dataset.page) return;
  recPage = Number(target.dataset.page);
  recRenderTable();
});

recExportBtn.addEventListener("click", async () => {
  if (recLoadedRows.length === 0) return;
  recSetBusy(true);
  recommendSummary.textContent = "🚀 正在打包导出 CSV...";
  try {
    const params = recCurrentParams();
    const response = await fetch(`/export?${params.toString()}`);
    if (!response.ok) {
      recommendSummary.textContent = "💥 导出失败";
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    const profile = requiredElement("#rec-profile").value;
    link.download = `recommend_${profile}_${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    recommendSummary.textContent = "✅ 导出完成";
  } catch {
    recommendSummary.textContent = "💥 导出失败";
  } finally {
    recSetBusy(false);
  }
});

// ==================== 评分历史 ====================
const historyStatus = requiredElement("#history-status");
const historyForm = requiredElement("#history-form");
const histSummary = requiredElement("#hist-summary");
const histRows = requiredElement("#hist-rows");
const histPager = requiredElement("#hist-pager");
const histPagePrev = requiredElement("#hist-page-prev");
const histPageNext = requiredElement("#hist-page-next");
const histPageNumbers = requiredElement("#hist-page-numbers");

let histLoadedRows = [];
let histPage = 1;
const HIST_PAGE_SIZE = 20;
let histCurrentPhone = "";

const REASON_LABELS = {
  touch_result: "触达结果",
  import_merge: "导入合并",
  weight_change: "权重调整",
  manual: "手动",
};

function histPageCount() {
  return Math.max(1, Math.ceil(histLoadedRows.length / HIST_PAGE_SIZE));
}

function histRenderPager() {
  histPageNumbers.replaceChildren();
  const pages = histPageCount();
  histPagePrev.disabled = histPage <= 1;
  histPageNext.disabled = histPage >= pages;
  for (let number = 1; number <= pages; number += 1) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.page = String(number);
    button.textContent = String(number);
    if (number === histPage) {
      button.setAttribute("aria-current", "page");
    }
    histPageNumbers.append(button);
  }
}

function histFormatReason(reason) {
  return REASON_LABELS[reason] || reason;
}

function histFormatDelta(delta) {
  if (delta > 0) return `<span class="text-green-400">+${delta}</span>`;
  if (delta < 0) return `<span class="text-red-400">${delta}</span>`;
  return `<span class="text-slate-400">0</span>`;
}

function histRenderTable() {
  histRows.replaceChildren();
  if (histLoadedRows.length === 0) {
    histPager.hidden = true;
    return;
  }
  histPager.hidden = false;
  const start = (histPage - 1) * HIST_PAGE_SIZE;
  for (const row of histLoadedRows.slice(start, start + HIST_PAGE_SIZE)) {
    const tr = document.createElement("tr");
    const tdTime = document.createElement("td");
    tdTime.textContent = row.changed_at ? row.changed_at.slice(0, 19).replace("T", " ") : "—";
    tr.append(tdTime);
    const tdReason = document.createElement("td");
    tdReason.textContent = histFormatReason(row.reason);
    tr.append(tdReason);
    const tdOldScore = document.createElement("td");
    tdOldScore.textContent = String(row.old_score);
    tr.append(tdOldScore);
    const tdNewScore = document.createElement("td");
    tdNewScore.textContent = String(row.new_score);
    tr.append(tdNewScore);
    const tdDelta = document.createElement("td");
    tdDelta.innerHTML = histFormatDelta(row.delta);
    tr.append(tdDelta);
    const tdOldBand = document.createElement("td");
    tdOldBand.textContent = row.old_band;
    tr.append(tdOldBand);
    const tdNewBand = document.createElement("td");
    tdNewBand.textContent = row.new_band;
    tr.append(tdNewBand);
    const tdDetail = document.createElement("td");
    tdDetail.textContent = row.detail || "—";
    tdDetail.classList.add("muted");
    tr.append(tdDetail);
    histRows.append(tr);
  }
  histRenderPager();
}

function histShowResult(result) {
  if (result.total === 0 || result.history.length === 0) {
    histLoadedRows = [];
    histPage = 1;
    histSummary.textContent = `📭 号码 ${histCurrentPhone} 暂无评分变更记录`;
    histRenderTable();
    return;
  }
  histLoadedRows = result.history;
  histPage = 1;
  histSummary.textContent = `📜 号码 ${histCurrentPhone} 共 ${result.total.toLocaleString("zh-CN")} 条变更记录，显示前 ${result.returned} 条`;
  histRenderTable();
}

historyForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const phone = requiredElement("#hist-phone").value.trim();
  const limit = requiredElement("#hist-limit").value || "50";
  if (!phone) return;
  histCurrentPhone = phone;
  historyStatus.textContent = "🔍 正在查询...";
  try {
    const response = await fetch(`/scoring/history?phone=${encodeURIComponent(phone)}&limit=${limit}`);
    if (!response.ok) {
      historyStatus.textContent = "💥 查询失败";
      return;
    }
    histShowResult(await response.json());
    historyStatus.textContent = "";
  } catch {
    historyStatus.textContent = "💥 查询失败";
  }
});

histPagePrev.addEventListener("click", () => {
  if (histPage <= 1) return;
  histPage -= 1;
  histRenderTable();
});

histPageNext.addEventListener("click", () => {
  if (histPage >= histPageCount()) return;
  histPage += 1;
  histRenderTable();
});

histPageNumbers.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLButtonElement) || !target.dataset.page) return;
  histPage = Number(target.dataset.page);
  histRenderTable();
});

// ==================== 导入预览 ====================
const previewStatus = requiredElement("#preview-status");
const previewForm = requiredElement("#preview-form");
const previewSummary = requiredElement("#preview-summary");
const previewResults = requiredElement("#preview-results");
const previewScoreChartEl = requiredElement("#chart-preview-score");
const previewFieldsEl = requiredElement("#preview-fields");
const previewFieldsList = requiredElement("#preview-fields-list");
const previewWarningsEl = requiredElement("#preview-warnings");
const previewWarningsList = requiredElement("#preview-warnings-list");
const previewSampleEl = requiredElement("#preview-sample");
const prevSampleRows = requiredElement("#prev-sample-rows");
const previewConfirmBtn = requiredElement("#preview-confirm");
const previewCancelBtn = requiredElement("#preview-cancel");

let previewChart = null;
let previewData = null;

function previewSetBusy(busy) {
  const btn = requiredElement("#preview-run");
  btn.disabled = busy;
  btn.textContent = busy ? "预览中..." : "开始预览";
}

function previewShowResults(data) {
  previewData = data;
  const { estimates, score_dist, field_coverage, warnings, sample_detail } = data;

  // 统计卡片
  requiredElement("#prev-new").textContent = estimates.new.toLocaleString("zh-CN");
  requiredElement("#prev-merged").textContent = estimates.merged.toLocaleString("zh-CN");
  requiredElement("#prev-skipped").textContent = estimates.skipped.toLocaleString("zh-CN");
  requiredElement("#prev-sampled").textContent = data.sample_rows.toLocaleString("zh-CN");

  previewResults.hidden = false;

  // 评分分布图
  const bands = ["优质", "良好", "一般", "较弱"];
  const colors = { 优质: "#22c55e", 良好: "#3b82f6", 一般: "#94a3b8", 较弱: "#ef4444" };
  const labels = bands.filter(b => score_dist[b] > 0);
  const values = labels.map(b => score_dist[b]);
  if (window.echarts) {
    if (previewChart) previewChart.dispose();
    previewChart = window.echarts.init(previewScoreChartEl);
    previewChart.setOption({
      backgroundColor: "transparent",
      tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
      legend: { bottom: 0, textStyle: { color: "#cbd5e1" } },
      series: [{
        type: "pie",
        radius: ["40%", "70%"],
        center: ["50%", "44%"],
        label: { color: "#e2e8f0", formatter: "{b}\n{c} ({d}%)" },
        data: labels.map((name, i) => ({ name, value: values[i], itemStyle: { color: colors[name] } }))
      }]
    });
  }
  previewScoreChartEl.parentElement.hidden = false;

  // 字段覆盖率
  const fieldLabels = {
    phone: "号码", name: "姓名", email: "邮箱", age: "年龄",
    estimated_value: "估值", estimated_equity: "权益"
  };
  previewFieldsList.innerHTML = "";
  for (const [key, label] of Object.entries(fieldLabels)) {
    const pct = field_coverage[key] ? (field_coverage[key] * 100).toFixed(1) : "0.0";
    const div = document.createElement("div");
    div.className = "flex items-center gap-3";
    div.innerHTML = `
      <span class="text-xs text-slate-300 w-16">${label}</span>
      <div class="flex-1 h-2 bg-slate-800 rounded overflow-hidden">
        <div class="h-full bg-cyan-500" style="width: ${pct}%"></div>
      </div>
      <span class="text-xs text-cyan-300 w-12 text-right">${pct}%</span>
    `;
    previewFieldsList.append(div);
  }
  previewFieldsEl.hidden = false;

  // 警告
  if (warnings && warnings.length) {
    previewWarningsList.innerHTML = "";
    for (const w of warnings) {
      const li = document.createElement("li");
      li.textContent = w;
      previewWarningsList.append(li);
    }
    previewWarningsEl.hidden = false;
  } else {
    previewWarningsEl.hidden = true;
  }

  // 样本明细
  prevSampleRows.innerHTML = "";
  if (sample_detail && sample_detail.length) {
    for (const row of sample_detail) {
      const tr = document.createElement("tr");
      const actionColors = { new: "text-green-400", merged: "text-blue-400", skipped: "text-slate-400" };
      const actionLabels = { new: "新增", merged: "合并", skipped: "跳过" };
      tr.innerHTML = `
        <td class="px-4 py-2 font-mono text-sm">${row.phone}</td>
        <td class="px-4 py-2"><span class="${actionColors[row.action] || ""}">${actionLabels[row.action] || row.action}</span></td>
        <td class="px-4 py-2">${row.lead_score}</td>
        <td class="px-4 py-2">${row.score_band}</td>
        <td class="px-4 py-2">${row.delta > 0 ? "+" : ""}${row.delta}</td>
      `;
      prevSampleRows.append(tr);
    }
    previewSampleEl.hidden = false;
  }

  previewSummary.textContent = `📊 预览完成：采样 ${data.sample_rows} 行，预估新增 ${estimates.new} 条、合并 ${estimates.merged} 条、跳过 ${estimates.skipped} 条`;
  previewConfirmBtn.disabled = false;
}

previewForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = requiredElement("#preview-file").files?.[0];
  const sample = requiredElement("#preview-sample").value || "2000";
  if (!file) return;
  previewSetBusy(true);
  previewStatus.textContent = "🔍 正在解析预览...";
  previewResults.hidden = true;
  requiredElement("#preview-score-chart").hidden = true;
  requiredElement("#preview-fields").hidden = true;
  requiredElement("#preview-warnings").hidden = true;
  requiredElement("#preview-sample").hidden = true;
  previewConfirmBtn.disabled = true;
  previewConfirmBtn.textContent = "确认导入";

  try {
    const formData = new FormData();
    formData.append("file", file);
    // 这里需要修改后端支持 sample 参数，暂时先用默认
    const response = await fetch(`/import/preview`, {
      method: "POST",
      body: formData
    });
    if (!response.ok) {
      previewStatus.textContent = "💥 预览失败";
      return;
    }
    const result = await response.json();
    if (!result.ok) {
      previewStatus.textContent = `💥 ${result.detail || "预览失败"}`;
      return;
    }
    previewShowResults(result);
    previewStatus.textContent = "";
  } catch (err) {
    previewStatus.textContent = `💥 预览异常: ${err.message}`;
  } finally {
    previewSetBusy(false);
  }
});

previewConfirmBtn.addEventListener("click", async () => {
  if (!previewData) return;
  const file = requiredElement("#preview-file").files?.[0];
  if (!file) return;
  previewConfirmBtn.disabled = true;
  previewConfirmBtn.textContent = "导入中...";
  previewStatus.textContent = "📥 正在正式导入...";
  try {
    const formData = new FormData();
    formData.append("file", file);
    const response = await fetch(`/upload_base`, { method: "POST", body: formData });
    if (!response.ok) {
      previewStatus.textContent = "💥 导入失败";
      return;
    }
    const result = await response.json();
    previewStatus.textContent = `✅ 导入完成：写入 ${result.written} 条，跳过 ${result.skipped} 条，合并 ${result.merged} 条`;
    previewConfirmBtn.textContent = "已导入";
    previewConfirmBtn.disabled = true;
  } catch (err) {
    previewStatus.textContent = `💥 导入异常: ${err.message}`;
  }
});

previewCancelBtn.addEventListener("click", () => {
  previewForm.reset();
  previewResults.hidden = true;
  requiredElement("#preview-score-chart").hidden = true;
  requiredElement("#preview-fields").hidden = true;
  requiredElement("#preview-warnings").hidden = true;
  requiredElement("#preview-sample").hidden = true;
  previewSummary.textContent = "";
  previewStatus.textContent = "";
  previewData = null;
  previewConfirmBtn.disabled = true;
  previewConfirmBtn.textContent = "确认导入";
});

// ==================== 标签管理 ====================
const tagsStatus = requiredElement("#tags-status");
const tagsFilterForm = requiredElement("#tags-filter-form");
const tagsSummary = requiredElement("#tags-summary");
const tagsRows = requiredElement("#tags-rows");
const tagsPager = requiredElement("#tags-pager");
const tagsPagePrev = requiredElement("#tags-page-prev");
const tagsPageNext = requiredElement("#tags-page-next");
const tagsPageNumbers = requiredElement("#tags-page-numbers");
const tagsFilterBtn = requiredElement("#tags-filter-btn");
const tagsExportBtn = requiredElement("#tags-export-btn");

let tagsLoadedRows = [];
let tagsPage = 1;
const TAGS_PAGE_SIZE = 20;

function tagsInputValue(id) {
  return requiredElement(id).value.trim();
}

function tagsCurrentParams() {
  const params = new URLSearchParams();
  const tags = tagsInputValue("#tags-filter-tags");
  const profile = requiredElement("#tags-filter-profile").value;
  const scoreMin = tagsInputValue("#tags-filter-score-min") || "0";
  const scoreMax = tagsInputValue("#tags-filter-score-max") || "100";
  if (tags) params.set("tags", tags);
  params.set("profile", profile);
  params.set("score_min", scoreMin);
  params.set("score_max", scoreMax);
  return params;
}

function tagsSetBusy(busy) {
  tagsFilterBtn.disabled = busy;
  tagsExportBtn.disabled = busy || tagsLoadedRows.length === 0;
  tagsFilterBtn.textContent = busy ? "筛选中..." : "筛选";
}

function tagsPageCount() {
  return Math.max(1, Math.ceil(tagsLoadedRows.length / TAGS_PAGE_SIZE));
}

function tagsRenderPager() {
  tagsPageNumbers.replaceChildren();
  const pages = tagsPageCount();
  tagsPagePrev.disabled = tagsPage <= 1;
  tagsPageNext.disabled = tagsPage >= pages;
  for (let number = 1; number <= pages; number += 1) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.page = String(number);
    button.textContent = String(number);
    if (number === tagsPage) {
      button.setAttribute("aria-current", "page");
    }
    tagsPageNumbers.append(button);
  }
}

function tagsFormatTag(tag) {
  const tagColors = {
    "高净值": "text-amber-300",
    "首套房": "text-green-300",
    "空巢老人": "text-purple-300",
    "有贷潜力": "text-blue-300",
    "高意向": "text-red-300",
    "已触达": "text-orange-300",
    "开客": "text-pink-300",
    "高价值手机": "text-cyan-300",
    "有姓名": "text-slate-300",
    "有邮箱": "text-teal-300",
    "高估值": "text-yellow-300",
    "活跃期": "text-lime-300",
    "临近退休": "text-indigo-300",
  };
  const color = tagColors[tag] || "text-slate-400";
  return `<span class="tag ${color}">${tag}</span>`;
}

function tagsRenderTable() {
  tagsRows.replaceChildren();
  if (tagsLoadedRows.length === 0) {
    tagsPager.hidden = true;
    return;
  }
  tagsPager.hidden = false;
  const start = (tagsPage - 1) * TAGS_PAGE_SIZE;
  for (const row of tagsLoadedRows.slice(start, start + TAGS_PAGE_SIZE)) {
    const tr = document.createElement("tr");
    const statusCell = document.createElement("td");
    statusCell.append(renderStatus(row.status));
    tr.append(statusCell);
    for (const key of COLUMN_KEYS) {
      const td = document.createElement("td");
      const cell = formatCell(row, key);
      if (cell.element) {
        td.append(cell.element);
      } else {
        td.textContent = cell.text;
        if (cell.muted) {
          td.classList.add("muted");
        }
      }
      tr.append(td);
    }
    // Tags column
    const tdTags = document.createElement("td");
    const tags = row.tags || [];
    if (tags.length) {
      tdTags.innerHTML = tags.map(tagsFormatTag).join(" ");
    } else {
      tdTags.textContent = "—";
      tdTags.classList.add("muted");
    }
    tr.append(tdTags);
    tagsRows.append(tr);
  }
  tagsRenderPager();
}

function tagsShowResult(result) {
  if (result.total === 0 || result.rows.length === 0) {
    tagsLoadedRows = [];
    tagsPage = 1;
    tagsSummary.textContent = "📭 没找到符合条件的号码";
    tagsRenderTable();
    return;
  }
  tagsLoadedRows = result.rows;
  tagsPage = 1;
  tagsSummary.textContent = `🏷️ 找到 ${result.total.toLocaleString("zh-CN")} 条符合条件的号码，显示前 ${result.rows.length} 条`;
  tagsRenderTable();
}

tagsFilterForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  tagsSetBusy(true);
  tagsSummary.textContent = "🏷️ 正在筛选...";
  try {
    const params = tagsCurrentParams();
    const response = await fetch(`/lookup?${params.toString()}`);
    if (!response.ok) {
      tagsSummary.textContent = "💥 筛选失败";
      return;
    }
    tagsShowResult(await response.json());
    tagsStatus.textContent = "";
  } catch {
    tagsSummary.textContent = "💥 筛选失败";
  } finally {
    tagsSetBusy(false);
  }
});

tagsExportBtn.addEventListener("click", async () => {
  if (tagsLoadedRows.length === 0) return;
  tagsSetBusy(true);
  tagsSummary.textContent = "🚀 正在打包导出 CSV...";
  try {
    const params = tagsCurrentParams();
    const response = await fetch(`/export?${params.toString()}`);
    if (!response.ok) {
      tagsSummary.textContent = "💥 导出失败";
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `tags_export_${Date.now()}.csv`;
    link.click();
    URL.revokeObjectURL(url);
    tagsSummary.textContent = "✅ 导出完成";
  } catch {
    tagsSummary.textContent = "💥 导出失败";
  } finally {
    tagsSetBusy(false);
  }
});

tagsPagePrev.addEventListener("click", () => {
  if (tagsPage <= 1) return;
  tagsPage -= 1;
  tagsRenderTable();
});

tagsPageNext.addEventListener("click", () => {
  if (tagsPage >= tagsPageCount()) return;
  tagsPage += 1;
  tagsRenderTable();
});

tagsPageNumbers.addEventListener("click", (event) => {
  const target = event.target;
  if (!(target instanceof HTMLButtonElement) || !target.dataset.page) return;
  tagsPage = Number(target.dataset.page);
  tagsRenderTable();
});

// ==================== 批量导出 ====================
const batchStatus = requiredElement("#batch-status");
const batchForm = requiredElement("#batch-form");
const batchSummary = requiredElement("#batch-summary");
const batchProgress = requiredElement("#batch-progress");
const batchProgressText = requiredElement("#batch-progress-text");
const batchProgressPct = requiredElement("#batch-progress-pct");
const batchProgressBar = requiredElement("#batch-progress-bar");
const batchFilesList = requiredElement("#batch-files-list");
const batchResult = requiredElement("#batch-result");
const batchFileLinks = requiredElement("#batch-file-links");
const batchDownloadAll = requiredElement("#batch-download-all");

let batchJobId = null;
let batchPollInterval = null;

function batchInputValue(id) {
  return requiredElement(id).value.trim();
}

function batchCurrentParams() {
  const params = {
    user_id: batchInputValue("#batch-user-id") || "default",
    slice_by: requiredElement("#batch-slice-by").value,
    profile: requiredElement("#batch-profile").value,
    chunk_size: parseInt(batchInputValue("#batch-chunk")) || 50000,
    zip_output: requiredElement("#batch-zip").checked,
    async_mode: requiredElement("#batch-async").checked,
  };
  const scoreMin = batchInputValue("#batch-score-min");
  const scoreMax = batchInputValue("#batch-score-max");
  const scoreBand = requiredElement("#batch-score-band").value;
  const tags = batchInputValue("#batch-tags");
  const states = batchInputValue("#batch-states");
  if (scoreMin) params.score_min = parseInt(scoreMin);
  if (scoreMax) params.score_max = parseInt(scoreMax);
  if (scoreBand) params.score_band = scoreBand;
  if (tags) params.tags = tags;
  if (states) params.states = states;
  return params;
}

function batchSetBusy(busy) {
  const btn = requiredElement("#batch-submit");
  btn.disabled = busy;
  btn.textContent = busy ? "导出中..." : "开始导出";
}

function batchShowProgress(show) {
  batchProgress.hidden = !show;
  batchResult.hidden = true;
  batchDownloadAll.disabled = true;
}

function batchUpdateProgress(job) {
  const pct = job.total_files > 0 ? Math.round((job.completed_files / job.total_files) * 100) : 0;
  batchProgressBar.style.width = `${pct}%`;
  batchProgressPct.textContent = `${pct}%`;
  batchProgressText.textContent = job.status === "running" ? "正在导出..." : 
    job.status === "completed" ? "完成" : job.status === "failed" ? "失败" : "准备中";
  
  batchFilesList.innerHTML = "";
  if (job.files && job.files.length) {
    for (const f of job.files) {
      const div = document.createElement("div");
      div.textContent = `✅ ${f.name} (${f.rows.toLocaleString("zh-CN")} 行)`;
      batchFilesList.append(div);
    }
  }
  
  if (job.status === "completed") {
    batchProgressText.textContent = "✅ 完成";
    batchShowResult(job);
  } else if (job.status === "failed") {
    batchProgressText.textContent = `❌ 失败: ${job.error || "未知错误"}`;
    batchStatus.textContent = `❌ 导出失败: ${job.error || "未知错误"}`;
    clearInterval(batchPollInterval);
    batchPollInterval = null;
  }
}

function batchShowResult(job) {
  batchProgress.hidden = true;
  batchResult.hidden = false;
  batchFileLinks.innerHTML = "";
  if (job.files && job.files.length) {
    for (const f of job.files) {
      const div = document.createElement("div");
      div.className = "flex items-center justify-between p-2 bg-slate-800/50 rounded";
      div.innerHTML = `<span>${f.name} (${f.rows.toLocaleString("zh-CN")} 行)</span>`;
      batchFileLinks.append(div);
    }
  }
  batchDownloadAll.disabled = false;
}

function batchPollJob(jobId) {
  batchPollInterval = setInterval(async () => {
    try {
      const response = await fetch(`/export/batch/${jobId}`);
      if (!response.ok) {
        batchStatus.textContent = "❌ 查询任务状态失败";
        clearInterval(batchPollInterval);
        return;
      }
      const job = await response.json();
      batchUpdateProgress(job);
      if (job.status === "completed" || job.status === "failed") {
        clearInterval(batchPollInterval);
        batchPollInterval = null;
        batchSetBusy(false);
      }
    } catch (err) {
      batchStatus.textContent = `❌ 轮询异常: ${err.message}`;
      clearInterval(batchPollInterval);
      batchPollInterval = null;
    }
  }, 2000);
}

batchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  batchSetBusy(true);
  batchStatus.textContent = "🚀 正在提交导出任务...";
  batchSummary.textContent = "";
  batchShowProgress(false);
  batchResult.hidden = true;

  try {
    const params = batchCurrentParams();
    const response = await fetch(`/export/batch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
    });
    if (!response.ok) {
      const err = await response.json();
      batchStatus.textContent = `❌ ${err.detail || "提交失败"}`;
      return;
    }
    const result = await response.json();
    if (!result.ok) {
      batchStatus.textContent = `❌ ${result.detail || "提交失败"}`;
      return;
    }
    batchJobId = result.job_id;
    if (result.mode === "async") {
      batchStatus.textContent = `⏳ 任务已提交 (${result.estimated_rows.toLocaleString("zh-CN")} 行预估)，正在后台处理...`;
      batchShowProgress(true);
      batchPollJob(batchJobId);
    } else {
      // 同步模式直接返回 ZIP，这里不处理
      batchStatus.textContent = "✅ 同步导出完成";
      batchSetBusy(false);
    }
  } catch (err) {
    batchStatus.textContent = `❌ 提交异常: ${err.message}`;
  } finally {
    if (!batchPollInterval) {
      batchSetBusy(false);
    }
  }
});

batchDownloadAll.addEventListener("click", async () => {
  if (!batchJobId) return;
  batchDownloadAll.disabled = true;
  batchDownloadAll.textContent = "下载中...";
  try {
    const response = await fetch(`/export/batch/${batchJobId}/download`);
    if (!response.ok) {
      batchStatus.textContent = "❌ 下载失败";
      return;
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `batch_export_${batchJobId}.zip`;
    link.click();
    URL.revokeObjectURL(url);
    batchStatus.textContent = "✅ 下载完成";
  } catch (err) {
    batchStatus.textContent = `❌ 下载异常: ${err.message}`;
  } finally {
    batchDownloadAll.disabled = false;
    batchDownloadAll.textContent = "下载全部 (ZIP)";
  }
});

const batchCancelBtn = requiredElement("#batch-cancel");
batchCancelBtn.addEventListener("click", () => {
  batchForm.reset();
  batchJobId = null;
  if (batchPollInterval) {
    clearInterval(batchPollInterval);
    batchPollInterval = null;
  }
  batchSetBusy(false);
  batchStatus.textContent = "";
  batchSummary.textContent = "";
  batchShowProgress(false);
  batchResult.hidden = true;
});

// 在 showPanel 中加载权重
const originalShowPanel = showPanel;
function showPanel(name) {
  originalShowPanel(name);
  if (name === "scoring") {
    void loadWeights();
  }
  if (name === "recommend") {
    void loadRecommendStates();
  }
  if (name === "history") {
    requiredElement("#hist-phone").value = "";
    histRows.replaceChildren();
    histPager.hidden = true;
    histSummary.textContent = "";
    historyStatus.textContent = "";
  }
  if (name === "preview") {
    // Reset preview form
    previewForm.reset();
    previewResults.hidden = true;
    requiredElement("#preview-score-chart").hidden = true;
    requiredElement("#preview-fields").hidden = true
    requiredElement("#preview-warnings").hidden = true;
    requiredElement("#preview-sample").hidden = true;
    previewSummary.textContent = "";
    previewStatus.textContent = "";
    previewData = null;
    previewConfirmBtn.disabled = true;
    previewConfirmBtn.textContent = "确认导入";
  }
  if (name === "tags") {
    // Reset tags form
    tagsFilterForm.reset();
    tagsRows.replaceChildren();
    tagsPager.hidden = true;
    tagsSummary.textContent = "";
    tagsStatus.textContent = "";
  }
  if (name === "batch") {
    // Reset batch form
    batchForm.reset();
    batchJobId = null;
    if (batchPollInterval) {
      clearInterval(batchPollInterval);
      batchPollInterval = null;
    }
    batchSetBusy(false);
    batchStatus.textContent = "";
    batchSummary.textContent = "";
    batchShowProgress(false);
    batchResult.hidden = true;
  }
}