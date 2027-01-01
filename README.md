# KunstTech Jobs — Art & Media University Job Monitor

A zero-backend **GitHub Pages** website powered by a **3-stage autonomous agentic pipeline** that monitors **86 art, design, film, media, and creative-technology universities** across **Germany, Denmark, Sweden, Norway, Finland, and Canada**, alongside proactive web discovery across those countries plus the **US** and English-language roles in **South Korea (KR)**.

Target domains:
- **New Media Art** (*Medienkunst, Zeitbasierte Medien, Klangkunst / Sound Art, Generative Art, Game Art, Expanded Cinema*)
- **Creative Technologies** (*Creative Coding, Physical Computing, Interaction/Interface Design, XR/VR/AR, Realtime Graphics, Music Informatics, Audio Tech*)
- **Electronics & Tech Workshops** (*Elektronikwerkstatt, Medienlabor, FabLab, Prototyping, Mechatronics, Robotics, Digital Fabrication, Technical Studio Leads*)
- **AI in Art & Design** (*Künstliche Intelligenz, Generative AI, Machine Learning, Computer Vision, Algorithmic/Computational Art & Design*)
- **Tech & Design** (*Art & Technology, Art & Science, Hybrid Media, Media Environments, Speculative & Spatial Design*)

---

## Architecture Overview (3-Stage Pipeline)

Repository code lives on protected **`main`**; scraped state and published JSON/RSS artifacts live on an isolated, data-only orphan branch **`agent-data`**.

1. **Stage A — Daily Permissive Diff Prefetch (`.github/workflows/prefetch-diff.yml`)**
   - Runs daily at `00:17 UTC` (zero LLM calls; scheduled early because GitHub often starts cron jobs hours late) via [`scraper/diff_monitor.py`](scraper/diff_monitor.py).
   - Crawls all 86 monitored portals using HTML, RSS/Atom, Jobbnorge v2 JSON, BITE ATS, Workday, ReachMee, Technomedia job sitemap, and PDF adapters.
   - **Removes a posting only when two complete crawls, at least 12 hours apart, both miss it** (at once if its deadline has passed). If a job system fails or returns a partial list, nothing is removed: affected postings are kept for up to 14 days and the portal's status note names the error. Accepted postings that are still listed but no longer published are offered for triage again.
   - Shares the daily triage slots round-robin across universities (explicit detail requests first, then longest-waiting), so one large job board cannot starve the others.
   - Detects page/listing changes, performs bounded detail fetches for `needs_detail_fetch` items, and pushes `state/run_diff.json` + `state/pending_fetch_snapshots.json` to `agent-data`.
   - Includes a **48-hour liveness guard** that automatically runs the deterministic fallback (`scraper/main.py --no-llm`) if the Cloud Agent has not published within 48 hours.

2. **Stage B — 3×/Day Autonomous Cloud Agent (`AGENTS.md`, `scripts/`, `scraper/publish_agent_run.py`)**
   - Runs in an isolated Python 3.12 stdlib-only Antigravity Cloud Automation against `main`, syncing `agent-data` into `.state_worktree/` via [`scripts/sync_state.py`](scripts/sync_state.py).
   - **Morning (`full_daily`) run:** Triages every changed monitored posting with a recall-first rubric, audits up to 3 unaudited broken portals, runs budget-gated proactive search from [`config/discovery_queue.json`](config/discovery_queue.json), and publishes `published/data/{jobs.json,status.json,agent_log.json}` + `published/feed.xml`.
   - **Afternoon / evening (`proactive_and_fixes_only`) runs:** Skip already-processed monitored diffs to stay within budget, focusing on broken-portal audits (`state/config_suggestions.json`) and proactive lead discovery (`state/discovery_memory.json`).
   - Supports optional `fit_score` (`0–100`) and strictly job-side `fit_note` (`<=140` chars) populated from a private automation rubric (never committed to this public repository).

3. **Stage C — Independent Validation, Pages Deploy & Discord Alerts (`.github/workflows/deploy-pages.yml`)**
   - Runs strictly from trusted `main` (scheduled hourly at `:23`, on `site/**` pushes, or via `workflow_dispatch`).
   - Validates `agent-data/published/*` independently via [`scraper/validate_publish.py`](scraper/validate_publish.py) (schema, HTTPS-only URLs, domain allowlists, SSRF checks, HTML/control-char checks, and live URL checks for newly added proactive leads).
   - Deploys `site/` + `published/data/*` + `feed.xml` to GitHub Pages.
   - Runs [`scraper/notify_discord.py`](scraper/notify_discord.py) to diff newly deployed jobs against the previously live `jobs.json` and post a formatted Discord webhook alert (normal push notification when any new role has `Fit > 50%`, silent `SUPPRESS_NOTIFICATIONS` otherwise).

---

## Frontend Features (`site/`)

Zero-framework vanilla HTML/CSS/JS with a crisp monospace aesthetic, light & dark themes, and a strict zero-`innerHTML` (Trusted Types-safe) DOM renderer:

- **Job Listings & Country Tabs:** Filter by country (`DE`, `DK`, `SE`, `NO`, `FI`, `CA`, `US`, `KR`), category, role type, source (`Monitored` / `Proactive`), tier, unseen, urgent deadlines, student roles, and borderline items.
- **Fit & Combined Ranking:** Displays a combined Fit + AI match badge (`Fit XX% · ★YY`), sorts by **Best match (Fit + AI)** or **Acceptance likelihood**, and highlights high-fit cards (`Fit > 50%`) with a green accent bar and subtle surface tint.
- **`Saved` Tab:** Cross-country saved/applied triage stored in `localStorage` with JSON export/import.
- **`Fit Map` Tab (`?tab=fitmap`):** Interactive SVG 2D scatter plot (Field Confidence vs. Acceptance Likelihood) with quadrant guides, hover preview, click-to-inspect triage bar, `Include PhD` toggle, and a Top Sweet-Spot table.
- **`Monitored Universities & Status`:** Live portal health table with `Issues only`, `Has fix suggestion`, inline `[FIX]` badges from `agent_log.json`, and one-click fix-prompt copy.
- **`Agent & Audit` Tab (`?tab=agent`):** Inspects the pending deep-fetch queue (`needs_detail_fetch`), searchable rejection audit log (for false-negative checks), recent Cloud Agent runs, and the proactive discovery coverage matrix.

---

## Repository Map

| Path | Purpose |
| --- | --- |
| [`AGENTS.md`](AGENTS.md) | Autonomous Cloud Agent instructions, security rules, relevance rubric, and `agent_decisions.json` schema. |
| [`config/universities.yaml`](config/universities.yaml) | 86 monitored universities, official URLs, `extra_urls`, `fallback_urls`, `bite_listings`, and `allowed_domains`. |
| [`config/discovery_queue.json`](config/discovery_queue.json) | Proactive discovery search targets, country priorities (`primary` vs `secondary`), and cooldowns. |
| [`config/taxonomy.yaml`](config/taxonomy.yaml) | Bilingual German/English keyword taxonomy for deterministic scoring and fallback classification. |
| [`config/agent_budget.json`](config/agent_budget.json) | Per-run search and elapsed-time budget caps enforced by `scripts/budget_status.py`. |
| [`scraper/diff_monitor.py`](scraper/diff_monitor.py) | Stage-A permissive multi-adapter crawler and page-diff generator. |
| [`scraper/publish_agent_run.py`](scraper/publish_agent_run.py) | Stdlib-only publisher that merges `agent_decisions.json` into `jobs.json`, `status.json`, `agent_log.json`, and `feed.xml`. |
| [`scraper/validate_publish.py`](scraper/validate_publish.py) | Independent stdlib-only validator for published artifacts and proactive URL liveness. |
| [`scraper/notify_discord.py`](scraper/notify_discord.py) | Stdlib-only Discord webhook notifier with diff deduplication and high-fit alert prioritization. |
| [`scraper/adapters/`](scraper/adapters/) | Portal parsers: `html_list.py`, `rss_json.py` (RSS/Atom/Jobbnorge JSON), `bite.py`, and `workday.py`. |
| [`scraper/safety.py`](scraper/safety.py) & [`scraper/fetch.py`](scraper/fetch.py) | HTTPS-only enforcement, domain allowlists, SSRF protection, `robots.txt`, rate limiting, and size caps. |
| [`scripts/sync_state.py`](scripts/sync_state.py) | Worktree sync (`pull` / `push`) between `.state_worktree/` and `origin/agent-data` with pre-push validation. |
| [`scripts/budget_status.py`](scripts/budget_status.py) | Tracks search counts and elapsed runtime against `config/agent_budget.json`. |
| [`site/`](site/) | Static GitHub Pages frontend (`index.html`, `app.js`, `styles.css`). |
| [`tests/`](tests/) | Offline stdlib `unittest` suite (`83` tests across safety, adapters, portal outages, triage queue, scorer, LLM fallback, agentic publish/validate, and Discord notifier). |
| [`.github/workflows/`](.github/workflows/) | `prefetch-diff.yml` (Stage A), `deploy-pages.yml` (Stage C), and manual legacy `scrape-and-deploy.yml`. |

---

## Monitored Institutions (86 Total across 6 Core Countries)

Defined in [`config/universities.yaml`](config/universities.yaml):

- **Germany (51):** All 25 KHK public art universities + Folkwang, 5 film & design universities, 4 state-recognized art academies, 13 FH design/media/game faculties, and 3 music-informatics & sound-art institutes.
- **Denmark (7):** Royal Danish Academy (KADK), Royal Danish Academy of Fine Arts (Kunstakademiet), Design School Kolding, Aarhus School of Architecture, The Animation Workshop (VIA), National Film School of Denmark, and IT University of Copenhagen (ITU).
- **Sweden (7):** Konstfack, Royal Institute of Art (KKH), Stockholm University of the Arts (SKH), HDK-Valand (Gothenburg), Beckmans, Umeå Institute of Design (UID), and Malmö University (K3).
- **Norway (6):** Oslo National Academy of the Arts (KHiO), Oslo School of Architecture and Design (AHO), Faculty of Fine Art, Music and Design (KMD Bergen), NTNU KiT, UiT Fine Art (Tromsø), and University of Inland Norway / Film School (INN).
- **Finland (6):** Uniarts Helsinki, Aalto University (ARTS), University of Lapland (Art & Design), Tampere University (Game & Media Lab), LAB Institute of Design & Fine Arts, and Turku Arts Academy.
- **Canada (9):** OCAD University, Emily Carr University of Art + Design (ECUAD), NSCAD University, Alberta University of the Arts (AUArts), Concordia University (Hexagram / Computation Arts), SFU (SIAT / SCA), Toronto Metropolitan University (The Creative School), York University (AMPD), and Banff Centre for Arts and Creativity.

---

## Security & Privacy Model

- **Code vs. Data Isolation:** Workflows execute only from protected `main`; `agent-data` is strictly data-only.
- **Prompt-Injection Hardening:** External job snippets are wrapped in `<UNTRUSTED_SCRAPED_POSTING>` delimiters, validated against strict schemas/allowlists in [`scraper/validate_publish.py`](scraper/validate_publish.py), and stripped of HTML/control characters before publishing.
- **Link Safety & Crawl Hygiene:** Every URL, redirect hop, and PDF link is checked against HTTPS-only and per-institution `allowed_domains` with `robots.txt` compliance, per-host throttling, and strict response size caps.
- **XSS-Safe UI:** Zero `innerHTML`/`outerHTML`/`insertAdjacentHTML` sinks; all untrusted fields use `textContent` and `https://`-validated links (`rel="noopener noreferrer"`).
- **No Personal Info in Public Repo:** Any candidate-specific fit rubric lives strictly inside private Cloud Automation prompts; `fit_note` in `jobs.json` records only job-side requirements.

---

## GitHub Actions Secrets & Variables

Configure under **Settings → Secrets and variables → Actions**:

- **Secret `DISCORD_WEBHOOK_URL`** *(optional)*: Discord channel webhook URL for automated new-posting alerts (supports one-click preview via **Actions → Validate & Deploy GitHub Pages → Run workflow → `test_discord`**).
- **Variable `DISCORD_MIN_FIT`** *(optional)*: Minimum `fit_score` to include in Discord notifications (default `0` = all new postings with silent low-fit; set `51` to notify only `Fit > 50%`).
- **Variable `PAGES_BASE_URL`** *(optional)*: Custom GitHub Pages base URL if not using the default `github.io` URL.
- **Legacy fallback (optional):** Secret `GEMINI_API_KEY` and Variable `LLM_MODEL` if running [`scraper/main.py`](scraper/main.py) manually with `--use-llm`.

---

## Running Locally & Testing

```bash
# Run full offline unit & safety test suite (83 tests, Python stdlib unittest)
python3 -m unittest discover -s tests -v

# Syntax-check the frontend JS
node --check site/app.js

# Dry-run a Discord notification preview against a local jobs.json
python3 -m scraper.notify_discord --current-jobs path/to/jobs.json --test --dry-run

# Run a deterministic scrape locally (no API key required)
python3 -m scraper.main --output-dir site --no-llm --limit-unis 5

# Preview the website locally
python3 -m http.server -d site 8000
# Open http://localhost:8000
```
