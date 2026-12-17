/**
 * KunstTech Jobs DE — Zero-dependency static frontend
 * Uses strictly relative data paths (./data/...) for GitHub Pages subpath hosting
 * and safe DOM construction (textContent + https:// validation) to prevent XSS.
 */

const CATEGORY_LABELS = {
  new_media_art: "New Media Art",
  creative_tech: "Creative Technologies",
  electronics_workshops: "Electronics & Workshops",
  ai_in_art: "AI in Art & Design",
  tech_and_design: "Tech & Design",
};

const ROLE_LABELS = {
  professorship: "Professorship",
  academic_artistic_staff: "Artistic / Academic Staff",
  workshop_lab: "Workshop & Lab Tech",
  lecturer: "Lecturer / LfbA",
  student_assistant: "Student / Tutor",
  other: "Other Role",
};

const TIER_LABELS = {
  public_art_uni: "Public Art University",
  film_design_uni: "Film & Design University",
  private_art_uni: "State-Recognized Art Academy",
  fh_design_media: "FH Design & Media",
  music_sound_uni: "Music & Sound Art Institute",
};

const state = {
  jobsData: null,
  statusData: null,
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
  try {
    return new Intl.DateTimeFormat("en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Europe/Berlin",
    }).format(dt) + " CET/CEST";
  } catch {
    return dt.toISOString().slice(0, 16).replace("T", " ") + " UTC";
  }
}

function initTheme() {
  const stored = localStorage.getItem("kunsttech-theme");
  const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const theme = stored || (prefersDark ? "dark" : "light");
  applyTheme(theme);
  els.themeToggle.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    localStorage.setItem("kunsttech-theme", next);
    applyTheme(next);
  });
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  els.themeToggle.textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
}

function readStateFromUrl() {
  const params = new URLSearchParams(window.location.search);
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
  els.tabBtnPositions.classList.toggle("is-active", isPos);
  els.tabBtnPositions.setAttribute("aria-selected", String(isPos));
  els.panelPositions.classList.toggle("is-hidden", !isPos);

  els.tabBtnUniversities.classList.toggle("is-active", !isPos);
  els.tabBtnUniversities.setAttribute("aria-selected", String(!isPos));
  els.panelUniversities.classList.toggle("is-hidden", isPos);

  if (updateUrl) writeStateToUrl();
}

function populateStateDropdown(universities) {
  const states = Array.from(
    new Set((universities || []).map((u) => u.state).filter(Boolean))
  ).sort((a, b) => a.localeCompare(b, "de"));

  els.filterState.textContent = "";
  els.filterState.appendChild(el("option", "", "All States")).value = "all";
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

function getBaseEligibleJobs() {
  const all = (state.jobsData && state.jobsData.jobs) || [];
  return all.filter((job) => {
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
      const haystack = [
        job.title,
        job.title_en,
        job.university_name,
        job.university_short,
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
    // Default: relevance & newest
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
  els.statUnis.textContent = String(unis.length || (state.jobsData && state.jobsData.institution_count) || 51);
  els.statUpdated.textContent = formatTimestamp(state.jobsData && state.jobsData.generated_at);

  const llm = (state.jobsData && state.jobsData.llm) || {};
  const modeMap = {
    hybrid_gemini: `Hybrid Gemini (${llm.model || "gemini-3.5-flash-lite"})`,
    hybrid_llm: `Hybrid AI (${llm.model || "LLM"})`,
    hybrid_github_models: `Hybrid (${llm.model || "AI"})`,
    deterministic_fallback: "Deterministic (AI Fallback)",
    deterministic_only: "Deterministic Bilingual",
    offline_seed: "Awaiting First Run",
  };
  els.statClassifier.textContent = modeMap[llm.mode] || "Deterministic";
  els.tabCountUniversities.textContent = String(unis.length || 51);

  if (state.jobsData && state.jobsData.is_seed) {
    els.seedBanner.classList.remove("is-hidden");
    els.seedBanner.textContent =
      "Initial repository setup complete — awaiting the first scheduled GitHub Actions scrape (runs twice daily at 06:23 & 18:23 UTC, or trigger manually via Actions → Run workflow). Browse all 51 official university job boards in the Universities tab right now.";
  } else {
    els.seedBanner.classList.add("is-hidden");
  }
}

function renderCategoryPills() {
  const baseJobs = getBaseEligibleJobs();
  const counts = { all: baseJobs.length };
  for (const key of Object.keys(CATEGORY_LABELS)) counts[key] = 0;
  for (const job of baseJobs) {
    for (const cat of job.categories || []) {
      if (counts[cat] !== undefined) counts[cat] += 1;
    }
  }

  els.categoryPills.textContent = "";
  const items = [["all", "All Categories"], ...Object.entries(CATEGORY_LABELS)];
  for (const [id, label] of items) {
    const btn = el("button", `cat-pill${state.category === id ? " is-active" : ""}`);
    btn.type = "button";
    btn.appendChild(document.createTextNode(label));
    btn.appendChild(el("span", "cat-count", counts[id] || 0));
    btn.addEventListener("click", () => {
      state.category = id;
      writeStateToUrl();
      renderPositions();
    });
    els.categoryPills.appendChild(btn);
  }
}

function buildJobCard(job) {
  const card = el("article", `job-card${job.status_tier === "borderline" ? " is-borderline" : ""}`);

  const top = el("div", "card-top");
  const uniMeta = el("div", "uni-meta");
  uniMeta.appendChild(el("span", "uni-badge", job.university_short || job.university_name));
  const loc = [job.city, job.state].filter(Boolean).join(", ");
  if (loc) uniMeta.appendChild(el("span", "uni-location", loc));
  top.appendChild(uniMeta);

  const badges = el("div", "card-badges");
  if (isNewWithin48h(job.first_seen)) {
    badges.appendChild(el("span", "badge badge-new", "NEW"));
  }
  if (job.llm_classified && job.llm_relevant) {
    const label = job.llm_confidence ? `AI ${job.llm_confidence}%` : "AI Verified";
    badges.appendChild(el("span", "badge badge-ai", label));
  }
  if (job.is_student_role) {
    badges.appendChild(el("span", "badge badge-student", "Student / SHK"));
  }
  if (job.status_tier === "borderline") {
    badges.appendChild(el("span", "badge badge-borderline", "Broader Match"));
  }
  top.appendChild(badges);
  card.appendChild(top);

  const origTitle = (job.title || "Untitled Position").trim();
  const translatedTitle = (job.title_en || "").trim();
  const hasTranslation =
    Boolean(translatedTitle) && translatedTitle.toLowerCase() !== origTitle.toLowerCase();

  const heading = el("h2", "job-title");
  const displayTitle = hasTranslation ? translatedTitle : origTitle;
  const href = safeHttpsUrl(job.url);
  if (href) {
    const link = el("a", "", displayTitle);
    link.href = href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    heading.appendChild(link);
  } else {
    heading.textContent = displayTitle;
  }
  card.appendChild(heading);

  if (hasTranslation) {
    card.appendChild(el("div", "job-title-original", origTitle));
  }

  const summaryText = job.summary_en || (job.snippet ? `${job.snippet.slice(0, 240)}${job.snippet.length > 240 ? "…" : ""}` : "");
  if (summaryText) {
    card.appendChild(el("p", "job-summary", summaryText));
  }

  const details = el("div", "card-details");
  details.appendChild(el("span", "detail-chip", ROLE_LABELS[job.role_type] || "Position"));
  if (job.pay_grade) {
    details.appendChild(el("span", "detail-chip", job.pay_grade));
  }
  if (job.deadline) {
    const days = daysUntilDeadline(job.deadline);
    let dlLabel = `Deadline: ${formatGermanDate(job.deadline)}`;
    let dlClass = "detail-chip";
    if (days !== null) {
      if (days < 0) {
        dlLabel += " (Expired)";
      } else if (days === 0) {
        dlLabel += " (Today)";
        dlClass = "badge badge-urgent";
      } else if (days <= 14) {
        dlLabel += ` (${days}d left)`;
        dlClass = "badge badge-urgent";
      } else {
        dlLabel += ` (${days}d left)`;
      }
    }
    details.appendChild(el("span", dlClass, dlLabel));
  }
  if (job.first_seen) {
    details.appendChild(el("span", "", `First seen ${formatGermanDate(job.first_seen.slice(0, 10))}`));
  }
  card.appendChild(details);

  const tags = el("div", "card-tags");
  for (const cat of job.categories || []) {
    if (CATEGORY_LABELS[cat]) {
      tags.appendChild(el("span", "tag-cat", CATEGORY_LABELS[cat]));
    }
  }
  for (const kw of (job.matched_keywords || []).slice(0, 6)) {
    tags.appendChild(el("span", "tag-kw", kw));
  }
  if (tags.childElementCount > 0) {
    card.appendChild(tags);
  }

  return card;
}

function renderPositions() {
  renderCategoryPills();
  const filtered = getFilteredJobs();
  els.tabCountPositions.textContent = String(filtered.length);
  els.resultsMeta.textContent = `Showing ${filtered.length} position${filtered.length === 1 ? "" : "s"}`;

  els.jobsList.textContent = "";
  if (filtered.length === 0) {
    els.emptyState.classList.remove("is-hidden");
    const totalAll = ((state.jobsData && state.jobsData.jobs) || []).length;
    if (totalAll === 0) {
      els.emptyStateMessage.textContent =
        "No postings are loaded yet. Trigger the GitHub Actions workflow or check the Universities & Source Health tab to visit official portals directly.";
    } else {
      els.emptyStateMessage.textContent =
        "No jobs match your current filters. Try resetting filters or toggling Student / Broader roles.";
    }
    return;
  }

  els.emptyState.classList.add("is-hidden");
  const frag = document.createDocumentFragment();
  for (const job of filtered) {
    frag.appendChild(buildJobCard(job));
  }
  els.jobsList.appendChild(frag);
}

function renderStatusBadge(status) {
  const map = {
    ok: ["Healthy", "status-ok"],
    zero_jobs: ["0 Open Roles", "status-muted"],
    fallback_url_used: ["Fallback URL", "status-warn"],
    cached_fallback: ["Cached (72h)", "status-warn"],
    site_maintenance: ["Site Maintenance", "status-muted"],
    http_error: ["Fetch Warning", "status-err"],
    not_yet_scraped: ["Pending First Run", "status-muted"],
  };
  const [label, cls] = map[status] || [status || "Unknown", "status-muted"];
  return el("span", `status-pill ${cls}`, label);
}

function renderUniversities() {
  const unis = (state.statusData && state.statusData.universities) || [];
  const summary = (state.statusData && state.statusData.summary) || {};

  els.healthSummary.textContent = "";
  const parts = [
    `Total: ${unis.length}`,
    `Healthy: ${summary.ok || 0}`,
    `Zero Open: ${summary.zero_jobs || 0}`,
    `Fallback: ${(summary.fallback_url_used || 0) + (summary.cached_fallback || 0)}`,
    `Maintenance: ${summary.site_maintenance || 0}`,
    `Warnings: ${summary.http_error || 0}`,
  ];
  for (const text of parts) {
    els.healthSummary.appendChild(el("span", "", text));
  }

  const q = state.uniQuery.trim().toLowerCase();
  const filtered = unis.filter((u) => {
    if (state.uniTier !== "all" && u.tier !== state.uniTier) return false;
    if (q) {
      const hay = `${u.name} ${u.short_name} ${u.city} ${u.state} ${u.focus}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  els.uniTableBody.textContent = "";
  const frag = document.createDocumentFragment();

  for (const u of filtered) {
    const tr = document.createElement("tr");

    const nameTd = el("td", "uni-name-cell");
    nameTd.appendChild(el("strong", "", u.name));
    nameTd.appendChild(el("span", "uni-tier-sub", TIER_LABELS[u.tier] || u.tier));
    tr.appendChild(nameTd);

    tr.appendChild(el("td", "", [u.city, u.state].filter(Boolean).join(", ")));
    tr.appendChild(el("td", "", u.focus || "—"));

    const statusTd = document.createElement("td");
    statusTd.appendChild(renderStatusBadge(u.status));
    if (u.note) {
      statusTd.appendChild(el("div", "uni-tier-sub", u.note));
    }
    tr.appendChild(statusTd);

    tr.appendChild(el("td", "num-col", u.total_postings_found ?? 0));
    tr.appendChild(el("td", "num-col", u.matched_count ?? 0));

    const linkTd = document.createElement("td");
    const safeUrl = safeHttpsUrl(u.resolved_url || u.jobs_url);
    if (safeUrl) {
      const a = el("a", "", "Official Jobs ↗");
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
  els.tabBtnPositions.addEventListener("click", () => switchTab("positions"));
  els.tabBtnUniversities.addEventListener("click", () => switchTab("universities"));

  let searchTimer = null;
  els.searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = els.searchInput.value;
      writeStateToUrl();
      renderPositions();
    }, 120);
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
      throw new Error(`HTTP error loading data (${jobsRes.status}/${statusRes.status})`);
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
      `Data files (./data/jobs.json) could not be loaded: ${err instanceof Error ? err.message : String(err)}`;
  }
}

init();
