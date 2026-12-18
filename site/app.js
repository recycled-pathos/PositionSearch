/**
 * KunstTech Jobs — Style B (2001 Net.Art / Minimal HTML)
 * Strictly relative data paths (./data/...) and XSS-safe DOM construction.
 */

const COUNTRY_ORDER = ["all", "DE", "DK", "SE", "NO", "FI", "CA"];

const COUNTRY_LABELS = {
  all: "All",
  DE: "Germany",
  DK: "Denmark",
  SE: "Sweden",
  NO: "Norway",
  FI: "Finland",
  CA: "Canada",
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
};

const state = {
  jobsData: null,
  statusData: null,
  country: "all",
  tab: "positions",
  q: "",
  category: "all",
  role: "all",
  tier: "all",
  bundesland: "all",
  sort: "relevance",
  showStudents: false,
  showBorderline: false,
  hideExpired: true,
  uniQuery: "",
  uniTier: "all",
};

const els = {
  statMatched: document.getElementById("stat-matched"),
  statNew: document.getElementById("stat-new"),
  statUnis: document.getElementById("stat-unis"),
  statUpdated: document.getElementById("stat-updated"),
  statClassifier: document.getElementById("stat-classifier"),
  themeToggle: document.getElementById("theme-toggle"),
  countryTabs: document.getElementById("country-tabs"),
  tabBtnPositions: document.getElementById("tab-btn-positions"),
  tabBtnUniversities: document.getElementById("tab-btn-universities"),
  tabCountPositions: document.getElementById("tab-count-positions"),
  tabCountUniversities: document.getElementById("tab-count-universities"),
  panelPositions: document.getElementById("panel-positions"),
  panelUniversities: document.getElementById("panel-universities"),
  searchInput: document.getElementById("search-input"),
  resetBtn: document.getElementById("reset-filters"),
  categoryPills: document.getElementById("category-pills"),
  filterRole: document.getElementById("filter-role"),
  filterTier: document.getElementById("filter-tier"),
  filterState: document.getElementById("filter-state"),
  sortSelect: document.getElementById("sort-select"),
  toggleStudents: document.getElementById("toggle-students"),
  toggleBorderline: document.getElementById("toggle-borderline"),
  toggleHideExpired: document.getElementById("toggle-hide-expired"),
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

function isNewWithin48h(isoString) {
  if (!isoString) return false;
  const ts = Date.parse(isoString);
  if (Number.isNaN(ts)) return false;
  return Date.now() - ts <= 48 * 60 * 60 * 1000;
}

function daysUntilDeadline(deadlineIso) {
  if (!deadlineIso) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const target = new Date(`${deadlineIso}T00:00:00`);
  if (Number.isNaN(target.getTime())) return null;
  return Math.round((target.getTime() - today.getTime()) / (24 * 60 * 60 * 1000));
}

function formatGermanDate(isoDate) {
  if (!isoDate || !/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return isoDate || "";
  const [y, m, d] = isoDate.split("-");
  return `${d}.${m}.${y}`;
}

function formatTimestamp(isoString) {
  if (!isoString) return "—";
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return isoString;
  return dt.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

function initTheme() {
  const stored = localStorage.getItem("kunsttech-invert");
  applyInvert(stored === "1");
  els.themeToggle.addEventListener("click", (e) => {
    e.preventDefault();
    const next = !document.body.classList.contains("theme-inverted");
    localStorage.setItem("kunsttech-invert", next ? "1" : "0");
    applyInvert(next);
  });
}

function applyInvert(inverted) {
  document.body.classList.toggle("theme-inverted", inverted);
  els.themeToggle.textContent = inverted ? "[Standard]" : "[Invert]";
}

function readStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const rawCountry = (params.get("country") || "").toUpperCase();
  if (COUNTRY_ORDER.includes(rawCountry)) state.country = rawCountry;
  if (params.get("tab") === "universities") state.tab = "universities";
  if (params.has("q")) state.q = params.get("q") || "";
  if (params.has("cat")) state.category = params.get("cat") || "all";
  if (params.has("role")) state.role = params.get("role") || "all";
  if (params.has("tier")) state.tier = params.get("tier") || "all";
  if (params.has("state")) state.bundesland = params.get("state") || "all";
  if (params.has("sort")) state.sort = params.get("sort") || "relevance";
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
  els.filterTier.value = state.tier;
  els.filterState.value = state.bundesland;
  els.sortSelect.value = state.sort;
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
  if (state.tier !== "all") params.set("tier", state.tier);
  if (state.bundesland !== "all") params.set("state", state.bundesland);
  if (state.sort !== "relevance") params.set("sort", state.sort);
  if (state.showStudents) params.set("students", "1");
  if (state.showBorderline) params.set("borderline", "1");
  if (!state.hideExpired) params.set("expired", "1");

  const qs = params.toString();
  const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
  window.history.replaceState(null, "", nextUrl);
}

function switchTab(tabName, updateUrl = true) {
  state.tab = tabName === "universities" ? "universities" : "positions";
  const isPos = state.tab === "positions";
  els.tabBtnPositions.classList.toggle("is-current", isPos);
  els.tabBtnPositions.setAttribute("aria-selected", String(isPos));
  els.panelPositions.classList.toggle("is-hidden", !isPos);

  els.tabBtnUniversities.classList.toggle("is-current", !isPos);
  els.tabBtnUniversities.setAttribute("aria-selected", String(!isPos));
  els.panelUniversities.classList.toggle("is-hidden", isPos);

  renderCountryTabs();
  if (updateUrl) writeStateToUrl();
}

function selectCountry(code, updateUrl = true) {
  state.country = COUNTRY_ORDER.includes(code) ? code : "all";
  state.bundesland = "all";
  populateStateDropdown((state.statusData && state.statusData.universities) || []);
  renderCountryTabs();
  renderPositions();
  renderUniversities();
  if (updateUrl) writeStateToUrl();
}

function populateStateDropdown(universities) {
  const scoped = (universities || []).filter((u) => {
    const c = u.country || "DE";
    return state.country === "all" || c === state.country;
  });
  const states = Array.from(
    new Set(scoped.map((u) => u.state).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b, "en"));

  els.filterState.textContent = "";
  const allOpt = el("option", "", "All regions");
  allOpt.value = "all";
  els.filterState.appendChild(allOpt);
  for (const st of states) {
    const opt = el("option", "", st);
    opt.value = st;
    els.filterState.appendChild(opt);
  }
  if (states.includes(state.bundesland)) {
    els.filterState.value = state.bundesland;
  } else {
    state.bundesland = "all";
  }
}

function getBaseEligibleJobs(countryFilter = state.country) {
  const all = (state.jobsData && state.jobsData.jobs) || [];
  return all.filter((job) => {
    const jobCountry = job.country || "DE";
    if (countryFilter !== "all" && jobCountry !== countryFilter) return false;
    if (!state.showBorderline && job.status_tier !== "matched") return false;
    if (!state.showStudents && job.is_student_role) return false;
    if (state.hideExpired && job.deadline) {
      const days = daysUntilDeadline(job.deadline);
      if (days !== null && days < 0) return false;
    }
    return true;
  });
}

function getFilteredJobs() {
  const query = state.q.trim().toLowerCase();
  const filtered = getBaseEligibleJobs().filter((job) => {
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

  filtered.sort((a, b) => {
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

  return filtered;
}

function renderHeaderStats() {
  const jobs = (state.jobsData && state.jobsData.jobs) || [];
  const activeMatched = jobs.filter((j) => {
    if (j.status_tier !== "matched" || j.is_student_role) return false;
    if (j.deadline) {
      const days = daysUntilDeadline(j.deadline);
      if (days !== null && days < 0) return false;
    }
    return true;
  });
  const newCount = activeMatched.filter((j) => isNewWithin48h(j.first_seen)).length;

  const unis = (state.statusData && state.statusData.universities) || [];
  els.statMatched.textContent = String(activeMatched.length);
  els.statNew.textContent = String(newCount);
  els.statUnis.textContent = String(unis.length || (state.jobsData && state.jobsData.institution_count) || 86);
  els.statUpdated.textContent = formatTimestamp(state.jobsData && state.jobsData.generated_at);

  const llm = (state.jobsData && state.jobsData.llm) || {};
  const modeMap = {
    hybrid_gemini: llm.model || "gemini-3.5-flash-lite",
    hybrid_llm: llm.model || "LLM",
    deterministic_fallback: "deterministic (fallback)",
    deterministic_only: "deterministic",
    offline_seed: "awaiting first run",
  };
  els.statClassifier.textContent = modeMap[llm.mode] || "deterministic";

  if (state.jobsData && state.jobsData.is_seed) {
    els.seedBanner.classList.remove("is-hidden");
    els.seedBanner.textContent =
      "Initial repository setup — awaiting the first scheduled GitHub Actions scrape (06:23 & 18:23 UTC).";
  } else {
    els.seedBanner.classList.add("is-hidden");
  }
}

function renderCountryTabs() {
  if (!els.countryTabs) return;
  const counts = { all: 0 };
  for (const code of COUNTRY_ORDER) counts[code] = 0;

  if (state.tab === "universities") {
    const unis = (state.statusData && state.statusData.universities) || [];
    counts.all = unis.length;
    for (const u of unis) {
      const c = u.country || "DE";
      if (counts[c] !== undefined) counts[c] += 1;
    }
  } else {
    const allEligible = getBaseEligibleJobs("all");
    counts.all = allEligible.length;
    for (const job of allEligible) {
      const c = job.country || "DE";
      if (counts[c] !== undefined) counts[c] += 1;
    }
  }

  els.countryTabs.textContent = "";
  els.countryTabs.appendChild(el("span", "country-tabs-label", "Country:"));
  els.countryTabs.appendChild(document.createTextNode(" [ "));

  COUNTRY_ORDER.forEach((code, idx) => {
    if (idx > 0) els.countryTabs.appendChild(document.createTextNode(" | "));
    const isSelected = state.country === code;
    const label = `${COUNTRY_LABELS[code]} (${counts[code] || 0})`;
    const a = el("a", isSelected ? "is-current" : "", label);
    a.href = code === "all" ? "#country-all" : `?country=${code}`;
    a.setAttribute("role", "tab");
    a.setAttribute("aria-selected", String(isSelected));
    a.setAttribute("tabindex", isSelected ? "0" : "-1");
    a.dataset.country = code;
    a.addEventListener("click", (e) => {
      e.preventDefault();
      selectCountry(code);
    });
    a.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      const delta = e.key === "ArrowRight" ? 1 : -1;
      const nextCode = COUNTRY_ORDER[(idx + delta + COUNTRY_ORDER.length) % COUNTRY_ORDER.length];
      selectCountry(nextCode);
      const nextLink = els.countryTabs.querySelector(`a[data-country="${nextCode}"]`);
      if (nextLink) nextLink.focus();
    });
    els.countryTabs.appendChild(a);
  });

  els.countryTabs.appendChild(document.createTextNode(" ]"));
}

function renderCategoryBar() {
  const baseJobs = getBaseEligibleJobs();
  const counts = { all: baseJobs.length };
  for (const key of Object.keys(CATEGORY_LABELS)) counts[key] = 0;
  for (const job of baseJobs) {
    for (const cat of job.categories || []) {
      if (counts[cat] !== undefined) counts[cat] += 1;
    }
  }

  els.categoryPills.textContent = "";
  els.categoryPills.appendChild(document.createTextNode("Topics: [ "));
  const items = [["all", "All"], ...Object.entries(CATEGORY_LABELS)];
  items.forEach(([id, label], idx) => {
    if (idx > 0) els.categoryPills.appendChild(document.createTextNode(" | "));
    const a = el("a", state.category === id ? "is-active" : "", `${label} (${counts[id] || 0})`);
    a.href = `#topic-${id}`;
    a.addEventListener("click", (e) => {
      e.preventDefault();
      state.category = id;
      writeStateToUrl();
      renderPositions();
    });
    els.categoryPills.appendChild(a);
  });
  els.categoryPills.appendChild(document.createTextNode(" ]"));
}

function buildJobRow(job) {
  const li = el("li", `job-row${job.status_tier === "borderline" ? " is-borderline" : ""}`);

  const head = el("div", "job-head");
  if (isNewWithin48h(job.first_seen)) {
    head.appendChild(el("span", "tag-new", "[NEW]"));
  }
  const jobCountry = job.country || "DE";
  if (state.country === "all") {
    head.appendChild(el("span", "tag-country", `[${jobCountry}]`));
  }

  const origTitle = (job.title || "Untitled Position").trim();
  const translatedTitle = (job.title_en || "").trim();
  const hasTranslation =
    Boolean(translatedTitle) && translatedTitle.toLowerCase() !== origTitle.toLowerCase();
  const displayTitle = hasTranslation ? translatedTitle : origTitle;

  const href = safeHttpsUrl(job.url);
  if (href) {
    const link = el("a", "", displayTitle);
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    head.appendChild(link);
  } else {
    head.appendChild(el("strong", "", displayTitle));
  }

  if (job.llm_classified && job.llm_relevant) {
    const label = job.llm_confidence ? `[AI ${job.llm_confidence}%]` : "[AI]";
    head.appendChild(el("span", "tag-ai", label));
  }
  if (job.is_student_role) {
    head.appendChild(el("span", "tag-student", "[SHK]"));
  }
  if (job.status_tier === "borderline") {
    head.appendChild(el("span", "tag-borderline", "[broader]"));
  }
  li.appendChild(head);

  if (hasTranslation) {
    li.appendChild(el("div", "job-orig", origTitle));
  }

  const summaryText =
    job.summary_en ||
    (job.snippet ? `${job.snippet.slice(0, 220)}${job.snippet.length > 220 ? "…" : ""}` : "");
  if (summaryText) {
    li.appendChild(el("div", "job-summary", summaryText));
  }

  const meta = el("div", "job-meta");
  const loc = job.city ? `${job.university_short || job.university_name} (${job.city})` : (job.university_short || job.university_name);
  const catTags = (job.categories || []).map((c) => `#${c}`).join(" ");
  const parts = [
    loc,
    ROLE_LABELS[job.role_type] || "Position",
    job.pay_grade || null,
    catTags || null,
  ].filter(Boolean);
  meta.appendChild(document.createTextNode(parts.join(" | ")));

  if (job.deadline) {
    meta.appendChild(document.createTextNode(" | Deadline: "));
    const days = daysUntilDeadline(job.deadline);
    let dlText = formatGermanDate(job.deadline);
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
    meta.appendChild(el("span", urgent ? "deadline-urgent" : "", dlText));
  }

  if (job.first_seen) {
    meta.appendChild(document.createTextNode(` | Seen: ${formatGermanDate(job.first_seen.slice(0, 10))}`));
  }

  li.appendChild(meta);
  return li;
}

function renderPositions() {
  renderCountryTabs();
  renderCategoryBar();
  const filtered = getFilteredJobs();
  els.tabCountPositions.textContent = String(filtered.length);
  const countrySuffix = state.country === "all" ? "" : ` in ${COUNTRY_LABELS[state.country]}`;
  els.resultsMeta.textContent = `Showing ${filtered.length} position${filtered.length === 1 ? "" : "s"}${countrySuffix} (sorted by ${state.sort}):`;

  els.jobsList.textContent = "";
  if (filtered.length === 0) {
    els.emptyState.classList.remove("is-hidden");
    const totalAll = ((state.jobsData && state.jobsData.jobs) || []).length;
    els.emptyStateMessage.textContent =
      totalAll === 0
        ? " No postings loaded yet. Check the Monitored Universities tab for direct official links."
        : " Try switching country tabs, clearing a filter, or enabling broader / student roles.";
    return;
  }

  els.emptyState.classList.add("is-hidden");
  const frag = document.createDocumentFragment();
  for (const job of filtered) {
    frag.appendChild(buildJobRow(job));
  }
  els.jobsList.appendChild(frag);
}

function renderStatusSpan(status) {
  const map = {
    ok: ["OK", "st-ok"],
    zero_jobs: ["0 open", "st-muted"],
    fallback_url_used: ["Fallback URL", "st-warn"],
    cached_fallback: ["Cached (72h)", "st-warn"],
    site_maintenance: ["Maintenance", "st-warn"],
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
    http_error: 0,
  };
  for (const u of countryUnis) {
    if (counts[u.status] !== undefined) counts[u.status] += 1;
  }

  const scopeLabel = state.country === "all" ? "Total" : COUNTRY_LABELS[state.country];
  els.healthSummary.textContent = [
    `${scopeLabel}: ${countryUnis.length}`,
    `OK: ${counts.ok}`,
    `0 Open: ${counts.zero_jobs}`,
    `Fallback/Cached: ${counts.fallback_url_used + counts.cached_fallback}`,
    `Maintenance: ${counts.site_maintenance}`,
    `Warnings: ${counts.http_error}`,
  ].join(" | ");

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

  els.uniTableBody.textContent = "";
  const frag = document.createDocumentFragment();

  for (const u of filtered) {
    const tr = document.createElement("tr");
    const c = u.country || "DE";

    const nameTd = document.createElement("td");
    nameTd.appendChild(el("strong", "", u.name));
    nameTd.appendChild(el("span", "uni-sub", TIER_LABELS[u.tier] || u.tier));
    tr.appendChild(nameTd);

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
      linkTd.appendChild(a);
    } else {
      linkTd.textContent = "—";
    }
    tr.appendChild(linkTd);

    frag.appendChild(tr);
  }

  els.uniTableBody.appendChild(frag);
}

function bindEvents() {
  els.tabBtnPositions.addEventListener("click", (e) => {
    e.preventDefault();
    switchTab("positions");
  });
  els.tabBtnUniversities.addEventListener("click", (e) => {
    e.preventDefault();
    switchTab("universities");
  });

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
    state.tier = "all";
    state.bundesland = "all";
    state.sort = "relevance";
    state.showStudents = false;
    state.showBorderline = false;
    state.hideExpired = true;
    syncControlsFromState();
    writeStateToUrl();
    renderPositions();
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

async function init() {
  initTheme();
  readStateFromUrl();
  bindEvents();

  try {
    const [jobsRes, statusRes] = await Promise.all([
      fetch("./data/jobs.json", { cache: "no-store" }),
      fetch("./data/status.json", { cache: "no-store" }),
    ]);
    if (!jobsRes.ok || !statusRes.ok) {
      throw new Error(`HTTP ${jobsRes.status}/${statusRes.status}`);
    }
    state.jobsData = await jobsRes.json();
    state.statusData = await statusRes.json();

    populateStateDropdown(state.statusData.universities || []);
    syncControlsFromState();
    renderHeaderStats();
    renderPositions();
    renderUniversities();
  } catch (err) {
    els.resultsMeta.textContent = "Could not load job data.";
    els.emptyState.classList.remove("is-hidden");
    els.emptyStateMessage.textContent =
      ` (${err instanceof Error ? err.message : String(err)})`;
  }
}

init();
