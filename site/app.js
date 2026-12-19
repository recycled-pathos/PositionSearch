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
const PRIMARY_TABS = ["positions", "saved", "applied", "hidden", "universities"];
const TRIAGE_TABS = new Set(["saved", "applied", "hidden"]);

const state = {
  jobsData: null,
  statusData: null,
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
  focusedIndex: -1,
  renderedJobs: [],
  triage: { saved: {}, applied: {}, hidden: {}, lastSeenAt: null },
};

const els = {
  colorSchemeMeta: document.querySelector('meta[name="color-scheme"]'),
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
  tabBtnPositions: document.getElementById("tab-btn-positions"),
  tabBtnSaved: document.getElementById("tab-btn-saved"),
  tabBtnApplied: document.getElementById("tab-btn-applied"),
  tabBtnHidden: document.getElementById("tab-btn-hidden"),
  tabBtnUniversities: document.getElementById("tab-btn-universities"),
  tabCountPositions: document.getElementById("tab-count-positions"),
  tabCountSaved: document.getElementById("tab-count-saved"),
  tabCountApplied: document.getElementById("tab-count-applied"),
  tabCountHidden: document.getElementById("tab-count-hidden"),
  tabCountUniversities: document.getElementById("tab-count-universities"),
  panelPositions: document.getElementById("panel-positions"),
  panelUniversities: document.getElementById("panel-universities"),
  searchInput: document.getElementById("search-input"),
  resetBtn: document.getElementById("reset-filters"),
  categoryPills: document.getElementById("category-pills"),
  filterRole: document.getElementById("filter-role"),
  filterSource: document.getElementById("filter-source"),
  filterTier: document.getElementById("filter-tier"),
  filterState: document.getElementById("filter-state"),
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
  healthSummary: document.getElementById("health-summary"),
  uniTableBody: document.getElementById("uni-table-body"),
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
}

function markAllSeen() {
  state.triage.lastSeenAt = new Date().toISOString();
  writeStoredTriage();
  renderHeaderStats();
  renderPositions();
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
  const isTriage = TRIAGE_TABS.has(state.tab);
  if (isUnis && state.country !== "all" && !CORE_COUNTRIES.includes(state.country)) {
    state.country = "all";
  }

  const tabButtons = [
    [els.tabBtnPositions, "positions"],
    [els.tabBtnSaved, "saved"],
    [els.tabBtnApplied, "applied"],
    [els.tabBtnHidden, "hidden"],
    [els.tabBtnUniversities, "universities"],
  ];
  for (const [btn, name] of tabButtons) {
    if (!btn) continue;
    const active = state.tab === name;
    btn.setAttribute("aria-selected", String(active));
    btn.tabIndex = active ? 0 : -1;
  }

  setPanelHidden(els.panelPositions, isUnis);
  setPanelHidden(els.panelUniversities, !isUnis);

  // Country tabs apply to Open Positions and Universities; Saved/Applied/Hidden are cross-country
  if (els.countryTabs) {
    els.countryTabs.hidden = isTriage;
  }

  if (isUnis) {
    renderCountryTabs();
    renderUniversities();
  } else {
    renderHeaderStats();
    renderPositions();
  }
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
}

function buildJobRow(job, index) {
  const jid = job.job_id;
  const isSaved = Boolean(state.triage.saved[jid]);
  const isApplied = Boolean(state.triage.applied[jid]);
  const isHidden = Boolean(state.triage.hidden[jid]);

  const classes = ["job-row"];
  if (job.status_tier === "borderline") classes.push("is-borderline");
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
  if (job.llm_classified && job.llm_relevant) {
    const label = job.llm_confidence ? `[AI ${job.llm_confidence}%]` : "[AI]";
    headMain.appendChild(el("span", "tag-ai", label));
  }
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

  head.appendChild(actions);
  li.appendChild(head);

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

  const meta = el("div", "job-meta");
  const loc = job.city ? `${job.university_short || job.university_name} (${job.city})` : (job.university_short || job.university_name);
  const primaryParts = [
    loc,
    ROLE_LABELS[job.role_type] || "Position",
    job.pay_grade || null,
  ].filter(Boolean);
  meta.appendChild(document.createTextNode(primaryParts.join(" · ")));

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
  }

  const cats = job.categories || [];
  if (cats.length) {
    const catsWrap = el("span", "meta-cats");
    catsWrap.appendChild(document.createTextNode(" · "));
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
    meta.appendChild(catsWrap);
  }

  if (job.first_seen) {
    const discSpan = el("span", "meta-discovered");
    discSpan.appendChild(document.createTextNode(" · Seen: "));
    const seenTime = el("time", "", formatTimestamp(job.first_seen));
    seenTime.dateTime = job.first_seen;
    discSpan.appendChild(seenTime);
    meta.appendChild(discSpan);
  }

  li.appendChild(meta);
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

function renderUniversities() {
  const allUnis = (state.statusData && state.statusData.universities) || [];
  const countryUnis = allUnis.filter((u) => {
    const c = u.country || "DE";
    return state.country === "all" || c === state.country;
  });

  els.tabCountUniversities.textContent = String(countryUnis.length);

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
  els.healthSummary.textContent = summaryParts.join(" | ");

  const q = state.uniQuery.trim().toLowerCase();
  const filtered = countryUnis.filter((u) => {
    if (state.uniTier !== "all" && u.tier !== state.uniTier) return false;
    if (q) {
      const c = u.country || "DE";
      const hay = `${u.name} ${u.short_name} ${c} ${COUNTRY_LABELS[c] || ""} ${u.city} ${u.state} ${u.focus}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const rows = filtered.map((u) => {
    const tr = document.createElement("tr");
    const c = u.country || "DE";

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

function bindEvents() {
  const viewTabs = [
    [els.tabBtnPositions, "positions"],
    [els.tabBtnSaved, "saved"],
    [els.tabBtnApplied, "applied"],
    [els.tabBtnHidden, "hidden"],
    [els.tabBtnUniversities, "universities"],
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
  els.panelUniversities.addEventListener("beforematch", () => switchTab("universities"));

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
      if (state.tab === "universities") switchTab("positions");
      els.searchInput.focus();
      els.searchInput.select();
      return;
    }

    if (e.key === "c") {
      applyCompact(!state.compact);
      return;
    }

    if (state.tab === "universities" || !state.renderedJobs.length) return;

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
    const [jobsRes, statusRes] = await Promise.all([
      fetch("./data/jobs.json", createFetchOptions()),
      fetch("./data/status.json", createFetchOptions()),
    ]);
    if (!jobsRes.ok || !statusRes.ok) {
      throw new Error(`HTTP ${jobsRes.status}/${statusRes.status}`);
    }
    state.jobsData = await jobsRes.json();
    state.statusData = await statusRes.json();

    populateStateDropdown(state.statusData.universities || [], state.jobsData.jobs || []);
    syncControlsFromState();
    renderHeaderStats();
    renderPositions();
    renderUniversities();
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
