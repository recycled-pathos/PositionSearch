/**
 * KunstTech Jobs — Style B (2001 Net.Art / Minimal HTML)
 * Strictly relative data paths (./data/...) and XSS-safe DOM construction.
 */

const CORE_COUNTRIES = ["DE", "DK", "SE", "NO", "FI", "CA"];
const EXPANSION_COUNTRIES = ["US", "KR"];
const KNOWN_TAB_COUNTRIES = new Set([...CORE_COUNTRIES, ...EXPANSION_COUNTRIES]);

const COUNTRY_LABELS = {
  all: "All",
  DE: "Germany",
  DK: "Denmark",
  SE: "Sweden",
  NO: "Norway",
  FI: "Finland",
  CA: "Canada",
  US: "United States",
  KR: "South Korea",
  AT: "Austria",
  CH: "Switzerland",
  NL: "Netherlands",
  GB: "United Kingdom",
  FR: "France",
  OTHER: "Other / Intl",
};

function countryBucket(code) {
  const norm = String(code || "DE").toUpperCase();
  return KNOWN_TAB_COUNTRIES.has(norm) ? norm : "OTHER";
}

function getVisibleCountryOrder(tab = state.tab) {
  if (tab === "universities") {
    return ["all", ...CORE_COUNTRIES];
  }
  const activeJobs = getBaseEligibleJobs("all", false);
  const present = new Set(activeJobs.map((j) => countryBucket(j.country)));
  const order = ["all", ...CORE_COUNTRIES];
  for (const code of EXPANSION_COUNTRIES) {
    if (present.has(code) || state.country === code) {
      order.push(code);
    }
  }
  if (present.has("OTHER") || state.country === "OTHER") {
    order.push("OTHER");
  }
  return order;
}

const COUNTRY_LANG = {
  DE: "de",
  DK: "da",
  SE: "sv",
  NO: "nb",
  FI: "fi",
  CA: "fr",
};

const CATEGORY_LABELS = {
  new_media_art: "New Media Art",
  creative_tech: "Creative Tech",
  electronics_workshops: "Workshops & Labs",
  ai_in_art: "AI in Art",
  tech_and_design: "Tech & Design",
};

const ROLE_LABELS = {
  professorship: "Professorship",
  academic_artistic_staff: "Staff/Research",
  workshop_lab: "Workshop/Lab",
  lecturer: "Lecturer/LfbA",
  student_assistant: "Student/SHK",
  other: "Position",
};

const TIER_LABELS = {
  public_art_uni: "Public Art Uni",
  film_design_uni: "Film & Design",
  private_art_uni: "Private Art",
  fh_design_media: "Design/Media Faculty",
  music_sound_uni: "Music & Sound",
  proactive_institute: "Proactive / Institute",
};

const SUPPORTS_UNTIL_FOUND =
  typeof HTMLElement !== "undefined" && "onbeforematch" in HTMLElement.prototype;

const TRIAGE_STORAGE_KEY = "kunsttech-triage-v1";
const COMPACT_STORAGE_KEY = "kunsttech-compact";
const PRIMARY_TABS = ["positions", "saved", "applied", "hidden", "fitmap", "universities", "agent"];
const TRIAGE_TABS = new Set(["saved", "applied", "hidden"]);
const SVG_NS = "http://www.w3.org/2000/svg";
const UNI_ISSUE_STATUSES = new Set([
  "http_error",
  "js_shell",
  "site_maintenance",
  "cached_fallback",
  "fallback_url_used",
]);
const OBVIOUS_NOISE_RE =
  /\b(non-job|informational page|directory page|navigation|news stub|privacy policy|imprint|impressum|pure hr|hr\/|payroll|accounting|finance|budget administration|drittmittel|legal\/|justiziariat|data protection|chancellor|kanzler|verwaltungsleitung|custodial|cleaning|janitor|janitorial|hvac|heating technician|building facilities|facility management|cafm|canteen|cafeteria|catering|hospitality|housekeeping|security guard|secretarial|receptionist|clinical medicine|nursing|taxation|corporate law)\b/i;

const state = {
  jobsData: null,
  statusData: null,
  agentLog: null,
  country: "all",
  tab: "positions",
  q: "",
  category: "all",
  role: "all",
  source: "all",
  tier: "all",
  bundesland: "all",
  sort: "relevance",
  unseenOnly: false,
  urgentOnly: false,
  compact: false,
  showStudents: false,
  showBorderline: false,
  hideExpired: true,
  uniQuery: "",
  uniTier: "all",
  uniIssuesOnly: false,
  uniFixesOnly: false,
  fitIncludePhd: true,
  fitHideApplied: false,
  selectedFitJobId: null,
  auditRejQuery: "",
  auditRejUni: "all",
  auditHideNoise: true,
  focusedIndex: -1,
  renderedJobs: [],
  triage: { saved: {}, applied: {}, hidden: {}, lastSeenAt: null },
};

const els = {
  colorSchemeMeta: document.querySelector('meta[name="color-scheme"]'),
  pipelineBanner: document.getElementById("pipeline-banner"),
  statBtnMatched: document.getElementById("stat-btn-matched"),
  statBtnNew: document.getElementById("stat-btn-new"),
  statBtnProactive: document.getElementById("stat-btn-proactive"),
  statBtnUrgent: document.getElementById("stat-btn-urgent"),
  statMatched: document.getElementById("stat-matched"),
  statNew: document.getElementById("stat-new"),
  statProactive: document.getElementById("stat-proactive"),
  statUrgent: document.getElementById("stat-urgent"),
  statUnis: document.getElementById("stat-unis"),
  statUpdated: document.getElementById("stat-updated"),
  statClassifier: document.getElementById("stat-classifier"),
  compactToggle: document.getElementById("compact-toggle"),
  themeToggle: document.getElementById("theme-toggle"),
  countryTabs: document.getElementById("country-tabs"),
  viewTabs: document.getElementById("view-tabs"),
  tabBtnPositions: document.getElementById("tab-btn-positions"),
  tabBtnSaved: document.getElementById("tab-btn-saved"),
  tabBtnApplied: document.getElementById("tab-btn-applied"),
  tabBtnHidden: document.getElementById("tab-btn-hidden"),
  tabBtnFitmap: document.getElementById("tab-btn-fitmap"),
  tabBtnUniversities: document.getElementById("tab-btn-universities"),
  tabBtnAgent: document.getElementById("tab-btn-agent"),
  tabCountPositions: document.getElementById("tab-count-positions"),
  tabCountSaved: document.getElementById("tab-count-saved"),
  tabCountApplied: document.getElementById("tab-count-applied"),
  tabCountHidden: document.getElementById("tab-count-hidden"),
  tabCountFitmap: document.getElementById("tab-count-fitmap"),
  tabCountUniversities: document.getElementById("tab-count-universities"),
  tabCountAgent: document.getElementById("tab-count-agent"),
  panelPositions: document.getElementById("panel-positions"),
  panelFitmap: document.getElementById("panel-fitmap"),
  panelUniversities: document.getElementById("panel-universities"),
  panelAgent: document.getElementById("panel-agent"),
  searchInput: document.getElementById("search-input"),
  resetBtn: document.getElementById("reset-filters"),
  categoryPills: document.getElementById("category-pills"),
  filterRole: document.getElementById("filter-role"),
  filterSource: document.getElementById("filter-source"),
  filterTier: document.getElementById("filter-tier"),
  filterState: document.getElementById("filter-state"),
  moreFilters: document.getElementById("more-filters"),
  moreFiltersCount: document.getElementById("more-filters-count"),
  sortSelect: document.getElementById("sort-select"),
  toggleUnseen: document.getElementById("toggle-unseen"),
  toggleUrgent: document.getElementById("toggle-urgent"),
  toggleStudents: document.getElementById("toggle-students"),
  toggleBorderline: document.getElementById("toggle-borderline"),
  toggleHideExpired: document.getElementById("toggle-hide-expired"),
  btnMarkSeen: document.getElementById("btn-mark-seen"),
  btnTriageExport: document.getElementById("btn-triage-export"),
  btnTriageImport: document.getElementById("btn-triage-import"),
  triageImportInput: document.getElementById("triage-import-input"),
  seedBanner: document.getElementById("seed-banner"),
  resultsMeta: document.getElementById("results-meta"),
  jobsList: document.getElementById("jobs-list"),
  emptyState: document.getElementById("empty-state"),
  emptyStateMessage: document.getElementById("empty-state-message"),
  uniSearchInput: document.getElementById("uni-search-input"),
  uniTierFilter: document.getElementById("uni-tier-filter"),
  uniIssuesOnly: document.getElementById("uni-issues-only"),
  uniFixesOnly: document.getElementById("uni-fixes-only"),
  uniFixCount: document.getElementById("uni-fix-count"),
  btnCopyFixes: document.getElementById("btn-copy-fixes"),
  healthSummary: document.getElementById("health-summary"),
  uniTableBody: document.getElementById("uni-table-body"),
  fitmapSearch: document.getElementById("fitmap-search"),
  fitmapRole: document.getElementById("fitmap-role"),
  fitmapSource: document.getElementById("fitmap-source"),
  fitmapUnseen: document.getElementById("fitmap-unseen"),
  fitmapUrgent: document.getElementById("fitmap-urgent"),
  fitmapBorderline: document.getElementById("fitmap-borderline"),
  fitmapPhd: document.getElementById("fitmap-phd"),
  fitmapStudents: document.getElementById("fitmap-students"),
  fitmapHideApplied: document.getElementById("fitmap-hide-applied"),
  fitmapMeta: document.getElementById("fitmap-meta"),
  fitmapStage: document.getElementById("fitmap-stage"),
  fitmapSvg: document.getElementById("fitmap-svg"),
  fitmapTooltip: document.getElementById("fitmap-tooltip"),
  fitmapInspector: document.getElementById("fitmap-inspector"),
  fitmapTopCount: document.getElementById("fitmap-top-count"),
  fitmapTopEmpty: document.getElementById("fitmap-top-empty"),
  fitmapTopWrap: document.getElementById("fitmap-top-wrap"),
  fitmapTopBody: document.getElementById("fitmap-top-body"),
  agentUnavailable: document.getElementById("agent-unavailable"),
  agentSummary: document.getElementById("agent-summary"),
  auditPendingCount: document.getElementById("audit-pending-count"),
  auditPendingEmpty: document.getElementById("audit-pending-empty"),
  auditPendingWrap: document.getElementById("audit-pending-wrap"),
  auditPendingBody: document.getElementById("audit-pending-body"),
  auditRejCount: document.getElementById("audit-rej-count"),
  auditRejSearch: document.getElementById("audit-rej-search"),
  auditRejUni: document.getElementById("audit-rej-uni"),
  auditHideNoise: document.getElementById("audit-hide-noise"),
  auditRejMeta: document.getElementById("audit-rej-meta"),
  auditRejEmpty: document.getElementById("audit-rej-empty"),
  auditRejWrap: document.getElementById("audit-rej-wrap"),
  auditRejBody: document.getElementById("audit-rej-body"),
  auditRunsCount: document.getElementById("audit-runs-count"),
  auditRunsEmpty: document.getElementById("audit-runs-empty"),
  auditRunsWrap: document.getElementById("audit-runs-wrap"),
  auditRunsBody: document.getElementById("audit-runs-body"),
  auditCovCount: document.getElementById("audit-cov-count"),
  auditCovMeta: document.getElementById("audit-cov-meta"),
  auditCovEmpty: document.getElementById("audit-cov-empty"),
  auditCovWrap: document.getElementById("audit-cov-wrap"),
  auditCovBody: document.getElementById("audit-cov-body"),
};

function safeHttpsUrl(url) {
  if (typeof url !== "string") return null;
  const trimmed = url.trim();
  if (!trimmed.startsWith("https://")) return null;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function setPanelHidden(panel, hidden) {
  if (!hidden) {
    panel.removeAttribute("hidden");
    return;
  }
  if (SUPPORTS_UNTIL_FOUND) {
    panel.setAttribute("hidden", "until-found");
  } else {
    panel.hidden = true;
  }
}

function isNewWithin48h(isoString) {
  if (!isoString) return false;
  const ts = Date.parse(isoString);
  if (Number.isNaN(ts)) return false;
  return Date.now() - ts <= 48 * 60 * 60 * 1000;
}

function isUnseenJob(job) {
  const firstSeen = job && job.first_seen;
  if (!firstSeen) return false;
  if (state.triage && state.triage.lastSeenAt) {
    const jobTs = Date.parse(firstSeen);
    const seenTs = Date.parse(state.triage.lastSeenAt);
    if (!Number.isNaN(jobTs) && !Number.isNaN(seenTs)) {
      return jobTs > seenTs;
    }
  }
  return isNewWithin48h(firstSeen);
}

function isUrgentJob(job) {
  if (!job || !job.deadline) return false;
  const days = daysUntilDeadline(job.deadline);
  return days !== null && days >= 0 && days <= 14;
}

function normalizeTriagePayload(raw) {
  const cleanMap = (obj) => {
    const out = {};
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) return out;
    for (const [k, v] of Object.entries(obj)) {
      if (typeof k === "string" && k.length > 0 && k.length <= 64) {
        out[k] = typeof v === "string" ? v.slice(0, 40) : new Date().toISOString();
      }
    }
    return out;
  };
  const lastSeen =
    raw && typeof raw.lastSeenAt === "string" && !Number.isNaN(Date.parse(raw.lastSeenAt))
      ? raw.lastSeenAt
      : null;
  return {
    saved: cleanMap(raw && raw.saved),
    applied: cleanMap(raw && raw.applied),
    hidden: cleanMap(raw && raw.hidden),
    lastSeenAt: lastSeen,
  };
}

function readStoredTriage() {
  try {
    const raw = localStorage.getItem(TRIAGE_STORAGE_KEY);
    return raw ? normalizeTriagePayload(JSON.parse(raw)) : normalizeTriagePayload(null);
  } catch {
    return normalizeTriagePayload(null);
  }
}

function writeStoredTriage() {
  try {
    localStorage.setItem(TRIAGE_STORAGE_KEY, JSON.stringify(state.triage));
  } catch {
    /* Storage blocked; triage state still works in-memory for this session. */
  }
}

function toggleTriageFlag(bucket, jobId) {
  if (!jobId || !state.triage[bucket]) return;
  const nowIso = new Date().toISOString();
  if (state.triage[bucket][jobId]) {
    delete state.triage[bucket][jobId];
  } else {
    state.triage[bucket][jobId] = nowIso;
    if (bucket === "hidden") {
      delete state.triage.saved[jobId];
    } else if (bucket === "saved" || bucket === "applied") {
      delete state.triage.hidden[jobId];
    }
  }
  writeStoredTriage();
  renderHeaderStats();
  renderPositions();
  if (state.tab === "fitmap") renderFitMap();
}

function markAllSeen() {
  state.triage.lastSeenAt = new Date().toISOString();
  writeStoredTriage();
  renderHeaderStats();
  renderPositions();
  if (state.tab === "fitmap") renderFitMap();
}

function exportTriageJson() {
  const payload = JSON.stringify(
    {
      version: 1,
      exportedAt: new Date().toISOString(),
      ...state.triage,
    },
    null,
    2
  );
  const blob = new Blob([payload], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `kunsttech-triage-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function readStoredCompact() {
  try {
    return localStorage.getItem(COMPACT_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

function applyCompact(compact) {
  state.compact = Boolean(compact);
  els.jobsList.classList.toggle("is-compact", state.compact);
  if (els.compactToggle) {
    els.compactToggle.setAttribute("aria-pressed", String(state.compact));
    els.compactToggle.textContent = state.compact ? "[Full]" : "[Compact]";
  }
  try {
    if (state.compact) localStorage.setItem(COMPACT_STORAGE_KEY, "1");
    else localStorage.removeItem(COMPACT_STORAGE_KEY);
  } catch {
    /* ignore */
  }
}

function daysUntilDeadline(deadlineIso) {
  if (!deadlineIso) return null;
  if (typeof Temporal !== "undefined" && Temporal.PlainDate && Temporal.Now) {
    try {
      const target = Temporal.PlainDate.from(deadlineIso);
      const today = Temporal.Now.plainDateISO();
      return today.until(target, { largestUnit: "day" }).days;
    } catch {
      return null;
    }
  }
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(deadlineIso);
  if (!match) return null;
  const now = new Date();
  const todayUtc = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const targetUtc = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return Math.round((targetUtc - todayUtc) / 86_400_000);
}

function formatDeadlineDate(isoDate) {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return isoDate || "";
  return isoDate;
}

function normalizeTitleForCompare(str) {
  return String(str || "")
    .toLowerCase()
    .replace(/\([^)]*\)/g, " ")
    .replace(/[^a-z0-9äöüßæøå]+/g, " ")
    .trim();
}

function shouldShowOriginalTitle(origTitle, translatedTitle, country) {
  if (!translatedTitle) return false;
  const normOrig = normalizeTitleForCompare(origTitle);
  const normEn = normalizeTitleForCompare(translatedTitle);
  if (!normOrig || !normEn || normOrig === normEn) return false;
  if (normOrig.startsWith(normEn) || normEn.startsWith(normOrig)) return false;
  // US, UK, and KR (strictly English-only) postings do not need a duplicate "original" subtitle
  if (country === "US" || country === "GB" || country === "KR") return false;
  return true;
}

const LOCAL_TS_FORMATTER = (() => {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZoneName: "short",
    });
  } catch {
    return null;
  }
})();

function formatTimestamp(isoString) {
  if (!isoString) return "—";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return isoString;
  if (LOCAL_TS_FORMATTER) {
    try {
      const parts = {};
      for (const p of LOCAL_TS_FORMATTER.formatToParts(dt)) {
        if (p.type !== "literal") parts[p.type] = p.value;
      }
      if (parts.year && parts.month && parts.day && parts.hour && parts.minute) {
        const tz = parts.timeZoneName ? ` ${parts.timeZoneName}` : "";
        return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}${tz}`;
      }
    } catch {
      /* Fall back to UTC formatting below */
    }
  }
  return dt.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

function readStoredInvert() {
  try {
    return localStorage.getItem("kunsttech-invert") === "1";
  } catch {
    return document.documentElement.dataset.theme === "dark";
  }
}

function writeStoredInvert(inverted) {
  try {
    if (inverted) {
      localStorage.setItem("kunsttech-invert", "1");
    } else {
      localStorage.removeItem("kunsttech-invert");
    }
  } catch {
    /* Storage blocked; theme still applies in-memory for this session. */
  }
}

function applyInvert(inverted) {
  if (els.colorSchemeMeta) {
    els.colorSchemeMeta.content = inverted ? "dark" : "light";
  }
  if (inverted) {
    document.documentElement.dataset.theme = "dark";
  } else {
    delete document.documentElement.dataset.theme;
  }
  els.themeToggle.setAttribute("aria-pressed", String(inverted));
  els.themeToggle.textContent = inverted ? "[Standard]" : "[Invert]";
}

function initTheme() {
  applyInvert(readStoredInvert());
  els.themeToggle.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme !== "dark";
    writeStoredInvert(next);
    applyInvert(next);
  });
  window.addEventListener("storage", (event) => {
    if (event.key === "kunsttech-invert" || event.key === null) {
      applyInvert(event.newValue === "1");
    }
    if (event.key === COMPACT_STORAGE_KEY || event.key === null) {
      applyCompact(readStoredCompact());
    }
    if (event.key === TRIAGE_STORAGE_KEY || event.key === null) {
      state.triage = readStoredTriage();
      renderHeaderStats();
      renderPositions();
    }
  });
}

function readStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const rawCountry = (params.get("country") || "").toUpperCase();
  if (rawCountry === "ALL" || rawCountry === "OTHER" || KNOWN_TAB_COUNTRIES.has(rawCountry)) {
    state.country = rawCountry === "ALL" ? "all" : rawCountry;
  }
  const rawTab = params.get("tab") || "";
  if (PRIMARY_TABS.includes(rawTab)) state.tab = rawTab;
  if (params.has("q")) state.q = params.get("q") || "";
  if (params.has("cat")) state.category = params.get("cat") || "all";
  if (params.has("role")) state.role = params.get("role") || "all";
  if (params.has("source")) {
    const src = params.get("source") || "all";
    if (src === "monitored" || src === "proactive_discovery") state.source = src;
  }
  if (params.has("tier")) state.tier = params.get("tier") || "all";
  if (params.has("state")) state.bundesland = params.get("state") || "all";
  if (params.has("sort")) state.sort = params.get("sort") || "relevance";
  if (params.get("unseen") === "1") state.unseenOnly = true;
  if (params.get("urgent") === "1") state.urgentOnly = true;
  if (params.get("students") === "1") state.showStudents = true;
  if (params.get("borderline") === "1") state.showBorderline = true;
  if (params.get("expired") === "1") state.hideExpired = false;

  if (state.role === "student_assistant") {
    state.showStudents = true;
  }
}

// Controls inside "More filters" that differ from their defaults
function countFoldedFilters() {
  return [
    state.role !== "all",
    state.source !== "all",
    state.tier !== "all",
    state.bundesland !== "all",
    state.unseenOnly,
    state.urgentOnly,
    state.showBorderline,
    state.showStudents,
    !state.hideExpired,
  ].filter(Boolean).length;
}

function renderMoreFiltersCount() {
  if (!els.moreFiltersCount) return;
  const active = countFoldedFilters();
  els.moreFiltersCount.textContent = active ? ` (${active} active)` : "";
}

// On phones the link rows scroll sideways; keep the selected link in view
function revealSelected(row, selector) {
  const selected = row && row.scrollWidth > row.clientWidth ? row.querySelector(selector) : null;
  if (!selected) return;
  const box = row.getBoundingClientRect();
  const item = selected.getBoundingClientRect();
  if (item.left < box.left || item.right > box.right) {
    row.scrollLeft += item.left - box.left - (box.width - item.width) / 2;
  }
}

function syncControlsFromState() {
  els.searchInput.value = state.q;
  els.filterRole.value = state.role;
  if (els.filterSource) els.filterSource.value = state.source;
  els.filterTier.value = state.tier;
  els.filterState.value = state.bundesland;
  els.sortSelect.value = state.sort;
  if (els.toggleUnseen) els.toggleUnseen.checked = state.unseenOnly;
  if (els.toggleUrgent) els.toggleUrgent.checked = state.urgentOnly;
  els.toggleStudents.checked = state.showStudents;
  els.toggleBorderline.checked = state.showBorderline;
  els.toggleHideExpired.checked = state.hideExpired;
  if (els.fitmapSearch) els.fitmapSearch.value = state.q;
  if (els.fitmapRole) els.fitmapRole.value = state.role;
  if (els.fitmapSource) els.fitmapSource.value = state.source;
  if (els.fitmapUnseen) els.fitmapUnseen.checked = state.unseenOnly;
  if (els.fitmapUrgent) els.fitmapUrgent.checked = state.urgentOnly;
  if (els.fitmapBorderline) els.fitmapBorderline.checked = state.showBorderline;
  if (els.fitmapPhd) els.fitmapPhd.checked = state.fitIncludePhd;
  if (els.fitmapStudents) els.fitmapStudents.checked = state.showStudents;
  if (els.fitmapHideApplied) els.fitmapHideApplied.checked = state.fitHideApplied;
  switchTab(state.tab, false);
}

function writeStateToUrl() {
  const params = new URLSearchParams();
  if (state.country !== "all") params.set("country", state.country);
  if (state.tab !== "positions") params.set("tab", state.tab);
  if (state.q.trim()) params.set("q", state.q.trim());
  if (state.category !== "all") params.set("cat", state.category);
  if (state.role !== "all") params.set("role", state.role);
  if (state.source !== "all") params.set("source", state.source);
  if (state.tier !== "all") params.set("tier", state.tier);
  if (state.bundesland !== "all") params.set("state", state.bundesland);
  if (state.sort !== "relevance") params.set("sort", state.sort);
  if (state.unseenOnly) params.set("unseen", "1");
  if (state.urgentOnly) params.set("urgent", "1");
  if (state.showStudents) params.set("students", "1");
  if (state.showBorderline) params.set("borderline", "1");
  if (!state.hideExpired) params.set("expired", "1");

  const qs = params.toString();
  const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  window.history.replaceState(null, "", nextUrl);
}

function switchTab(tabName, updateUrl = true) {
  state.tab = PRIMARY_TABS.includes(tabName) ? tabName : "positions";
  state.focusedIndex = -1;
  const isUnis = state.tab === "universities";
  const isAgent = state.tab === "agent";
  const isFitmap = state.tab === "fitmap";
  const isTriage = TRIAGE_TABS.has(state.tab);
  if (isUnis && state.country !== "all" && !CORE_COUNTRIES.includes(state.country)) {
    state.country = "all";
  }

  const tabButtons = [
    [els.tabBtnPositions, "positions"],
    [els.tabBtnSaved, "saved"],
    [els.tabBtnApplied, "applied"],
    [els.tabBtnHidden, "hidden"],
    [els.tabBtnFitmap, "fitmap"],
    [els.tabBtnUniversities, "universities"],
    [els.tabBtnAgent, "agent"],
  ];
  for (const [btn, name] of tabButtons) {
    if (!btn) continue;
    const active = state.tab === name;
    btn.setAttribute("aria-selected", String(active));
    btn.tabIndex = active ? 0 : -1;
  }

  setPanelHidden(els.panelPositions, isUnis || isAgent || isFitmap);
  if (els.panelFitmap) setPanelHidden(els.panelFitmap, !isFitmap);
  setPanelHidden(els.panelUniversities, !isUnis);
  if (els.panelAgent) setPanelHidden(els.panelAgent, !isAgent);

  // Country tabs apply to Open Positions, Fit Map, and Universities; Saved/Applied/Hidden/Agent are cross-country
  if (els.countryTabs) {
    els.countryTabs.hidden = isTriage || isAgent;
  }

  if (isUnis) {
    renderCountryTabs();
    renderUniversities();
  } else if (isAgent) {
    renderAgentAudit();
  } else if (isFitmap) {
    renderCountryTabs();
    renderFitMap();
  } else {
    renderHeaderStats();
    renderPositions();
  }
  revealSelected(els.viewTabs, '[aria-selected="true"]');
  if (updateUrl) writeStateToUrl();
}

function selectCountry(code, updateUrl = true) {
  const valid = code === "all" || code === "OTHER" || KNOWN_TAB_COUNTRIES.has(code);
  state.country = valid ? code : "all";
  state.bundesland = "all";
  populateStateDropdown(
    (state.statusData && state.statusData.universities) || [],
    (state.jobsData && state.jobsData.jobs) || []
  );
  renderCountryTabs();
  renderPositions();
  renderFitMap();
  renderUniversities();
  if (updateUrl) writeStateToUrl();
}

function populateStateDropdown(universities, jobs = []) {
  const scopedStates = [];
  for (const u of universities || []) {
    const bucket = countryBucket(u.country);
    if ((state.country === "all" || bucket === state.country) && u.state) {
      scopedStates.push(u.state);
    }
  }
  for (const j of jobs || []) {
    const bucket = countryBucket(j.country);
    if ((state.country === "all" || bucket === state.country) && j.state) {
      scopedStates.push(j.state);
    }
  }
  const states = Array.from(new Set(scopedStates)).toSorted((a, b) => a.localeCompare(b, "en"));

  const allOpt = el("option", "", "All regions");
  allOpt.value = "all";
  const options = [
    allOpt,
    ...states.map((st) => {
      const opt = el("option", "", st);
      opt.value = st;
      return opt;
    }),
  ];
  els.filterState.replaceChildren(...options);

  if (states.includes(state.bundesland)) {
    els.filterState.value = state.bundesland;
  } else {
    state.bundesland = "all";
  }
}

function getBaseEligibleJobs(countryFilter = state.country, includeHidden = false) {
  const all = (state.jobsData && state.jobsData.jobs) || [];
  return all.filter((job) => {
    const bucket = countryBucket(job.country);
    if (countryFilter !== "all" && bucket !== countryFilter) return false;
    if (!state.showBorderline && job.status_tier !== "matched") return false;
    if (!state.showStudents && job.is_student_role) return false;
    if (state.hideExpired && job.deadline) {
      const days = daysUntilDeadline(job.deadline);
      if (days !== null && days < 0) return false;
    }
    if (!includeHidden && state.triage.hidden[job.job_id]) {
      return false;
    }
    return true;
  });
}

function getJobsForActiveTab() {
  const all = (state.jobsData && state.jobsData.jobs) || [];
  if (state.tab === "saved") {
    return all.filter((job) => Boolean(state.triage.saved[job.job_id]));
  }
  if (state.tab === "applied") {
    return all.filter((job) => Boolean(state.triage.applied[job.job_id]));
  }
  if (state.tab === "hidden") {
    return all.filter((job) => Boolean(state.triage.hidden[job.job_id]));
  }
  return getBaseEligibleJobs(state.country, false);
}

function getFilteredJobs() {
  const query = state.q.trim().toLowerCase();
  const base = getJobsForActiveTab();
  const filtered = base.filter((job) => {
    if (state.unseenOnly && !isUnseenJob(job)) {
      return false;
    }
    if (state.source !== "all") {
      const src = job.source === "proactive_discovery" ? "proactive_discovery" : "monitored";
      if (src !== state.source) return false;
    }
    if (state.urgentOnly && !isUrgentJob(job)) {
      return false;
    }
    if (state.category !== "all" && !(job.categories || []).includes(state.category)) {
      return false;
    }
    if (state.role !== "all" && job.role_type !== state.role) {
      return false;
    }
    if (state.tier !== "all" && job.tier !== state.tier) {
      return false;
    }
    if (state.bundesland !== "all" && job.state !== state.bundesland) {
      return false;
    }
    if (query) {
      const jobCountry = job.country || "DE";
      const haystack = [
        job.title,
        job.title_en,
        job.university_name,
        job.university_short,
        jobCountry,
        COUNTRY_LABELS[jobCountry],
        job.city,
        job.state,
        job.summary_en,
        job.fit_note,
        job.discovery_rationale,
        job.source === "proactive_discovery" ? "proactive" : "monitored",
        job.snippet,
        ...(job.matched_keywords || []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      if (!haystack.includes(query)) return false;
    }
    return true;
  });

  return filtered.toSorted((a, b) => {
    if (state.sort === "combined") {
      const ca = getCombinedScore(a);
      const cb = getCombinedScore(b);
      if (cb !== ca) return cb - ca;
      return getJobFitInfo(b).score - getJobFitInfo(a).score;
    }
    if (state.sort === "fit") {
      const fa = getJobFitInfo(a).score;
      const fb = getJobFitInfo(b).score;
      if (fb !== fa) return fb - fa;
      return getJobConfidence(b) - getJobConfidence(a);
    }
    if (state.sort === "newest") {
      return String(b.first_seen || "").localeCompare(String(a.first_seen || ""));
    }
    if (state.sort === "deadline") {
      const da = a.deadline || "9999-12-31";
      const db = b.deadline || "9999-12-31";
      return da.localeCompare(db);
    }
    if (state.sort === "university") {
      return String(a.university_short || "").localeCompare(String(b.university_short || ""), "de");
    }
    const tierDiff = (a.status_tier === "matched" ? 0 : 1) - (b.status_tier === "matched" ? 0 : 1);
    if (tierDiff !== 0) return tierDiff;
    const confDiff = (b.llm_confidence || 0) - (a.llm_confidence || 0);
    if (confDiff !== 0) return confDiff;
    const scoreDiff = (b.det_score || 0) - (a.det_score || 0);
    if (scoreDiff !== 0) return scoreDiff;
    return String(b.first_seen || "").localeCompare(String(a.first_seen || ""));
  });
}

function renderHeaderStats() {
  const jobs = (state.jobsData && state.jobsData.jobs) || [];
  const activeMatched = jobs.filter((j) => {
    if (j.status_tier !== "matched" || j.is_student_role) return false;
    if (state.triage.hidden[j.job_id]) return false;
    if (j.deadline) {
      const days = daysUntilDeadline(j.deadline);
      if (days !== null && days < 0) return false;
    }
    return true;
  });
  const newCount = activeMatched.filter((j) => isUnseenJob(j)).length;
  const proactiveCount = activeMatched.filter((j) => j.source === "proactive_discovery").length;
  const urgentCount = activeMatched.filter((j) => isUrgentJob(j)).length;

  const unis = (state.statusData && state.statusData.universities) || [];
  els.statMatched.textContent = String(activeMatched.length);
  els.statNew.textContent = String(newCount);
  if (els.statProactive) els.statProactive.textContent = String(proactiveCount);
  if (els.statUrgent) els.statUrgent.textContent = String(urgentCount);
  els.statUnis.textContent = String(unis.length || (state.jobsData && state.jobsData.institution_count) || 86);

  if (els.statBtnMatched) {
    els.statBtnMatched.setAttribute(
      "aria-pressed",
      String(state.tab === "positions" && !state.unseenOnly && state.source === "all" && !state.urgentOnly)
    );
  }
  if (els.statBtnNew) {
    els.statBtnNew.setAttribute("aria-pressed", String(state.tab === "positions" && state.unseenOnly));
  }
  if (els.statBtnProactive) {
    els.statBtnProactive.setAttribute(
      "aria-pressed",
      String(state.tab === "positions" && state.source === "proactive_discovery")
    );
  }
  if (els.statBtnUrgent) {
    els.statBtnUrgent.setAttribute("aria-pressed", String(state.tab === "positions" && state.urgentOnly));
  }

  // Update cross-country Saved / Applied / Hidden tab counters
  if (els.tabCountSaved) {
    els.tabCountSaved.textContent = String(jobs.filter((j) => Boolean(state.triage.saved[j.job_id])).length);
  }
  if (els.tabCountApplied) {
    els.tabCountApplied.textContent = String(jobs.filter((j) => Boolean(state.triage.applied[j.job_id])).length);
  }
  if (els.tabCountHidden) {
    els.tabCountHidden.textContent = String(jobs.filter((j) => Boolean(state.triage.hidden[j.job_id])).length);
  }
  const generatedAt = state.jobsData && state.jobsData.generated_at;
  if (generatedAt) {
    els.statUpdated.dateTime = generatedAt;
  } else {
    els.statUpdated.removeAttribute("datetime");
  }
  els.statUpdated.textContent = formatTimestamp(generatedAt);

  const llm = (state.jobsData && state.jobsData.llm) || {};
  const modeMap = {
    agentic_helium_cloud: llm.model || "Gemini Flash (agent)",
    hybrid_gemini: llm.model || "gemini-3.5-flash-lite",
    hybrid_llm: llm.model || "LLM",
    deterministic_fallback: "deterministic (fallback)",
    deterministic_only: "deterministic",
    offline_seed: "awaiting first run",
  };
  els.statClassifier.textContent = modeMap[llm.mode] || "deterministic";

  if (state.jobsData && state.jobsData.is_seed) {
    els.seedBanner.hidden = false;
    els.seedBanner.textContent =
      "Initial repository setup — awaiting the first scheduled overnight scan and cloud agent triage.";
  } else {
    els.seedBanner.hidden = true;
  }
}

function renderCountryTabs() {
  if (!els.countryTabs) return;
  const visibleCountries = getVisibleCountryOrder(state.tab);
  const counts = { all: 0 };
  for (const code of visibleCountries) counts[code] = 0;

  if (state.tab === "universities") {
    const unis = (state.statusData && state.statusData.universities) || [];
    counts.all = unis.length;
    for (const u of unis) {
      const c = countryBucket(u.country);
      if (counts[c] !== undefined) counts[c] += 1;
    }
  } else {
    const allEligible = getBaseEligibleJobs("all", false);
    counts.all = allEligible.length;
    for (const job of allEligible) {
      const c = countryBucket(job.country);
      if (counts[c] !== undefined) counts[c] += 1;
    }
  }

  const nodes = [
    el("span", "country-tabs-label", "Country:"),
    document.createTextNode(" [ "),
  ];

  visibleCountries.forEach((code, idx) => {
    if (idx > 0) nodes.push(document.createTextNode(" | "));
    const isSelected = state.country === code;
    const btn = el("button", "tab-btn", `${COUNTRY_LABELS[code] || code} (${counts[code] || 0})`);
    btn.type = "button";
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", String(isSelected));
    btn.tabIndex = isSelected ? 0 : -1;
    btn.dataset.country = code;
    btn.addEventListener("click", () => selectCountry(code));
    btn.addEventListener("keydown", (e) => {
      let nextIdx = -1;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % visibleCountries.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + visibleCountries.length) % visibleCountries.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = visibleCountries.length - 1;
      else return;

      e.preventDefault();
      const nextCode = visibleCountries[nextIdx];
      selectCountry(nextCode);
      const nextBtn = els.countryTabs.querySelector(`button[data-country="${nextCode}"]`);
      if (nextBtn) nextBtn.focus();
    });
    nodes.push(btn);
  });

  nodes.push(document.createTextNode(" ]"));
  els.countryTabs.replaceChildren(...nodes);
  revealSelected(els.countryTabs, '[aria-selected="true"]');
}

function renderCategoryBar() {
  const baseJobs = getJobsForActiveTab();
  const counts = { all: baseJobs.length };
  for (const key of Object.keys(CATEGORY_LABELS)) counts[key] = 0;
  for (const job of baseJobs) {
    for (const cat of job.categories || []) {
      if (counts[cat] !== undefined) counts[cat] += 1;
    }
  }

  const nodes = [document.createTextNode("Topics: [ ")];
  const items = [["all", "All"], ...Object.entries(CATEGORY_LABELS)];
  items.forEach(([id, label], idx) => {
    if (idx > 0) nodes.push(document.createTextNode(" | "));
    const btn = el("button", "link-btn", `${label} (${counts[id] || 0})`);
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(state.category === id));
    btn.addEventListener("click", () => {
      state.category = id;
      writeStateToUrl();
      renderPositions();
    });
    nodes.push(btn);
  });
  nodes.push(document.createTextNode(" ]"));
  els.categoryPills.replaceChildren(...nodes);
  revealSelected(els.categoryPills, '[aria-pressed="true"]');
}

function buildJobRow(job, index) {
  const jid = job.job_id;
  const isSaved = Boolean(state.triage.saved[jid]);
  const isApplied = Boolean(state.triage.applied[jid]);
  const isHidden = Boolean(state.triage.hidden[jid]);

  const fitInfo = getJobFitInfo(job);
  const combined = getCombinedScore(job);
  const isHighFit = fitInfo.score > 50;

  const classes = ["job-row"];
  if (job.status_tier === "borderline") classes.push("is-borderline");
  if (isHighFit) classes.push("is-high-fit");
  if (isSaved) classes.push("is-saved");
  if (isApplied) classes.push("is-applied");
  if (index === state.focusedIndex) classes.push("is-kbd-focused");
  const li = el("li", classes.join(" "));
  li.dataset.jobId = jid || "";
  li.dataset.index = String(index);

  const head = el("div", "job-head");
  const headMain = el("div", "job-head-main");
  if (isUnseenJob(job) && !isHidden) {
    headMain.appendChild(el("span", "tag-new", "[NEW]"));
  }
  const jobCountry = job.country || "DE";
  if (TRIAGE_TABS.has(state.tab) || state.country === "all" || state.country === "OTHER") {
    headMain.appendChild(el("span", "tag-country", `[${jobCountry}]`));
  }

  const origTitle = (job.title || "Untitled Position").trim();
  const translatedTitle = (job.title_en || "").trim();
  const showOrigSub = shouldShowOriginalTitle(origTitle, translatedTitle, jobCountry);
  const displayTitle = translatedTitle || origTitle;

  const href = safeHttpsUrl(job.url);
  if (href) {
    const link = el("a", "", displayTitle);
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    headMain.appendChild(link);
  } else {
    headMain.appendChild(el("strong", "", displayTitle));
  }

  if (job.source === "proactive_discovery") {
    headMain.appendChild(el("span", "tag-proactive", "[Proactive]"));
  }
  const conf = getJobConfidence(job);
  const fitTierCls = isHighFit ? "tag-fit-high" : fitInfo.score >= 35 ? "tag-fit-mid" : "tag-fit-low";
  const fitPrefix = fitInfo.estimated ? "~" : "";
  const fitLabel = isHighFit
    ? `[★ FIT ${fitPrefix}${fitInfo.score}% · ${combined}]`
    : `[Fit ${fitPrefix}${fitInfo.score}% · ★${combined}]`;
  const fitTag = el("span", `tag-fit ${fitTierCls}`, fitLabel);
  fitTag.title = `Relevance (AI): ${conf}% | Acceptance likelihood: ${fitInfo.score}%${fitInfo.estimated ? " (est.)" : ""} | Combined score: ${combined}%${fitInfo.note ? ` — ${fitInfo.note}` : ""}`;
  headMain.appendChild(fitTag);
  if (isSaved) {
    headMain.appendChild(el("span", "tag-saved", "[SAVED]"));
  }
  if (isApplied) {
    headMain.appendChild(el("span", "tag-applied", "[APPLIED]"));
  }
  if (job.is_student_role) {
    headMain.appendChild(el("span", "tag-student", "[SHK]"));
  }
  if (job.status_tier === "borderline") {
    headMain.appendChild(el("span", "tag-borderline", "[broader]"));
  }
  head.appendChild(headMain);

  const actions = el("span", "job-actions");
  const saveBtn = el("button", "job-action-btn", isSaved ? "[★ Saved]" : "[☆ Save]");
  saveBtn.type = "button";
  saveBtn.setAttribute("aria-pressed", String(isSaved));
  saveBtn.addEventListener("click", () => toggleTriageFlag("saved", jid));
  actions.appendChild(saveBtn);

  const appliedBtn = el("button", "job-action-btn", isApplied ? "[✓ Applied]" : "[Applied]");
  appliedBtn.type = "button";
  appliedBtn.setAttribute("aria-pressed", String(isApplied));
  appliedBtn.addEventListener("click", () => toggleTriageFlag("applied", jid));
  actions.appendChild(appliedBtn);

  const hideBtn = el("button", "job-action-btn", isHidden ? "[Unhide]" : "[× Hide]");
  hideBtn.type = "button";
  hideBtn.setAttribute("aria-pressed", String(isHidden));
  hideBtn.addEventListener("click", () => toggleTriageFlag("hidden", jid));
  actions.appendChild(hideBtn);

  li.appendChild(head);

  const meta = el("div", "job-meta");
  const loc = job.city ? `${job.university_short || job.university_name} (${job.city})` : (job.university_short || job.university_name);
  meta.appendChild(el("strong", "", loc));
  const primaryParts = [
    ROLE_LABELS[job.role_type] || "Position",
    job.pay_grade || null,
  ].filter(Boolean);
  meta.appendChild(document.createTextNode(` · ${primaryParts.join(" · ")}`));

  if (job.deadline) {
    meta.appendChild(document.createTextNode(" · Deadline: "));
    const days = daysUntilDeadline(job.deadline);
    let dlText = formatDeadlineDate(job.deadline);
    let urgent = false;
    if (days !== null) {
      if (days < 0) dlText += " (expired)";
      else if (days === 0) {
        dlText += " (today)";
        urgent = true;
      } else {
        dlText += ` (${days}d)`;
        if (days <= 14) urgent = true;
      }
    }
    const dlTime = el("time", urgent ? "deadline-urgent" : "", dlText);
    dlTime.dateTime = job.deadline;
    meta.appendChild(dlTime);
  } else {
    meta.appendChild(el("span", "deadline-none", " · No deadline listed"));
  }
  li.appendChild(meta);

  if (showOrigSub) {
    const origDiv = el("div", "job-orig", origTitle);
    const origLang = COUNTRY_LANG[jobCountry];
    if (origLang) origDiv.lang = origLang;
    li.appendChild(origDiv);
  }

  const summaryText =
    job.summary_en ||
    (job.snippet ? `${job.snippet.slice(0, 220)}${job.snippet.length > 220 ? "…" : ""}` : "");
  if (summaryText) {
    li.appendChild(el("div", "job-summary", summaryText));
  }
  if (
    job.source === "proactive_discovery" &&
    job.discovery_rationale &&
    normalizeTitleForCompare(job.discovery_rationale) !== normalizeTitleForCompare(summaryText)
  ) {
    li.appendChild(el("div", "job-rationale", `Note: ${job.discovery_rationale}`));
  }

  const foot = el("div", "job-foot");
  const cats = job.categories || [];
  if (cats.length) {
    const catsWrap = el("span", "meta-cats");
    cats.forEach((catId, cIdx) => {
      if (cIdx > 0) catsWrap.appendChild(document.createTextNode(" "));
      const catBtn = el("button", "meta-cat-btn", `#${catId}`);
      catBtn.type = "button";
      catBtn.setAttribute("aria-pressed", String(state.category === catId));
      catBtn.title = `Filter by ${CATEGORY_LABELS[catId] || catId}`;
      catBtn.addEventListener("click", () => {
        state.category = state.category === catId ? "all" : catId;
        writeStateToUrl();
        renderPositions();
      });
      catsWrap.appendChild(catBtn);
    });
    foot.appendChild(catsWrap);
  }

  if (job.first_seen) {
    const discSpan = el("span", "meta-discovered");
    discSpan.appendChild(document.createTextNode("Seen: "));
    const seenTime = el("time", "", formatTimestamp(job.first_seen));
    seenTime.dateTime = job.first_seen;
    discSpan.appendChild(seenTime);
    foot.appendChild(discSpan);
  }

  foot.appendChild(actions);
  li.appendChild(foot);
  return li;
}

function setKeyboardFocus(nextIndex) {
  if (!state.renderedJobs.length) {
    state.focusedIndex = -1;
    return;
  }
  const clamped = Math.max(0, Math.min(state.renderedJobs.length - 1, nextIndex));
  state.focusedIndex = clamped;
  const rows = els.jobsList.querySelectorAll(".job-row");
  rows.forEach((row, idx) => {
    const active = idx === clamped;
    row.classList.toggle("is-kbd-focused", active);
    if (active) {
      row.scrollIntoView({ block: "nearest" });
    }
  });
}

function renderPositions() {
  renderCountryTabs();
  renderCategoryBar();
  renderMoreFiltersCount();
  const filtered = getFilteredJobs();
  state.renderedJobs = filtered;
  if (state.focusedIndex >= filtered.length) {
    state.focusedIndex = filtered.length - 1;
  }
  if (state.tab === "positions") {
    els.tabCountPositions.textContent = String(filtered.length);
  } else {
    els.tabCountPositions.textContent = String(getBaseEligibleJobs(state.country, false).length);
  }

  let scopeSuffix = "";
  if (state.tab === "saved") scopeSuffix = " (all saved across all countries)";
  else if (state.tab === "applied") scopeSuffix = " (all applied across all countries)";
  else if (state.tab === "hidden") scopeSuffix = " (all hidden across all countries)";
  else if (state.country !== "all") scopeSuffix = ` in ${COUNTRY_LABELS[state.country]}`;
  els.resultsMeta.textContent = `Showing ${filtered.length} position${filtered.length === 1 ? "" : "s"}${scopeSuffix} (sorted by ${state.sort}):`;

  if (filtered.length === 0) {
    els.jobsList.replaceChildren();
    els.emptyState.hidden = false;
    const totalAll = ((state.jobsData && state.jobsData.jobs) || []).length;
    if (state.tab === "saved") {
      els.emptyStateMessage.textContent = " No saved positions yet — click [☆ Save] (or press s) on any job.";
    } else if (state.tab === "applied") {
      els.emptyStateMessage.textContent = " No applied positions tracked yet — click [Applied] (or press a) on any job.";
    } else if (state.tab === "hidden") {
      els.emptyStateMessage.textContent = " No hidden positions.";
    } else {
      els.emptyStateMessage.textContent =
        totalAll === 0
          ? " No postings loaded yet. Check the Monitored Universities tab for direct official links."
          : " Try switching country tabs, clearing a filter, or enabling broader / student roles.";
    }
    return;
  }

  els.emptyState.hidden = true;
  els.jobsList.replaceChildren(...filtered.map((job, idx) => buildJobRow(job, idx)));
}

function renderStatusSpan(status) {
  const map = {
    ok: ["OK", "st-ok"],
    zero_jobs: ["0 open", "st-muted"],
    fallback_url_used: ["Fallback URL", "st-warn"],
    cached_fallback: ["Cached (72h)", "st-warn"],
    site_maintenance: ["Maintenance", "st-warn"],
    js_shell: ["JS Portal", "st-warn"],
    pending_initial_triage: ["Queued", "st-muted"],
    http_error: ["Fetch Warning", "st-err"],
    not_yet_scraped: ["Pending", "st-muted"],
  };
  const [label, cls] = map[status] || [status || "Unknown", "st-muted"];
  return el("span", cls, label);
}

function getSuggestionsList() {
  const sugg = state.agentLog && state.agentLog.config_suggestions;
  return sugg && Array.isArray(sugg.items) ? sugg.items : [];
}

function getSuggestionsByUni() {
  const map = new Map();
  for (const item of getSuggestionsList()) {
    if (!item || !item.university_id) continue;
    if (!map.has(item.university_id)) map.set(item.university_id, []);
    map.get(item.university_id).push(item);
  }
  return map;
}

async function copyTextWithFeedback(button, text, copiedLabel = "[Copied!]") {
  let ok = false;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      await navigator.clipboard.writeText(text);
      ok = true;
    }
  } catch {
    ok = false;
  }
  if (!ok) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand("copy");
      ta.remove();
    } catch {
      ok = false;
    }
  }
  if (button) {
    const prev = button.dataset.origLabel || button.textContent;
    button.dataset.origLabel = prev;
    button.textContent = ok ? copiedLabel : "[Copy failed]";
    clearTimeout(Number(button.dataset.copyTimer || 0));
    const timer = setTimeout(() => {
      button.textContent = prev;
    }, 1800);
    button.dataset.copyTimer = String(timer);
  }
}

function formatDurationSeconds(sec) {
  if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "—";
  const total = Math.max(0, Math.round(Number(sec)));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return m > 0 ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

function formatUrlFallbackLabel(url) {
  try {
    const parsed = new URL(url);
    const segs = parsed.pathname.split("/").filter(Boolean);
    const tail = segs.length ? segs.slice(-2).join("/") : parsed.hostname;
    return `${parsed.hostname}/${tail}`.slice(0, 96);
  } catch {
    return String(url || "").slice(0, 96);
  }
}

function formatFixPrompt(items) {
  const lines = [
    "Update config/universities.yaml to fix these agent-detected portal issues:",
  ];
  for (const s of items) {
    lines.push(`- ${s.university_id} (${s.university_short || s.university_id}): ${s.issue} -> ${s.suggestion}`);
  }
  return lines.join("\n");
}

function renderPipelineBanner() {
  if (!els.pipelineBanner) return;
  if (state.jobsData && state.jobsData.is_seed) {
    els.pipelineBanner.hidden = true;
    return;
  }

  const nowMs = Date.now();
  const warnings = [];
  const log = state.agentLog;
  if (log && Array.isArray(log.recent_runs) && log.recent_runs.length > 0) {
    const lastTs = Date.parse(log.recent_runs[0].ts || "");
    if (!Number.isNaN(lastTs)) {
      const hoursAgo = (nowMs - lastTs) / 3_600_000;
      if (hoursAgo > 14) {
        warnings.push(`Last cloud agent run was ${Math.round(hoursAgo)}h ago (${formatTimestamp(log.recent_runs[0].ts)}) — a scheduled 3x/day slot may have missed.`);
      }
    }
    const fullTs = Date.parse(log.last_full_run_at || "");
    if (!Number.isNaN(fullTs)) {
      const fullHours = (nowMs - fullTs) / 3_600_000;
      if (fullHours > 28) {
        warnings.push(`Last full monitored-portal triage was ${Math.round(fullHours)}h ago.`);
      }
    }
  } else if (state.jobsData && state.jobsData.generated_at) {
    const genTs = Date.parse(state.jobsData.generated_at);
    if (!Number.isNaN(genTs)) {
      const hoursAgo = (nowMs - genTs) / 3_600_000;
      if (hoursAgo > 28) {
        warnings.push(`Data has not refreshed in ${Math.round(hoursAgo)}h (last updated ${formatTimestamp(state.jobsData.generated_at)}).`);
      }
    }
  }

  if (warnings.length === 0) {
    els.pipelineBanner.hidden = true;
    return;
  }

  els.pipelineBanner.hidden = false;
  const msg = el("span", "", `PIPELINE WARNING: ${warnings.join(" ")}`);
  const jumpBtn = el("button", "link-btn", "[Open Agent & Audit]");
  jumpBtn.type = "button";
  jumpBtn.addEventListener("click", () => switchTab("agent"));
  els.pipelineBanner.replaceChildren(msg, jumpBtn);
}

function populateAuditUniDropdown() {
  if (!els.auditRejUni) return;
  const rejs = (state.agentLog && state.agentLog.recent_rejections) || [];
  const uniMap = new Map();
  for (const r of rejs) {
    if (!r || !r.university_id) continue;
    if (!uniMap.has(r.university_id)) {
      uniMap.set(r.university_id, `${r.university_short || r.university_id} (${r.country || "DE"})`);
    }
  }
  const sorted = [...uniMap.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  const options = [new Option(`All institutions (${sorted.length})`, "all")];
  for (const [uid, label] of sorted) {
    options.push(new Option(label, uid));
  }
  els.auditRejUni.replaceChildren(...options);
  els.auditRejUni.value = uniMap.has(state.auditRejUni) ? state.auditRejUni : "all";
  state.auditRejUni = els.auditRejUni.value;
}

function renderAgentAudit() {
  const log = state.agentLog;
  const pending = (log && Array.isArray(log.pending_detail_fetch) && log.pending_detail_fetch) || [];
  const rejections = (log && Array.isArray(log.recent_rejections) && log.recent_rejections) || [];
  const runs = (log && Array.isArray(log.recent_runs) && log.recent_runs) || [];
  const suggestions = getSuggestionsList();
  const covObj = (log && log.discovery_coverage) || {};
  const targets = Array.isArray(covObj.targets) ? covObj.targets : [];

  if (els.tabCountAgent) {
    const actionable = pending.length + suggestions.length;
    els.tabCountAgent.textContent = String(actionable > 0 ? actionable : runs.length);
  }
  if (els.agentUnavailable) {
    els.agentUnavailable.hidden = Boolean(log);
  }

  if (els.agentSummary) {
    if (!log) {
      els.agentSummary.textContent = "";
    } else {
      const latest = runs[0];
      const latestStr = latest
        ? `${formatTimestamp(latest.ts)} (${latest.run_mode === "full_daily" ? "full" : "proactive"})`
        : "none";
      const searchedCount = targets.filter((t) => Boolean(t.last_searched)).length;
      const readyCount = targets.filter((t) => t.ready !== false).length;
      const totalRej = Number(log.rejections_total || rejections.length);
      els.agentSummary.textContent = [
        `Last run: ${latestStr}`,
        `Pending deep-fetch: ${pending.length}`,
        `Rejections logged: ${totalRej}`,
        `Portal fixes: ${suggestions.length}`,
        `Discovery coverage: ${searchedCount}/${targets.length} searched (${readyCount} ready)`,
      ].join(" | ");
    }
  }

  // 1. Pending Deep-Fetch Queue
  if (els.auditPendingCount) els.auditPendingCount.textContent = String(pending.length);
  if (els.auditPendingEmpty && els.auditPendingWrap && els.auditPendingBody) {
    const hasPending = pending.length > 0;
    els.auditPendingEmpty.hidden = hasPending;
    els.auditPendingWrap.hidden = !hasPending;
    if (hasPending) {
      els.auditPendingBody.replaceChildren(
        ...pending.map((item) => {
          const tr = document.createElement("tr");
          const instTh = document.createElement("th");
          instTh.scope = "row";
          instTh.appendChild(el("span", "tag-country", `[${item.country || "DE"}]`));
          instTh.appendChild(document.createTextNode(item.university_short || item.university_id));
          tr.appendChild(instTh);

          const postTd = el("td", "audit-url-break");
          const href = safeHttpsUrl(item.url);
          const label = item.title || formatUrlFallbackLabel(item.url);
          if (href) {
            const a = el("a", "", label);
            a.href = href;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            postTd.appendChild(a);
          } else {
            postTd.textContent = label;
          }
          tr.appendChild(postTd);

          tr.appendChild(el("td", "", item.reason || "—"));
          tr.appendChild(el("td", "st-muted", formatTimestamp(item.decided_at)));
          return tr;
        })
      );
    } else {
      els.auditPendingBody.replaceChildren();
    }
  }

  // 2. False-Negative Rejection Audit
  const q = state.auditRejQuery.trim().toLowerCase();
  let noiseHidden = 0;
  const filteredRej = rejections.filter((r) => {
    if (state.auditRejUni !== "all" && r.university_id !== state.auditRejUni) return false;
    if (state.auditHideNoise) {
      const checkText = `${r.title || ""} ${r.reason || ""}`;
      if (OBVIOUS_NOISE_RE.test(checkText)) {
        noiseHidden += 1;
        return false;
      }
    }
    if (q) {
      const hay = `${r.university_short || ""} ${r.university_id || ""} ${r.country || ""} ${r.title || ""} ${r.url || ""} ${r.reason || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  if (els.auditRejCount) els.auditRejCount.textContent = String(rejections.length);
  if (els.auditRejMeta) {
    const suffix = state.auditHideNoise && noiseHidden > 0
      ? ` (${noiseHidden} obvious non-job/admin hidden)`
      : "";
    els.auditRejMeta.textContent = `Showing ${filteredRej.length} of ${rejections.length} recent rejections${suffix}`;
  }
  if (els.auditRejEmpty && els.auditRejWrap && els.auditRejBody) {
    const hasRej = filteredRej.length > 0;
    els.auditRejEmpty.hidden = hasRej;
    els.auditRejWrap.hidden = !hasRej;
    if (hasRej) {
      els.auditRejBody.replaceChildren(
        ...filteredRej.map((r) => {
          const tr = document.createElement("tr");
          const instTh = document.createElement("th");
          instTh.scope = "row";
          instTh.appendChild(el("span", "tag-country", `[${r.country || "DE"}]`));
          instTh.appendChild(document.createTextNode(r.university_short || r.university_id));
          tr.appendChild(instTh);

          const postTd = el("td", "audit-url-break");
          const href = safeHttpsUrl(r.url);
          const label = r.title || formatUrlFallbackLabel(r.url);
          if (href) {
            const a = el("a", "", label);
            a.href = href;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            postTd.appendChild(a);
          } else {
            postTd.textContent = label;
          }
          tr.appendChild(postTd);

          tr.appendChild(el("td", "", r.reason || "—"));

          const fbTd = document.createElement("td");
          const copyBtn = el("button", "link-btn", "[Copy rubric note]");
          copyBtn.type = "button";
          copyBtn.addEventListener("click", () => {
            const noteText = `False-negative review: [${r.country || "DE"}] ${r.university_short || r.university_id} — "${label}" (${r.url}) was rejected ("${r.reason || ""}"). Adjust AGENTS.md rubric if this role should match.`;
            copyTextWithFeedback(copyBtn, noteText);
          });
          fbTd.appendChild(copyBtn);
          tr.appendChild(fbTd);
          return tr;
        })
      );
    } else {
      els.auditRejBody.replaceChildren();
    }
  }

  // 3. Recent Agent Runs
  if (els.auditRunsCount) els.auditRunsCount.textContent = String(runs.length);
  if (els.auditRunsEmpty && els.auditRunsWrap && els.auditRunsBody) {
    const hasRuns = runs.length > 0;
    els.auditRunsEmpty.hidden = hasRuns;
    els.auditRunsWrap.hidden = !hasRuns;
    if (hasRuns) {
      els.auditRunsBody.replaceChildren(
        ...runs.map((run) => {
          const tr = document.createElement("tr");
          const tsTh = document.createElement("th");
          tsTh.scope = "row";
          tsTh.textContent = formatTimestamp(run.ts);
          tr.appendChild(tsTh);

          const modeTd = document.createElement("td");
          const isFull = run.run_mode === "full_daily";
          modeTd.appendChild(el("span", isFull ? "audit-mode-full" : "audit-mode-proactive", isFull ? "full" : "proactive"));
          tr.appendChild(modeTd);

          tr.appendChild(el("td", "num", `+${run.monitored_matched_new ?? 0}`));
          tr.appendChild(el("td", "num", `+${run.proactive_added ?? 0}`));
          tr.appendChild(el("td", "num", run.broken_portals_audited ?? 0));
          tr.appendChild(el("td", "num", run.monitored_rejected_new ?? 0));
          tr.appendChild(el("td", "num", run.web_searches_used ?? 0));
          tr.appendChild(el("td", "num", formatDurationSeconds(run.elapsed_seconds)));
          tr.appendChild(el("td", "num", run.total_public_jobs ?? 0));
          return tr;
        })
      );
    } else {
      els.auditRunsBody.replaceChildren();
    }
  }

  // 4. Proactive Discovery Coverage Matrix
  if (els.auditCovCount) els.auditCovCount.textContent = String(targets.length);
  if (els.auditCovMeta) {
    const searched = targets.filter((t) => Boolean(t.last_searched)).length;
    const ready = targets.filter((t) => t.ready !== false).length;
    const seenUrls = Number(covObj.seen_external_urls_count || 0);
    els.auditCovMeta.textContent = targets.length
      ? `${searched}/${targets.length} targets searched | ${ready} ready for next run | ${seenUrls} external URLs tracked`
      : "";
  }
  if (els.auditCovEmpty && els.auditCovWrap && els.auditCovBody) {
    const hasCov = targets.length > 0;
    els.auditCovEmpty.hidden = hasCov;
    els.auditCovWrap.hidden = !hasCov;
    if (hasCov) {
      els.auditCovBody.replaceChildren(
        ...targets.map((t) => {
          const tr = document.createElement("tr");
          const idTh = document.createElement("th");
          idTh.scope = "row";
          idTh.appendChild(el("strong", "", t.id));
          if (t.notes) idTh.appendChild(el("span", "uni-sub", t.notes));
          tr.appendChild(idTh);

          tr.appendChild(el("td", "", t.country || "OTHER"));

          const tierTd = document.createElement("td");
          tierTd.textContent = t.priority === "secondary" ? "secondary" : "primary";
          if (t.english_only) {
            tierTd.appendChild(el("span", "tag-en-only", "EN only"));
          }
          tr.appendChild(tierTd);

          tr.appendChild(el("td", "st-muted", t.last_searched ? formatTimestamp(t.last_searched) : "Never"));

          const stTd = document.createElement("td");
          if (t.ready !== false) {
            stTd.appendChild(el("span", "st-ok", "Ready"));
          } else {
            const dLeft = Number(t.days_until_ready || 1);
            stTd.appendChild(el("span", "st-muted", `Cooldown (${dLeft}d)`));
          }
          tr.appendChild(stTd);
          return tr;
        })
      );
    } else {
      els.auditCovBody.replaceChildren();
    }
  }
}

function renderUniversities() {
  const allUnis = (state.statusData && state.statusData.universities) || [];
  const countryUnis = allUnis.filter((u) => {
    const c = u.country || "DE";
    return state.country === "all" || c === state.country;
  });

  els.tabCountUniversities.textContent = String(countryUnis.length);

  const suggByUni = getSuggestionsByUni();
  const countryFixCount = countryUnis.filter((u) => suggByUni.has(u.university_id)).length;
  if (els.uniFixCount) els.uniFixCount.textContent = String(countryFixCount);
  if (els.btnCopyFixes) {
    els.btnCopyFixes.hidden = getSuggestionsList().length === 0;
  }

  const counts = {
    ok: 0,
    zero_jobs: 0,
    fallback_url_used: 0,
    cached_fallback: 0,
    site_maintenance: 0,
    js_shell: 0,
    pending_initial_triage: 0,
    http_error: 0,
  };
  for (const u of countryUnis) {
    if (counts[u.status] !== undefined) counts[u.status] += 1;
  }

  const scopeLabel = state.country === "all" ? "Total" : COUNTRY_LABELS[state.country];
  const summaryParts = [
    `${scopeLabel}: ${countryUnis.length}`,
    `OK: ${counts.ok}`,
    `0 Open: ${counts.zero_jobs}`,
    `Fallback/Cached: ${counts.fallback_url_used + counts.cached_fallback}`,
    `Maintenance: ${counts.site_maintenance}`,
    `JS Portals: ${counts.js_shell}`,
    `Warnings: ${counts.http_error}`,
  ];
  if (counts.pending_initial_triage > 0) {
    summaryParts.push(`Queued: ${counts.pending_initial_triage}`);
  }
  if (countryFixCount > 0) {
    summaryParts.push(`Fix suggestions: ${countryFixCount}`);
  }
  els.healthSummary.textContent = summaryParts.join(" | ");

  const q = state.uniQuery.trim().toLowerCase();
  const filtered = countryUnis.filter((u) => {
    const uniFixes = suggByUni.get(u.university_id) || [];
    if (state.uniTier !== "all" && u.tier !== state.uniTier) return false;
    if (state.uniFixesOnly && uniFixes.length === 0) return false;
    if (state.uniIssuesOnly && !UNI_ISSUE_STATUSES.has(u.status) && uniFixes.length === 0) return false;
    if (q) {
      const c = u.country || "DE";
      const fixHay = uniFixes.map((f) => `${f.issue} ${f.suggestion}`).join(" ");
      const hay = `${u.name} ${u.short_name} ${c} ${COUNTRY_LABELS[c] || ""} ${u.city} ${u.state} ${u.focus} ${fixHay}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const rows = filtered.map((u) => {
    const tr = document.createElement("tr");
    const c = u.country || "DE";
    const uniFixes = suggByUni.get(u.university_id) || [];

    const nameTh = document.createElement("th");
    nameTh.scope = "row";
    nameTh.appendChild(el("strong", "", u.name));
    nameTh.appendChild(el("span", "uni-sub", TIER_LABELS[u.tier] || u.tier));
    tr.appendChild(nameTh);

    const locParts = [u.city, u.state].filter(Boolean).join(", ");
    const locLabel = state.country === "all" ? `[${c}] ${locParts}` : locParts;
    tr.appendChild(el("td", "", locLabel));
    tr.appendChild(el("td", "", u.focus || "—"));

    const statusTd = document.createElement("td");
    statusTd.appendChild(renderStatusSpan(u.status));
    if (u.note) statusTd.appendChild(el("span", "uni-sub", u.note));
    for (const fix of uniFixes) {
      const fixBox = el("div", "uni-fix-note");
      fixBox.appendChild(el("span", "uni-fix-label", "[FIX]"));
      fixBox.appendChild(document.createTextNode(fix.suggestion || fix.issue));
      if (fix.issue && fix.suggestion) {
        fixBox.title = fix.issue;
      }
      const copyBtn = el("button", "link-btn uni-fix-copy", "[Copy]");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", () => {
        copyTextWithFeedback(copyBtn, formatFixPrompt([fix]), "[Copied]");
      });
      fixBox.appendChild(copyBtn);
      statusTd.appendChild(fixBox);
    }
    tr.appendChild(statusTd);

    tr.appendChild(el("td", "num", u.total_postings_found ?? 0));
    tr.appendChild(el("td", "num", u.matched_count ?? 0));

    const linkTd = document.createElement("td");
    const safeUrl = safeHttpsUrl(u.resolved_url || u.jobs_url);
    if (safeUrl) {
      const a = el("a", "", "jobs »");
      a.href = safeUrl;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.appendChild(el("span", "visually-hidden", ` (${u.name})`));
      linkTd.appendChild(a);
    } else {
      linkTd.textContent = "—";
    }
    tr.appendChild(linkTd);

    return tr;
  });

  els.uniTableBody.replaceChildren(...rows);
}

/* ==================== 2D FIT MAP (SVG SCATTER PLOT) ==================== */

const PHD_TITLE_RE = /\b(ph\.?\s*d\.?|doctoral|doktorand\w*|promovend\w*|zur promotion)\b/i;
const NON_PHD_ROLE_RE = /\b(post-?doc(?:toral)?|professor|professur)\b/i;

function isPhdJob(job) {
  if (!job || job.role_type === "professorship") return false;
  const text = `${job.title || ""} ${job.title_en || ""}`;
  if (NON_PHD_ROLE_RE.test(text)) return false;
  return PHD_TITLE_RE.test(text);
}

function svgEl(tag, attrs = {}, text = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== undefined && v !== null) node.setAttribute(k, String(v));
  }
  if (text !== null && text !== undefined) node.textContent = String(text);
  return node;
}

function getJobConfidence(job) {
  if (typeof job.llm_confidence === "number" && Number.isFinite(job.llm_confidence)) {
    return Math.max(0, Math.min(100, Math.round(job.llm_confidence)));
  }
  return Math.max(20, Math.min(95, Math.round((job.det_score || 0) * 6)));
}

function getJobFitInfo(job) {
  if (typeof job.fit_score === "number" && Number.isFinite(job.fit_score)) {
    return {
      score: Math.max(0, Math.min(100, Math.round(job.fit_score))),
      estimated: false,
      note: job.fit_note || "",
    };
  }
  // Generic role-based fallback when a posting has not been fit-scored yet
  const baseByRole = {
    workshop_lab: 68,
    academic_artistic_staff: 64,
    lecturer: 58,
    other: 50,
    professorship: 28,
    student_assistant: 18,
  };
  let est = baseByRole[job.role_type] ?? 48;
  if (job.status_tier === "borderline") est -= 10;
  if (Array.isArray(job.categories) && job.categories.includes("electronics_workshops")) est += 8;
  est = Math.max(5, Math.min(92, est));
  return {
    score: est,
    estimated: true,
    note: job.fit_note || "Estimated from role type (awaiting agent fit score).",
  };
}

function getCombinedScore(job) {
  const conf = getJobConfidence(job);
  const fit = getJobFitInfo(job).score;
  if (conf <= 0 || fit <= 0) return 0;
  return Math.round(Math.pow(fit, 0.6) * Math.pow(conf, 0.4));
}

function getFitMapJobs() {
  let jobs = getBaseEligibleJobs(state.country, false).filter((j) => !state.triage.hidden[j.job_id]);
  if (!state.fitIncludePhd) {
    jobs = jobs.filter((j) => !isPhdJob(j));
  }
  if (state.fitHideApplied) {
    jobs = jobs.filter((j) => !state.triage.applied[j.job_id]);
  }
  if (state.role !== "all") jobs = jobs.filter((j) => j.role_type === state.role);
  if (state.source !== "all") jobs = jobs.filter((j) => (j.source || "monitored") === state.source);
  if (state.unseenOnly) jobs = jobs.filter((j) => isUnseenJob(j));
  if (state.urgentOnly) jobs = jobs.filter((j) => isUrgentJob(j));
  const q = state.q.trim().toLowerCase();
  if (q) {
    jobs = jobs.filter((j) => {
      const hay = `${j.title || ""} ${j.title_en || ""} ${j.summary_en || ""} ${j.university_name || ""} ${j.university_short || ""} ${j.city || ""} ${j.state || ""} ${j.fit_note || ""} ${(j.categories || []).join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
  }
  return jobs;
}

function hideFitTooltip() {
  if (els.fitmapTooltip) {
    els.fitmapTooltip.hidden = true;
  }
  if (els.fitmapSvg) {
    els.fitmapSvg.querySelectorAll(".fit-point.is-active").forEach((n) => n.classList.remove("is-active"));
  }
}

function showFitTooltip(job, fitInfo, conf, svgX, svgY, pointNode) {
  if (!els.fitmapTooltip || !els.fitmapStage) return;
  if (els.fitmapSvg) {
    els.fitmapSvg.querySelectorAll(".fit-point.is-active").forEach((n) => n.classList.remove("is-active"));
  }
  if (pointNode) pointNode.classList.add("is-active");

  const displayTitle = job.title_en || job.title || "Untitled Position";
  const c = job.country || "DE";
  const isSaved = Boolean(state.triage.saved[job.job_id]);
  const isApplied = Boolean(state.triage.applied[job.job_id]);

  const frag = document.createDocumentFragment();
  frag.appendChild(el("div", "fitmap-tooltip-title", displayTitle));

  const instParts = [`[${c}] ${job.university_short || job.university_name}`];
  if (job.role_type && ROLE_LABELS[job.role_type]) instParts.push(ROLE_LABELS[job.role_type]);
  if (job.pay_grade) instParts.push(job.pay_grade);
  frag.appendChild(el("div", "", instParts.join(" · ")));

  const scoreLine = `Confidence: ${conf}%  |  Acceptance: ${fitInfo.score}%${fitInfo.estimated ? " (est.)" : ""}`;
  frag.appendChild(el("div", "fitmap-tooltip-scores", scoreLine));

  if (job.deadline) {
    const days = daysUntilDeadline(job.deadline);
    const dSuffix = days !== null && days >= 0 ? ` (${days}d)` : "";
    frag.appendChild(el("div", days !== null && days >= 0 && days <= 14 ? "deadline-urgent" : "", `Deadline: ${formatDeadlineDate(job.deadline)}${dSuffix}`));
  }

  if (fitInfo.note) {
    frag.appendChild(el("div", "fitmap-tooltip-note", fitInfo.note));
  }

  const tags = [];
  if (job.source === "proactive_discovery") tags.push("[Proactive]");
  if (job.status_tier === "borderline") tags.push("[Borderline]");
  if (isSaved) tags.push("[Saved]");
  if (isApplied) tags.push("[Applied]");
  if (tags.length) {
    frag.appendChild(el("div", "fitmap-tooltip-note", tags.join(" ")));
  }

  frag.appendChild(el("div", "fitmap-tooltip-hint", "Click point to open posting · Esc to close"));

  els.fitmapTooltip.replaceChildren(frag);
  els.fitmapTooltip.hidden = false;

  // Position tooltip relative to SVG stage, flipping automatically so it stays in bounds
  const stageW = els.fitmapStage.clientWidth || 800;
  const stageH = els.fitmapStage.clientHeight || 460;
  const pxX = (svgX / 800) * stageW;
  const pxY = (svgY / 460) * stageH;
  const tipW = els.fitmapTooltip.offsetWidth || 280;
  const tipH = els.fitmapTooltip.offsetHeight || 110;

  let left = pxX + 14;
  if (left + tipW > stageW - 8) left = pxX - tipW - 14;
  left = Math.max(8, Math.min(stageW - tipW - 8, left));

  let top = pxY - tipH / 2;
  top = Math.max(8, Math.min(stageH - tipH - 8, top));

  els.fitmapTooltip.style.left = `${Math.round(left)}px`;
  els.fitmapTooltip.style.top = `${Math.round(top)}px`;
}

function renderFitInspector(job, fitInfo, conf) {
  if (!els.fitmapInspector) return;
  if (!job) {
    els.fitmapInspector.textContent = "Hover or focus any point to preview details; click a point to open the official posting.";
    return;
  }
  state.selectedFitJobId = job.job_id;
  const displayTitle = job.title_en || job.title || "Untitled Position";
  const c = job.country || "DE";
  const isSaved = Boolean(state.triage.saved[job.job_id]);
  const isApplied = Boolean(state.triage.applied[job.job_id]);

  const main = el("div", "fitmap-inspector-main");
  main.appendChild(el("strong", "", `[${c}] ${displayTitle}`));
  main.appendChild(document.createTextNode(` — ${job.university_short || job.university_name} · Conf ${conf}% · Fit ${fitInfo.score}%${fitInfo.estimated ? " (est.)" : ""}`));
  if (fitInfo.note) {
    main.appendChild(el("span", "uni-sub", fitInfo.note));
  }

  const actions = el("div", "fitmap-inspector-actions");
  const href = safeHttpsUrl(job.url);
  if (href) {
    const a = el("a", "", "[Open ↗]");
    a.href = href;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    actions.appendChild(a);
  }
  const saveBtn = el("button", "link-btn", isSaved ? "[★ Saved]" : "[☆ Save]");
  saveBtn.type = "button";
  saveBtn.addEventListener("click", () => toggleTriageFlag("saved", job.job_id));
  actions.appendChild(saveBtn);

  const appBtn = el("button", "link-btn", isApplied ? "[✓ Applied]" : "[Applied]");
  appBtn.type = "button";
  appBtn.addEventListener("click", () => toggleTriageFlag("applied", job.job_id));
  actions.appendChild(appBtn);

  const hideBtn = el("button", "link-btn", "[× Hide]");
  hideBtn.type = "button";
  hideBtn.addEventListener("click", () => {
    state.selectedFitJobId = null;
    toggleTriageFlag("hidden", job.job_id);
  });
  actions.appendChild(hideBtn);

  els.fitmapInspector.replaceChildren(main, actions);
}

function renderFitMap() {
  if (!els.fitmapSvg) return;
  const jobs = getFitMapJobs();
  if (els.tabCountFitmap) {
    els.tabCountFitmap.textContent = String(jobs.length);
  }

  const scoredCount = jobs.filter((j) => typeof j.fit_score === "number").length;
  const sweetCount = jobs.filter((j) => getJobConfidence(j) >= 65 && getJobFitInfo(j).score >= 55).length;
  if (els.fitmapMeta) {
    const scope = state.country === "all" ? "All countries" : COUNTRY_LABELS[state.country];
    els.fitmapMeta.textContent = `${scope}: ${jobs.length} plotted (${sweetCount} in Sweet Spot · ${scoredCount}/${jobs.length} agent fit-scored)`;
  }

  hideFitTooltip();

  const W = 800;
  const H = 460;
  const padL = 56;
  const padR = 22;
  const padT = 20;
  const padB = 46;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;

  const toX = (val) => padL + (Math.max(0, Math.min(100, val)) / 100) * plotW;
  const toY = (val) => padT + ((100 - Math.max(0, Math.min(100, val))) / 100) * plotH;

  const nodes = [];
  const titleNode = svgEl("title", { id: "fitmap-svg-title" }, "2D Fit Map of Open Positions");
  const descNode = svgEl(
    "desc",
    { id: "fitmap-svg-desc" },
    "Scatter plot with Field Confidence on the horizontal axis and Likelihood of Acceptance on the vertical axis."
  );
  nodes.push(titleNode, descNode);

  // Subtle highlight for top-right Sweet Spot quadrant (X >= 65, Y >= 55)
  const sweetX = toX(65);
  const sweetY = toY(55);
  nodes.push(
    svgEl("rect", {
      x: sweetX,
      y: padT,
      width: padL + plotW - sweetX,
      height: sweetY - padT,
      class: "fit-sweet-bg",
    })
  );

  // Grid lines & ticks
  for (const tick of [0, 25, 50, 75, 100]) {
    const gx = toX(tick);
    const gy = toY(tick);
    if (tick > 0 && tick < 100) {
      nodes.push(svgEl("line", { x1: gx, y1: padT, x2: gx, y2: padT + plotH, class: "fit-grid-line" }));
      nodes.push(svgEl("line", { x1: padL, y1: gy, x2: padL + plotW, y2: gy, class: "fit-grid-line" }));
    }
    nodes.push(svgEl("text", { x: gx, y: padT + plotH + 16, "text-anchor": "middle", class: "fit-axis-tick" }, `${tick}%`));
    nodes.push(svgEl("text", { x: padL - 8, y: gy + 3.5, "text-anchor": "end", class: "fit-axis-tick" }, `${tick}%`));
  }

  // Quadrant divider lines (X=65, Y=55)
  nodes.push(svgEl("line", { x1: sweetX, y1: padT, x2: sweetX, y2: padT + plotH, class: "fit-quad-line" }));
  nodes.push(svgEl("line", { x1: padL, y1: sweetY, x2: padL + plotW, y2: sweetY, class: "fit-quad-line" }));

  // Plot border / axes
  nodes.push(svgEl("rect", { x: padL, y: padT, width: plotW, height: plotH, fill: "none", class: "fit-axis-line" }));

  // Axis labels
  nodes.push(
    svgEl("text", { x: padL + plotW / 2, y: H - 8, "text-anchor": "middle", class: "fit-axis-label" }, "FIELD CONFIDENCE / RELEVANCE →")
  );
  nodes.push(
    svgEl(
      "text",
      {
        x: 15,
        y: padT + plotH / 2,
        "text-anchor": "middle",
        transform: `rotate(-90 15 ${padT + plotH / 2})`,
        class: "fit-axis-label",
      },
      "LIKELIHOOD OF ACCEPTANCE →"
    )
  );

  // Quadrant labels
  nodes.push(svgEl("text", { x: padL + plotW - 6, y: padT + 14, "text-anchor": "end", class: "fit-quad-label fit-quad-sweet" }, "SWEET SPOT"));
  nodes.push(svgEl("text", { x: padL + plotW - 6, y: padT + plotH - 6, "text-anchor": "end", class: "fit-quad-label" }, "STRETCH / REACH"));
  nodes.push(svgEl("text", { x: padL + 6, y: padT + 14, "text-anchor": "start", class: "fit-quad-label" }, "SAFE / ADJACENT"));
  nodes.push(svgEl("text", { x: padL + 6, y: padT + plotH - 6, "text-anchor": "start", class: "fit-quad-label" }, "LOW PRIORITY"));

  // Deterministic collision micro-jitter so overlapping (x, y) dots remain individually clickable
  const cellCounts = new Map();
  const plotted = jobs.map((job) => {
    const conf = getJobConfidence(job);
    const fitInfo = getJobFitInfo(job);
    const key = `${Math.round(conf / 2)}:${Math.round(fitInfo.score / 2)}`;
    const idxInCell = cellCounts.get(key) || 0;
    cellCounts.set(key, idxInCell + 1);

    let jx = conf;
    let jy = fitInfo.score;
    if (idxInCell > 0) {
      const angle = idxInCell * 2.39996; // golden angle radians
      const radius = Math.min(3.4, 1.3 + Math.sqrt(idxInCell) * 0.9);
      jx = Math.max(2, Math.min(98, conf + Math.cos(angle) * radius));
      jy = Math.max(2, Math.min(98, fitInfo.score + Math.sin(angle) * radius));
    }
    return { job, conf, fitInfo, sx: toX(jx), sy: toY(jy) };
  });

  // Draw non-saved points first so Saved & Proactive stand on top
  plotted.sort((a, b) => {
    const pa = (state.triage.saved[a.job.job_id] ? 2 : 0) + (a.job.source === "proactive_discovery" ? 1 : 0);
    const pb = (state.triage.saved[b.job.job_id] ? 2 : 0) + (b.job.source === "proactive_discovery" ? 1 : 0);
    return pa - pb;
  });

  let restoredInspector = null;

  for (const item of plotted) {
    const { job, conf, fitInfo, sx, sy } = item;
    const href = safeHttpsUrl(job.url);
    const isSaved = Boolean(state.triage.saved[job.job_id]);
    const isApplied = Boolean(state.triage.applied[job.job_id]);
    const isProactive = job.source === "proactive_discovery";
    const isBorderline = job.status_tier === "borderline";
    const displayTitle = job.title_en || job.title || "Untitled Position";

    const anchorAttrs = {
      class: "fit-point",
      tabindex: "0",
      "aria-label": `${displayTitle} at ${job.university_short || job.university_name}. Confidence ${conf}%, Acceptance ${fitInfo.score}%.`,
    };
    if (href) {
      anchorAttrs.href = href;
      anchorAttrs.target = "_blank";
      anchorAttrs.rel = "noopener noreferrer";
    }
    const pointG = svgEl(href ? "a" : "g", anchorAttrs);

    if (isSaved) {
      pointG.appendChild(svgEl("circle", { cx: sx, cy: sy, r: 9.5, class: "fit-ring-saved" }));
    }

    const dotClasses = ["fit-dot"];
    if (isApplied) dotClasses.push("fit-dot-applied");
    else if (isBorderline) dotClasses.push("fit-dot-borderline");
    else if (isProactive) dotClasses.push("fit-dot-proactive");
    else dotClasses.push("fit-dot-monitored");
    if (fitInfo.estimated) dotClasses.push("fit-dot-estimated");

    if (isProactive) {
      const r = 6.8;
      const pts = `${sx},${sy - r} ${sx + r},${sy} ${sx},${sy + r} ${sx - r},${sy}`;
      pointG.appendChild(svgEl("polygon", { points: pts, class: dotClasses.join(" ") }));
    } else {
      pointG.appendChild(svgEl("circle", { cx: sx, cy: sy, r: 6, class: dotClasses.join(" ") }));
    }

    pointG.addEventListener("mouseenter", () => {
      showFitTooltip(job, fitInfo, conf, sx, sy, pointG);
      renderFitInspector(job, fitInfo, conf);
    });
    pointG.addEventListener("mouseleave", hideFitTooltip);
    pointG.addEventListener("focus", () => {
      showFitTooltip(job, fitInfo, conf, sx, sy, pointG);
      renderFitInspector(job, fitInfo, conf);
    });
    pointG.addEventListener("blur", hideFitTooltip);

    nodes.push(pointG);

    if (state.selectedFitJobId && job.job_id === state.selectedFitJobId) {
      restoredInspector = item;
    }
  }

  els.fitmapSvg.replaceChildren(...nodes);

  if (restoredInspector) {
    renderFitInspector(restoredInspector.job, restoredInspector.fitInfo, restoredInspector.conf);
  } else {
    renderFitInspector(null, null, 0);
  }

  // Render Top Sweet-Spot Table (top 10 by combined weighted geometric Sweet-Spot score)
  const topRanked = [...plotted]
    .sort((a, b) => {
      const scoreA = getCombinedScore(a.job);
      const scoreB = getCombinedScore(b.job);
      if (scoreB !== scoreA) return scoreB - scoreA;
      return b.fitInfo.score - a.fitInfo.score;
    })
    .slice(0, 10);

  if (els.fitmapTopCount) els.fitmapTopCount.textContent = String(topRanked.length);
  if (els.fitmapTopEmpty && els.fitmapTopWrap && els.fitmapTopBody) {
    const hasTop = topRanked.length > 0;
    els.fitmapTopEmpty.hidden = hasTop;
    els.fitmapTopWrap.hidden = !hasTop;
    if (hasTop) {
      els.fitmapTopBody.replaceChildren(
        ...topRanked.map(({ job, conf, fitInfo }) => {
          const tr = document.createElement("tr");
          const titleTh = document.createElement("th");
          titleTh.scope = "row";
          const displayTitle = job.title_en || job.title || "Untitled Position";
          const href = safeHttpsUrl(job.url);
          if (href) {
            const a = el("a", "", displayTitle);
            a.href = href;
            a.target = "_blank";
            a.rel = "noopener noreferrer";
            titleTh.appendChild(a);
          } else {
            titleTh.textContent = displayTitle;
          }
          if (job.source === "proactive_discovery") {
            titleTh.appendChild(el("span", "tag-proactive", "[Proactive]"));
          }
          tr.appendChild(titleTh);

          tr.appendChild(el("td", "", `[${job.country || "DE"}] ${job.university_short || job.university_name}`));
          tr.appendChild(el("td", "num", `${conf}%`));
          tr.appendChild(el("td", "num", `${fitInfo.score}%${fitInfo.estimated ? "*" : ""}`));

          const dlTd = document.createElement("td");
          if (job.deadline) {
            const days = daysUntilDeadline(job.deadline);
            const suffix = days !== null && days >= 0 ? ` (${days}d)` : "";
            const sp = el("span", days !== null && days >= 0 && days <= 14 ? "deadline-urgent" : "", `${formatDeadlineDate(job.deadline)}${suffix}`);
            dlTd.appendChild(sp);
          } else {
            dlTd.textContent = "—";
          }
          tr.appendChild(dlTd);

          tr.appendChild(el("td", "", fitInfo.note || "—"));
          return tr;
        })
      );
    } else {
      els.fitmapTopBody.replaceChildren();
    }
  }
}

function bindEvents() {
  const viewTabs = [
    [els.tabBtnPositions, "positions"],
    [els.tabBtnSaved, "saved"],
    [els.tabBtnApplied, "applied"],
    [els.tabBtnHidden, "hidden"],
    [els.tabBtnFitmap, "fitmap"],
    [els.tabBtnUniversities, "universities"],
    [els.tabBtnAgent, "agent"],
  ].filter(([btn]) => Boolean(btn));

  viewTabs.forEach(([btn, name], idx) => {
    btn.addEventListener("click", () => switchTab(name));
    btn.addEventListener("keydown", (e) => {
      let nextIdx = -1;
      if (e.key === "ArrowRight") nextIdx = (idx + 1) % viewTabs.length;
      else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + viewTabs.length) % viewTabs.length;
      else if (e.key === "Home") nextIdx = 0;
      else if (e.key === "End") nextIdx = viewTabs.length - 1;
      else return;

      e.preventDefault();
      const [nextBtn, nextName] = viewTabs[nextIdx];
      switchTab(nextName);
      nextBtn.focus();
    });
  });

  // Sync active tab when browser Find-in-page reveals a hidden="until-found" panel
  els.panelPositions.addEventListener("beforematch", () => switchTab("positions"));
  if (els.panelFitmap) {
    els.panelFitmap.addEventListener("beforematch", () => switchTab("fitmap"));
  }
  els.panelUniversities.addEventListener("beforematch", () => switchTab("universities"));
  if (els.panelAgent) {
    els.panelAgent.addEventListener("beforematch", () => switchTab("agent"));
  }

  let searchTimer = null;
  els.searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = els.searchInput.value;
      writeStateToUrl();
      renderPositions();
    }, 100);
  });

  els.filterRole.addEventListener("change", () => {
    state.role = els.filterRole.value;
    if (state.role === "student_assistant" && !state.showStudents) {
      state.showStudents = true;
      els.toggleStudents.checked = true;
    }
    writeStateToUrl();
    renderPositions();
  });

  if (els.compactToggle) {
    els.compactToggle.addEventListener("click", () => applyCompact(!state.compact));
  }

  if (els.statBtnMatched) {
    els.statBtnMatched.addEventListener("click", () => {
      state.tab = "positions";
      state.unseenOnly = false;
      state.source = "all";
      state.urgentOnly = false;
      syncControlsFromState();
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.statBtnNew) {
    els.statBtnNew.addEventListener("click", () => {
      state.tab = "positions";
      state.unseenOnly = !state.unseenOnly;
      syncControlsFromState();
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.statBtnProactive) {
    els.statBtnProactive.addEventListener("click", () => {
      state.tab = "positions";
      state.source = state.source === "proactive_discovery" ? "all" : "proactive_discovery";
      syncControlsFromState();
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.statBtnUrgent) {
    els.statBtnUrgent.addEventListener("click", () => {
      state.tab = "positions";
      state.urgentOnly = !state.urgentOnly;
      if (state.urgentOnly) state.sort = "deadline";
      syncControlsFromState();
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.toggleUnseen) {
    els.toggleUnseen.addEventListener("change", () => {
      state.unseenOnly = els.toggleUnseen.checked;
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.btnMarkSeen) {
    els.btnMarkSeen.addEventListener("click", markAllSeen);
  }
  if (els.btnTriageExport) {
    els.btnTriageExport.addEventListener("click", exportTriageJson);
  }
  if (els.btnTriageImport) {
    els.btnTriageImport.addEventListener("click", () => {
      if (els.triageImportInput) els.triageImportInput.click();
    });
  }

  if (els.filterSource) {
    els.filterSource.addEventListener("change", () => {
      state.source = els.filterSource.value;
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.toggleUrgent) {
    els.toggleUrgent.addEventListener("change", () => {
      state.urgentOnly = els.toggleUrgent.checked;
      if (state.urgentOnly && state.sort === "relevance") {
        state.sort = "deadline";
        els.sortSelect.value = "deadline";
      }
      writeStateToUrl();
      renderHeaderStats();
      renderPositions();
    });
  }

  if (els.triageImportInput) {
    els.triageImportInput.addEventListener("change", async () => {
      const file = els.triageImportInput.files && els.triageImportInput.files[0];
      els.triageImportInput.value = "";
      if (!file) return;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        state.triage = normalizeTriagePayload(parsed);
        writeStoredTriage();
        renderHeaderStats();
        renderPositions();
      } catch {
        els.resultsMeta.textContent = "Could not import triage JSON (invalid file format).";
      }
    });
  }

  els.filterTier.addEventListener("change", () => {
    state.tier = els.filterTier.value;
    writeStateToUrl();
    renderPositions();
  });

  els.filterState.addEventListener("change", () => {
    state.bundesland = els.filterState.value;
    writeStateToUrl();
    renderPositions();
  });

  els.sortSelect.addEventListener("change", () => {
    state.sort = els.sortSelect.value;
    writeStateToUrl();
    renderPositions();
  });

  els.toggleStudents.addEventListener("change", () => {
    state.showStudents = els.toggleStudents.checked;
    if (!state.showStudents && state.role === "student_assistant") {
      state.role = "all";
      els.filterRole.value = "all";
    }
    writeStateToUrl();
    renderPositions();
  });

  els.toggleBorderline.addEventListener("change", () => {
    state.showBorderline = els.toggleBorderline.checked;
    writeStateToUrl();
    renderPositions();
  });

  els.toggleHideExpired.addEventListener("change", () => {
    state.hideExpired = els.toggleHideExpired.checked;
    writeStateToUrl();
    renderPositions();
  });

  els.resetBtn.addEventListener("click", () => {
    state.q = "";
    state.category = "all";
    state.role = "all";
    state.source = "all";
    state.tier = "all";
    state.bundesland = "all";
    state.sort = "relevance";
    state.unseenOnly = false;
    state.urgentOnly = false;
    state.showStudents = false;
    state.showBorderline = false;
    state.hideExpired = true;
    state.focusedIndex = -1;
    syncControlsFromState();
    writeStateToUrl();
    renderHeaderStats();
    renderPositions();
  });

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
    const inInput = tag === "input" || tag === "textarea" || tag === "select";

    if (e.key === "Escape") {
      hideFitTooltip();
      if (inInput && e.target && typeof e.target.blur === "function") {
        e.target.blur();
      } else if (state.focusedIndex !== -1) {
        state.focusedIndex = -1;
        els.jobsList.querySelectorAll(".is-kbd-focused").forEach((n) => n.classList.remove("is-kbd-focused"));
      }
      return;
    }

    if (inInput) return;

    if (e.key === "/") {
      e.preventDefault();
      if (state.tab === "universities" && els.uniSearchInput) {
        els.uniSearchInput.focus();
        els.uniSearchInput.select();
      } else if (state.tab === "agent" && els.auditRejSearch) {
        els.auditRejSearch.focus();
        els.auditRejSearch.select();
      } else if (state.tab === "fitmap" && els.fitmapSearch) {
        els.fitmapSearch.focus();
        els.fitmapSearch.select();
      } else {
        els.searchInput.focus();
        els.searchInput.select();
      }
      return;
    }

    if (e.key === "c") {
      applyCompact(!state.compact);
      return;
    }

    if (state.tab === "universities" || state.tab === "agent" || state.tab === "fitmap" || !state.renderedJobs.length) return;

    if (e.key === "j") {
      e.preventDefault();
      setKeyboardFocus(state.focusedIndex < 0 ? 0 : state.focusedIndex + 1);
    } else if (e.key === "k") {
      e.preventDefault();
      setKeyboardFocus(state.focusedIndex <= 0 ? 0 : state.focusedIndex - 1);
    } else if (state.focusedIndex >= 0 && state.focusedIndex < state.renderedJobs.length) {
      const focusedJob = state.renderedJobs[state.focusedIndex];
      if (!focusedJob) return;
      if (e.key === "o") {
        const href = safeHttpsUrl(focusedJob.url);
        if (href) window.open(href, "_blank", "noopener,noreferrer");
      } else if (e.key === "s") {
        toggleTriageFlag("saved", focusedJob.job_id);
      } else if (e.key === "a") {
        toggleTriageFlag("applied", focusedJob.job_id);
      } else if (e.key === "x") {
        toggleTriageFlag("hidden", focusedJob.job_id);
      }
    }
  });

  els.uniSearchInput.addEventListener("input", () => {
    state.uniQuery = els.uniSearchInput.value;
    renderUniversities();
  });

  els.uniTierFilter.addEventListener("change", () => {
    state.uniTier = els.uniTierFilter.value;
    renderUniversities();
  });

  if (els.uniIssuesOnly) {
    els.uniIssuesOnly.addEventListener("change", () => {
      state.uniIssuesOnly = els.uniIssuesOnly.checked;
      renderUniversities();
    });
  }

  if (els.uniFixesOnly) {
    els.uniFixesOnly.addEventListener("change", () => {
      state.uniFixesOnly = els.uniFixesOnly.checked;
      renderUniversities();
    });
  }

  if (els.btnCopyFixes) {
    els.btnCopyFixes.addEventListener("click", () => {
      const items = getSuggestionsList();
      if (!items.length) return;
      copyTextWithFeedback(els.btnCopyFixes, formatFixPrompt(items));
    });
  }

  if (els.auditRejSearch) {
    let auditTimer = null;
    els.auditRejSearch.addEventListener("input", () => {
      clearTimeout(auditTimer);
      auditTimer = setTimeout(() => {
        state.auditRejQuery = els.auditRejSearch.value;
        renderAgentAudit();
      }, 100);
    });
  }

  if (els.auditRejUni) {
    els.auditRejUni.addEventListener("change", () => {
      state.auditRejUni = els.auditRejUni.value;
      renderAgentAudit();
    });
  }

  if (els.auditHideNoise) {
    els.auditHideNoise.addEventListener("change", () => {
      state.auditHideNoise = els.auditHideNoise.checked;
      renderAgentAudit();
    });
  }

  // Fit Map controls (synced with shared filter state)
  if (els.fitmapSvg) {
    els.fitmapSvg.addEventListener("mouseleave", hideFitTooltip);
  }

  if (els.fitmapPhd) {
    els.fitmapPhd.addEventListener("change", () => {
      state.fitIncludePhd = els.fitmapPhd.checked;
      renderFitMap();
    });
  }

  if (els.fitmapSearch) {
    let fitSearchTimer = null;
    els.fitmapSearch.addEventListener("input", () => {
      clearTimeout(fitSearchTimer);
      fitSearchTimer = setTimeout(() => {
        state.q = els.fitmapSearch.value;
        els.searchInput.value = state.q;
        writeStateToUrl();
        renderFitMap();
      }, 100);
    });
  }

  if (els.fitmapRole) {
    els.fitmapRole.addEventListener("change", () => {
      state.role = els.fitmapRole.value;
      els.filterRole.value = state.role;
      if (state.role === "student_assistant" && !state.showStudents) {
        state.showStudents = true;
        els.toggleStudents.checked = true;
        if (els.fitmapStudents) els.fitmapStudents.checked = true;
      }
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapSource) {
    els.fitmapSource.addEventListener("change", () => {
      state.source = els.fitmapSource.value;
      if (els.filterSource) els.filterSource.value = state.source;
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapUnseen) {
    els.fitmapUnseen.addEventListener("change", () => {
      state.unseenOnly = els.fitmapUnseen.checked;
      if (els.toggleUnseen) els.toggleUnseen.checked = state.unseenOnly;
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapUrgent) {
    els.fitmapUrgent.addEventListener("change", () => {
      state.urgentOnly = els.fitmapUrgent.checked;
      if (els.toggleUrgent) els.toggleUrgent.checked = state.urgentOnly;
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapBorderline) {
    els.fitmapBorderline.addEventListener("change", () => {
      state.showBorderline = els.fitmapBorderline.checked;
      els.toggleBorderline.checked = state.showBorderline;
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapStudents) {
    els.fitmapStudents.addEventListener("change", () => {
      state.showStudents = els.fitmapStudents.checked;
      els.toggleStudents.checked = state.showStudents;
      writeStateToUrl();
      renderFitMap();
    });
  }

  if (els.fitmapHideApplied) {
    els.fitmapHideApplied.addEventListener("change", () => {
      state.fitHideApplied = els.fitmapHideApplied.checked;
      renderFitMap();
    });
  }
}

function createFetchOptions() {
  const opts = { cache: "no-store" };
  if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") {
    opts.signal = AbortSignal.timeout(15_000);
  }
  return opts;
}

async function init() {
  initTheme();
  state.triage = readStoredTriage();
  applyCompact(readStoredCompact());
  readStateFromUrl();
  bindEvents();

  try {
    const [jobsRes, statusRes, agentLogRes] = await Promise.all([
      fetch("./data/jobs.json", createFetchOptions()),
      fetch("./data/status.json", createFetchOptions()),
      fetch("./data/agent_log.json", createFetchOptions()).catch(() => null),
    ]);
    if (!jobsRes.ok || !statusRes.ok) {
      throw new Error(`HTTP ${jobsRes.status}/${statusRes.status}`);
    }
    state.jobsData = await jobsRes.json();
    state.statusData = await statusRes.json();
    if (agentLogRes && agentLogRes.ok) {
      try {
        state.agentLog = await agentLogRes.json();
      } catch {
        state.agentLog = null;
      }
    }

    populateStateDropdown(state.statusData.universities || [], state.jobsData.jobs || []);
    populateAuditUniDropdown();
    syncControlsFromState();
    if (els.moreFilters && countFoldedFilters() > 0) els.moreFilters.open = true;
    renderPipelineBanner();
    renderHeaderStats();
    renderPositions();
    renderFitMap();
    renderUniversities();
    renderAgentAudit();
  } catch (err) {
    els.resultsMeta.textContent = "Could not load job data.";
    els.emptyState.hidden = false;
    const msg =
      err instanceof DOMException && err.name === "TimeoutError"
        ? "Request timed out after 15s"
        : err instanceof Error
          ? err.message
          : String(err);
    els.emptyStateMessage.textContent = ` (${msg})`;
  }
}

init();
