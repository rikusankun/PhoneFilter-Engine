type PhoneRecord = {
  status: string;
  phone: string;
  name: string;
  age: number;
  gender: string;
  estimated_value: number;
  estimated_equity: number;
  last_sale_amount: number;
  last_sale_date: string;
  email: string;
  ownership_type: string;
  occupancy_type: string;
};

type LookupResult = {
  total: number;
  limit: number;
  profile?: string;
  profile_label?: string;
  rows: PhoneRecord[];
};

type Cell = { text: string; muted: boolean };

const COLUMN_KEYS: (keyof PhoneRecord)[] = [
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
];

const MONEY_KEYS = new Set<keyof PhoneRecord>([
  "estimated_value",
  "estimated_equity",
  "last_sale_amount",
]);

const PAGE_SIZE = 10;
const moneyFormat = new Intl.NumberFormat("en-US");

const EMPTY_MESSAGE = "🤷‍♂️ 没这号人，老板确认下号码？";
const ERROR_MESSAGE = "💥 后端小哥睡着了，快检查终端！";
const EXPORT_MESSAGE = "🚚 正在打包数据，请勿刷新页面...";
const SEARCH_LABEL = "🔍 正在大海捞针...";
const UPLOAD_MESSAGE = "📤 正在上传并处理...";
const BASE_UPLOAD_MESSAGE = "📤 正在疯狂吞吐底库数据，请勿关闭网页...";
const UPLOAD_OK = "✅ 处理成功！";

type MarkUploadResult = {
  ok?: boolean;
  ranked?: boolean;
  accepted?: number;
  new?: number;
  upgraded?: number;
  unchanged?: number;
  blocked?: number;
  removed_from_lower?: number;
  label?: string;
  priority?: string;
  refresh_stats?: boolean;
};

function requiredElement<T extends Element>(selector: string): T {
  const element = document.querySelector<T>(selector);
  if (!element) {
    throw new Error(`页面缺少 ${selector}`);
  }
  return element;
}

const form = requiredElement<HTMLFormElement>("#lookup-form");
const summary = requiredElement<HTMLElement>("#summary");
const tbody = requiredElement<HTMLTableSectionElement>("#rows");
const submitButton = requiredElement<HTMLButtonElement>("#submit");
const exportButton = requiredElement<HTMLButtonElement>("#export");
const pager = requiredElement<HTMLElement>("#pager");
const pagePrev = requiredElement<HTMLButtonElement>("#page-prev");
const pageNext = requiredElement<HTMLButtonElement>("#page-next");
const pageNumbers = requiredElement<HTMLElement>("#page-numbers");

let loadedRows: PhoneRecord[] = [];
let page = 1;

function inputValue(id: string): string {
  return requiredElement<HTMLInputElement>(id).value.trim();
}

function currentParams(): URLSearchParams {
  const params = new URLSearchParams();
  const phone = inputValue("#phone");
  const gender = inputValue("#gender");
  const ageMin = inputValue("#age-min");
  const ageMax = inputValue("#age-max");
  const profile = requiredElement<HTMLSelectElement>("#profile").value;
  if (phone) params.set("phone", phone);
  if (gender) params.set("gender", gender);
  if (ageMin) params.set("age_min", ageMin);
  if (ageMax) params.set("age_max", ageMax);
  params.set("profile", profile);
  return params;
}

function setBusy(busy: boolean): void {
  submitButton.disabled = busy;
  exportButton.disabled = busy;
}

function isBlank(value: string): boolean {
  return value.trim() === "";
}

function isUnknownOwner(row: PhoneRecord): boolean {
  return isBlank(row.name)
    && isBlank(row.gender)
    && isBlank(row.email)
    && isBlank(row.last_sale_date)
    && isBlank(row.ownership_type)
    && isBlank(row.occupancy_type)
    && row.age === 0
    && row.estimated_value === 0
    && row.estimated_equity === 0
    && row.last_sale_amount === 0;
}

function formatCell(row: PhoneRecord, key: keyof PhoneRecord): Cell {
  if (key === "name" && isUnknownOwner(row)) {
    return { text: "Unknown (未知号主)", muted: true };
  }
  if (key === "age") {
    return row.age === 0
      ? { text: "—", muted: true }
      : { text: String(row.age), muted: false };
  }
  if (MONEY_KEYS.has(key)) {
    const amount = Number(row[key]);
    return amount === 0
      ? { text: "—", muted: true }
      : { text: `$${moneyFormat.format(amount)}`, muted: false };
  }
  const text = String(row[key] ?? "").trim();
  return text === ""
    ? { text: "—", muted: true }
    : { text, muted: false };
}

function pageCount(): number {
  return Math.max(1, Math.ceil(loadedRows.length / PAGE_SIZE));
}

function renderPager(): void {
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

function statusTone(status: string): string {
  if (status === "触达无效") return "tag-red";
  if (status === "触达有效") return "tag-blue";
  if (status === "触达已开客") return "tag-green";
  return "tag-gray";
}

function renderStatus(status: string): HTMLSpanElement {
  const label = status.trim() || "未触达";
  const tag = document.createElement("span");
  tag.className = `tag ${statusTone(label)}`;
  tag.textContent = label;
  return tag;
}

function renderTable(): void {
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
      td.textContent = cell.text;
      if (cell.muted) {
        td.classList.add("muted");
      }
      tr.append(td);
    }
    tbody.append(tr);
  }
  renderPager();
}

function showResult(result: LookupResult): void {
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
  summary.textContent = `🎯 捞到了！共找到 ${result.total.toLocaleString("zh-CN")} 条记录${tier}，当前展示前 ${shown} 条。`;
  renderTable();
}

function clearResults(): void {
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
    showResult(await response.json() as LookupResult);
  } catch {
    summary.textContent = ERROR_MESSAGE;
  } finally {
    submitButton.textContent = "查询";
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

type EChartsInstance = {
  setOption: (option: object, notMerge?: boolean) => void;
  resize: () => void;
};

type EChartsApi = {
  init: (element: HTMLElement) => EChartsInstance;
};

type DashboardStats = {
  loading?: boolean;
  message?: string;
  error?: string;
  total_records: number;
  raw_rows: number;
  touched: number;
  touch_valid: number;
  touch_invalid: number;
  touch_opened: number;
  touch_undecided?: number;
  pool_total?: number;
  quality: { with_phone: number; with_name: number; with_email: number };
  pool?: {
    all: number;
    named: number;
    verified: number;
    blank_only: number;
    labels: Record<string, string>;
  };
  gender: Record<string, number>;
  age: { label: string; value: number }[];
  age_unknown: number;
  age_under18: number;
  exact: boolean;
  query_ms: number;
  updated_at: string;
  stale: boolean;
  cache_age_seconds: number;
};

let genderChart: EChartsInstance | null = null;
let ageChart: EChartsInstance | null = null;

function echartsApi(): EChartsApi | null {
  const value = (window as Window & { echarts?: EChartsApi }).echarts;
  return value ?? null;
}

const GENDER_ORDER: { name: string; color: string }[] = [
  { name: "Female", color: "#22d3ee" },
  { name: "Male", color: "#6366f1" },
  { name: "未知", color: "#475569" },
];
const countFormat = new Intl.NumberFormat("zh-CN");

function compact(value: number): string {
  if (value >= 1e8) return `${(value / 1e8).toFixed(1)}亿`;
  if (value >= 1e4) return `${Math.round(value / 1e4)}万`;
  return String(value);
}

function genderOption(data: DashboardStats | null): object {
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
        itemStyle: { color },
      })),
    }],
  };
}

function ageOption(data: DashboardStats | null): object {
  const buckets = data?.age ?? [];
  return {
    backgroundColor: "transparent",
    tooltip: { trigger: "axis" },
    grid: { left: 56, right: 12, top: 24, bottom: 28 },
    xAxis: {
      type: "category",
      data: buckets.map((bucket) => bucket.label),
      axisLabel: { color: "#94a3b8" },
      axisLine: { lineStyle: { color: "rgba(148,163,184,0.35)" } },
    },
    yAxis: {
      type: "value",
      axisLabel: { color: "#94a3b8", formatter: (value: number) => compact(value) },
      splitLine: { lineStyle: { color: "rgba(148,163,184,0.15)" } },
    },
    series: [{
      type: "bar",
      barWidth: 28,
      data: buckets.map((bucket) => bucket.value),
      itemStyle: {
        borderRadius: [8, 8, 0, 0],
        color: "#22d3ee",
      },
    }],
  };
}

function renderCharts(): void {
  const charts = echartsApi();
  if (!charts) return;

  const gender = charts.init(requiredElement("#chart-gender"));
  genderChart = gender;
  gender.setOption(genderOption(null));

  const age = charts.init(requiredElement("#chart-age"));
  ageChart = age;
  age.setOption(ageOption(null));

  window.addEventListener("resize", () => {
    gender.resize();
    age.resize();
  });
}

renderCharts();

const dashboardStatus = requiredElement<HTMLElement>("#dashboard-status");
const dashboardRefresh = requiredElement<HTMLButtonElement>("#dashboard-refresh");
const statTotal = requiredElement<HTMLElement>("#stat-total");
const statTouched = requiredElement<HTMLElement>("#stat-touched");
const statValid = requiredElement<HTMLElement>("#stat-valid");
const statInvalid = requiredElement<HTMLElement>("#stat-invalid");
const statOpened = requiredElement<HTMLElement>("#stat-opened");
const genderNote = requiredElement<HTMLElement>("#gender-note");
const ageNote = requiredElement<HTMLElement>("#age-note");
const funnelNote = requiredElement<HTMLElement>("#funnel-note");
const poolNote = requiredElement<HTMLElement>("#pool-note");

let statsLoading = false;

function setStat(node: HTMLElement, value: number): void {
  node.textContent = countFormat.format(value);
  node.title = `${value} 条`;
}

function applyDashboard(data: DashboardStats): void {
  if (data.pool) {
    const p = data.pool;
    const pct = p.all ? ((p.blank_only / p.all) * 100).toFixed(1) : "0.0";
    poolNote.textContent =
      `号码池口径：全量 ${countFormat.format(p.all)} · 有姓名 ${countFormat.format(p.named)} · ` +
      `完整档案 ${countFormat.format(p.verified)} · 纯号码空壳 ${countFormat.format(p.blank_only)}（${pct}%）。` +
      `看板总量是库存口径；reachable 只按质量筛（可能含已触达号码），生成待呼名单请用 untouched。`;
  }
  setStat(statTotal, data.total_records);
  setStat(statTouched, data.touched);
  setStat(statValid, data.touch_valid);
  setStat(statInvalid, data.touch_invalid ?? 0);
  setStat(statOpened, data.touch_opened);

  genderChart?.setOption(genderOption(data), true);
  ageChart?.setOption(ageOption(data), true);

  const unknownGender = data.gender?.["未知"] ?? 0;
  const genderPct = data.total_records
    ? ((unknownGender / data.total_records) * 100).toFixed(1)
    : "0.0";
  genderNote.textContent = `未知（空值 / 异常编码）${countFormat.format(unknownGender)} 条，占 ${genderPct}%`;
  ageNote.textContent =
    `另有年龄未填写 ${countFormat.format(data.age_unknown)} 条、` +
    `不满 18 岁 ${countFormat.format(data.age_under18)} 条，未计入图中`;
  const inv = data.touch_invalid ?? 0;
  const undecided = data.touch_undecided ?? 0;
  const undecidedText = undecided > 0
    ? ` · 结果未定 ${countFormat.format(undecided)} 个（已触达但没聊成，不算三类）`
    : "";
  if (data.touched === 0) {
    funnelNote.textContent = "触达类指标来自 number_pool / touch_results 表；尚未上传标记文件，当前为 0";
  } else {
    funnelNote.textContent =
      `已触达 ${countFormat.format(data.touched)} 个（触达池 ∪ 结果表去重）；` +
      `结果：有效 ${countFormat.format(data.touch_valid)} · ` +
      `无效 ${countFormat.format(inv)} · 开客 ${countFormat.format(data.touch_opened)}` +
      undecidedText;
  }

  const clock = data.updated_at ? data.updated_at.slice(11, 19) : "--:--:--";
  const flags: string[] = [];
  if (!data.exact) flags.push("FINAL 失败，已回退物理行统计");
  if (data.stale) flags.push("缓存已过期，后台刷新中");
  if (data.error) flags.push(data.error);
  dashboardStatus.textContent =
    `实时读取 ClickHouse · 更新于 ${clock} · 统计耗时 ${(data.query_ms / 1000).toFixed(1)}s` +
    (flags.length ? ` · ${flags.join(" / ")}` : "");
}

async function loadDashboard(force = false): Promise<void> {
  if (statsLoading) return;
  statsLoading = true;
  dashboardRefresh.disabled = true;
  if (force) dashboardStatus.textContent = "正在重新统计全表（约 5 秒）…";
  try {
    const response = await fetch(force ? "/stats?refresh=true" : "/stats", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data: DashboardStats = await response.json();
    if (data.loading) {
      dashboardStatus.textContent = "首次统计全表中，请稍候…";
      window.setTimeout(() => { void loadDashboard(); }, 1500);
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

dashboardRefresh.addEventListener("click", () => { void loadDashboard(true); });

const importStatus = requiredElement<HTMLElement>("#import-status");
const uploadButtons = [...document.querySelectorAll<HTMLButtonElement>("[data-upload]")];

function setUploading(busy: boolean): void {
  for (const button of uploadButtons) {
    button.disabled = busy;
  }
}

type UploadTotals = {
  ok: number;
  failed: number;
  failedNames: string[];
  accepted: number;
  new: number;
  upgraded: number;
  unchanged: number;
  blocked: number;
  removed_from_lower: number;
  label: string;
  ranked: boolean;
  refresh: boolean;
};

async function sendUpload(url: string, input: HTMLInputElement): Promise<void> {
  const files = Array.from(input.files ?? []);
  if (!files.length) {
    alert(url === "/upload_base" ? "请先选择 CSV 或 TXT 文件" : "请先选择 TXT、CSV 或 Excel 文件");
    return;
  }
  const fmt = (value: number): string => countFormat.format(value ?? 0);
  const totals: UploadTotals = {
    ok: 0, failed: 0, failedNames: [], accepted: 0,
    new: 0, upgraded: 0, unchanged: 0, blocked: 0,
    removed_from_lower: 0, label: "", ranked: false, refresh: false,
  };
  setUploading(true);
  try {
    // 串行上传：底库文件动辄几十 MB，并发会把内存和 ClickHouse parts 一起打爆。
    // 每个文件单独裁决，失败只记下来继续下一个，不让一个坏文件毁掉整批。
    for (let index = 0; index < files.length; index += 1) {
      const file = files[index];
      importStatus.textContent = `📤 正在上传 ${index + 1}/${files.length}：${file.name}`;
      const body = new FormData();
      body.append("file", file);
      try {
        const response = await fetch(url, { method: "POST", body });
        if (!response.ok) {
          let detail = `HTTP ${response.status}`;
          try {
            const payload = await response.json() as { detail?: string };
            if (typeof payload.detail === "string" && payload.detail) detail = payload.detail;
          } catch {
            detail = ERROR_MESSAGE;
          }
          throw new Error(detail);
        }
        const payload = await response.json() as MarkUploadResult;
        totals.ok += 1;
        totals.accepted += Number(payload.accepted ?? 0);
        if (payload.label) totals.label = payload.label;
        if (payload.ranked) {
          totals.ranked = true;
          totals.refresh = true;
          totals.new += Number(payload.new ?? 0);
          totals.upgraded += Number(payload.upgraded ?? 0);
          totals.unchanged += Number(payload.unchanged ?? 0);
          totals.blocked += Number(payload.blocked ?? 0);
          totals.removed_from_lower += Number(payload.removed_from_lower ?? 0);
        } else if (payload.refresh_stats) {
          totals.refresh = true;
        }
      } catch (error) {
        totals.failed += 1;
        const reason = error instanceof Error ? error.message : String(error);
        totals.failedNames.push(`${file.name}：${reason}`);
      }
    }
  } finally {
    setUploading(false);
    importStatus.textContent = "";
  }

  if (!totals.label) totals.label = url === "/upload_base" ? "底库" : "已触达";
  const lines = [`批量上传完成：${fmt(totals.ok)} 个成功 / ${fmt(totals.failed)} 个失败`];
  if (totals.ranked) {
    lines.push(
      `${totals.label}：写入 ${fmt(totals.accepted)} 个（新增 ${fmt(totals.new)} · 升级 ${fmt(totals.upgraded)}）`,
    );
    lines.push(
      `已是本类 ${fmt(totals.unchanged)} 个 · 被更高类别拦截 ${fmt(totals.blocked)} 个`,
    );
    lines.push(`已从低类别剔除 ${fmt(totals.removed_from_lower)} 个（三类严格互斥）`);
  } else {
    lines.push(`${totals.label}：写入 ${fmt(totals.accepted)} 个`);
  }
  if (totals.failed) {
    const preview = totals.failedNames.slice(0, 5).join("；");
    lines.push(
      `失败文件：${preview}${totals.failedNames.length > 5 ? ` 等 ${totals.failedNames.length} 个` : ""}`,
    );
  }
  alert(lines.join("\n"));
  input.value = "";
  // 整批结束只强制刷新一次看板，避免每个文件都触发一次 10 秒级全表聚合。
  if (totals.refresh && totals.ok) void loadDashboard(true);
}

for (const button of uploadButtons) {
  button.addEventListener("click", () => {
    const selector = button.dataset.upload;
    const url = button.dataset.url;
    if (!selector || !url) return;
    void sendUpload(url, requiredElement<HTMLInputElement>(selector));
  });
}

const panels: Record<string, HTMLElement> = {
  dashboard: requiredElement("#panel-dashboard"),
  lookup: requiredElement("#panel-lookup"),
  import: requiredElement("#panel-import"),
};
const tabButtons = [...document.querySelectorAll<HTMLButtonElement>("[data-tab]")];

function showPanel(name: string): void {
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
    });
    void loadDashboard();
  }
}

for (const button of tabButtons) {
  button.addEventListener("click", () => {
    const name = button.dataset.tab;
    if (!name || !(name in panels)) return;
    showPanel(name);
  });
}

showPanel("dashboard");

// 看板可见时每分钟顺带刷新一次（后端有 60s 缓存，命中即秒回）。
window.setInterval(() => {
  if (!panels.dashboard.hidden) void loadDashboard();
}, 60_000);
