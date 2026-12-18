# KunstTech Jobs — Art & Media University Job Monitor

A zero-backend **GitHub Pages** website powered by a twice-daily **GitHub Actions** pipeline that monitors **86 art, design, film, media, and creative-technology universities** across **Germany, Denmark, Sweden, Norway, Finland, and Canada** for positions in:

- **New Media Art** (*Medienkunst, Zeitbasierte Medien, Klangkunst / Sound Art, Generative Art, Game Art*)
- **Creative Technologies** (*Creative Coding, Physical Computing, Interaction/Interface Design, XR/VR/AR, Realtime, Music Informatics*)
- **Electronics & Tech Workshops** (*Elektronikwerkstatt, Medienlabor, FabLab, Prototyping, Mechatronics, Robotics, Digital Fabrication, Studio Leads*)
- **AI in Art & Design** (*Künstliche Intelligenz, Generative AI, Machine Learning, Algorithmic/Computational Art & Design*)
- **Tech & Design** (*Art & Technology, Art & Science, Hybrid Media, Media Environments, Speculative Design*)

---

## Monitored Institutions (86 Total across 6 Countries)

Defined in [`config/universities.yaml`](config/universities.yaml) with dedicated Country Tabs in the UI:

- **Germany (51)**: All 25 KHK public art universities + Folkwang, 5 film & design universities, 4 state-recognized art academies, 13 FH design/media/game faculties, and 3 music-informatics & sound-art institutes.
- **Denmark (7)**: Royal Danish Academy (KADK), Royal Danish Academy of Fine Arts (Kunstakademiet), Design School Kolding, Aarhus School of Architecture, The Animation Workshop (VIA), National Film School of Denmark, and IT University of Copenhagen (ITU).
- **Sweden (7)**: Konstfack, Royal Institute of Art (KKH), Stockholm University of the Arts (SKH), HDK-Valand (Gothenburg), Beckmans, Umeå Institute of Design (UID), and Malmö University (K3).
- **Norway (6)**: Oslo National Academy of the Arts (KHiO), Oslo School of Architecture and Design (AHO), Faculty of Fine Art, Music and Design (KMD Bergen), NTNU KiT, UiT Fine Art (Tromsø), and Norwegian Film School (INN).
- **Finland (6)**: Uniarts Helsinki (Academy of Fine Arts / Sibelius / Theatre), Aalto University (ARTS), University of Lapland (Art & Design), Tampere University (Game & Media Lab), LAB Institute of Design & Fine Arts, and Turku Arts Academy.
- **Canada (9)**: OCAD University, Emily Carr University of Art + Design (ECUAD), NSCAD University, Alberta University of the Arts (AUArts), Concordia University (Hexagram / Computation Arts), SFU (SIAT / SCA), Toronto Metropolitan University (The Creative School), York University (AMPD), and Banff Centre for Arts and Creativity.

---

## Hybrid Classification & English Translation (Deterministic + Gemini API)

1. **Stage 1 — Bilingual Deterministic Scorer (`scraper/scorer.py`)**:
   - Evaluates German & English keywords across titles, page snippets, BITE ATS JSON postings, and official job PDFs (`pypdf` / `pdftotext`).
   - Enforces a multi-faculty context guard (`context_required: true`) so large FHs only match art/design/media/game/sound roles rather than unrelated mechanical/civil engineering or business roles.
   - Extracts application deadlines (`Bewerbungsfrist`), pay grades (`W2`, `W3`, `TV-L E13`), and role levels—tagging student roles (`SHK`/`WHK`/`Tutor*in`) so they stay hidden by default behind an opt-in UI checkbox.
2. **Stage 2 — Gemini API Classifier & Translator (`scraper/llm_classifier.py`)**:
   - Uses Google's OpenAI-compatible Gemini API (`gemini-3.5-flash-lite`) via a `GEMINI_API_KEY` repository secret (or any OpenAI-compatible `LLM_API_KEY` + `LLM_API_BASE`).
   - Translates German job titles into natural English (`title_en`), writes a 1-sentence English summary (`summary_en`), and assigns confidence scores and topic categories.
   - Caches prior classifications by `(job_id, content_hash)` from the live deployed `jobs.json` so only newly discovered postings consume quota (capped at 30 new calls/run).
   - Hardened against prompt injection (delimited `<UNTRUSTED_JOB_POSTING>`, strict JSON schema validation, HTML stripping) and falls back automatically to Stage 1 if no key is configured or rate limits occur.

---

## Link Safety & Crawl Hygiene

Implemented in [`scraper/safety.py`](scraper/safety.py) and [`scraper/fetch.py`](scraper/fetch.py):

- **Strict Domain Allowlist**: Each institution lists explicit official `allowed_domains`. Every initial URL, discovered link, PDF link, and HTTP redirect hop (`Location`) is verified before fetching.
- **Bounded Depth (`depth <= 1`)**: Fetches only official job-board URLs (plus at most one same-domain fallback discovery from the homepage if a URL returns 404) and direct job detail pages/PDFs on allowlisted hosts.
- **Polite & Bounded**: Enforces `https://`-only URLs, `robots.txt` rules, per-host request throttling (`1.2s`), 15s timeouts, MIME-type allowlisting, and hard size limits (5 MB HTML / 10 MB PDF).
- **XSS-Safe Frontend**: All scraped fields are rendered via DOM `textContent` and `https://`-validated links (`rel="noopener noreferrer"`).

---

## Deploying to GitHub Pages (3 Steps)

1. **Push this repository to GitHub**:
   ```bash
   git add .
   git commit -m "Initial German art university tech job monitor"
   git remote add origin https://github.com/<your-username>/<your-repo>.git
   git push -u origin main
   ```
2. **Enable GitHub Pages via GitHub Actions**:
   - Open your repository on GitHub → **Settings → Pages**.
   - Under **Build and deployment → Source**, select **GitHub Actions**.
3. **Trigger the first scrape**:
   - Open the **Actions** tab → **Scrape German Art Universities & Deploy Pages** → **Run workflow**.
   - Thereafter, GitHub Actions runs automatically twice daily at `06:23` and `18:23` UTC and deploys fresh `data/jobs.json`, `data/status.json`, and `feed.xml` without committing bot noise to `main`.

> **Optional Repository Secrets & Variables (`Settings → Secrets and variables → Actions`)**:
> - Secret `GEMINI_API_KEY`: Free-tier Google AI Studio key enabling `gemini-3.5-flash-lite` classification, English job title translation, and English summaries.
> - Variable `LLM_MODEL`: Override the model ID (default: `gemini-3.5-flash-lite`).
> - Variable `PAGES_BASE_URL`: Set if using a custom domain (e.g., `https://jobs.example.org`).

---

## Running Locally

```bash
# Run unit & safety tests (offline, uses Python stdlib unittest)
python3 -m unittest discover -s tests -v

# Run a live scrape (deterministic mode, no token required)
python3 -m scraper.main --output-dir site --no-llm

# Or test hybrid Gemini locally
GEMINI_API_KEY=... python3 -m scraper.main --output-dir site --use-llm --limit-unis 5

# Preview the website locally
python3 -m http.server -d site 8000
# Open http://localhost:8000
```
