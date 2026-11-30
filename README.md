# ScholarSentinel AI

**Autonomous Research Intelligence & Literature Management Agent**

ScholarSentinel AI is a local-first autonomous research agent built with **FastAPI + SQLite** on the backend and **React + Vite** on the frontend. It searches live public academic APIs (**arXiv**, **Crossref**, and **OpenAlex**), normalizes and deduplicates papers, ranks relevance transparently, generates evidence-grounded notes without requiring paid LLM keys, and enforces safety controls including a live kill switch and persistent audit trail.

## Key Features Implemented

- **Real Multi-Source Discovery:** Queries live `export.arxiv.org`, `api.crossref.org`, and `api.openalex.org` APIs with timeouts, rate limiting, bounded retries, and safe XML/JSON parsing (`defusedxml` + `httpx`).
- **Autonomous 7-Step Orchestrator:** Task creation → query planning → multi-source tool execution → result verification → deduplication → explainable ranking → evidence-based notes & SQLite persistence.
- **Conservative Deduplication:** Merges duplicates across sources and repeated searches using DOI, arXiv ID, and guarded normalized-title matching (year & author-surname checks prevent false merges).
- **Explainable Relevance Ranking:** Scores papers (`0–100`) using keyword matching in title/abstract and publication recency when available, showing exact scoring reasons without fabricating citation counts.
- **Safety & Auditability:** Per-run and global **Kill Switch**, allowlisted HTTPS hosts, sanitized untrusted metadata/URLs, step/request budgets, and a persistent SQLite `audit_logs` timeline.

## Project Structure

- `backend/` — FastAPI server, academic connectors, autonomous agent, SQLite database
  - `app/main.py` — FastAPI entry point, CORS configuration, global error handlers
  - `app/config.py` — Runtime settings, timeouts, host allowlist, step/request limits
  - `app/database.py` — SQLite schema & safe migrations (`research_runs`, `papers`, `run_papers`, `audit_logs`)
  - `app/connectors/` — `base.py`, `arxiv.py`, `crossref.py`, `openalex.py`
  - `app/agent/` — `orchestrator.py`, `deduplicator.py`, `ranker.py`, `notes.py`, `safety.py`
  - `app/routes/` — `health.py`, `research.py`
- `frontend/` — React + Vite dashboard (`src/App.jsx`, `src/api/client.js`, `src/styles.css`)
- `tests/` — Automated pytest test suite (`tests/test_scholarsentinel.py`)
- `traces/` — Genuine execution trace captured from a real multi-source run
- `AGENT.md` — Agent architecture and workflow details
- `SAFETY.md` — Trust boundaries, kill switch, and safety controls
- `.env.example` — Template for optional local settings (no secrets required)
- `LICENSE` — MIT License

## Prerequisites (Windows)

- Python 3.13+
- Node.js 20+ and npm

## Installation & Setup (Windows PowerShell)

### 1. Backend Setup
```powershell
cd C:\Users\DELL\Desktop\ScholarSentinel\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Frontend Setup
```powershell
cd C:\Users\DELL\Desktop\ScholarSentinel\frontend
npm install
```

## Running the Application (Windows PowerShell)

### Terminal 1 — Start Backend (FastAPI + Uvicorn)
```powershell
cd C:\Users\DELL\Desktop\ScholarSentinel\backend
.\venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
- Backend API: `http://127.0.0.1:8000`
- Health Check: `http://127.0.0.1:8000/api/health`
- Swagger API Docs: `http://127.0.0.1:8000/docs`

### Terminal 2 — Start Frontend (React + Vite)
```powershell
cd C:\Users\DELL\Desktop\ScholarSentinel\frontend
npm run dev
```
- Dashboard UI: `http://localhost:5173`

## Running Automated Tests
```powershell
cd C:\Users\DELL\Desktop\ScholarSentinel
.\backend\venv\Scripts\python.exe -m pytest tests -v
```

## GitHub Pages Frontend Deployment

- [.github/workflows/deploy-pages.yml](.github/workflows/deploy-pages.yml) builds `frontend/` with Vite `base: "/ScholarSentinel-AI/"` and deploys `frontend/dist` to GitHub Pages (`https://ponnarasi12.github.io/ScholarSentinel-AI/`).
- In GitHub **Settings → Pages**, set **Source** to **GitHub Actions**.
- Because GitHub Pages serves static frontend assets only (no Python runtime), run the FastAPI backend locally on `http://127.0.0.1:8000` or deploy `backend/` to a Python host and set the repository variable `VITE_API_BASE_URL`.

## Known Limitations

- **No LLM Synthesis:** Research notes and briefs are deterministically extracted from retrieved abstracts and metadata rather than LLM-paraphrased, ensuring zero hallucinations and zero API-key dependency.
- **Keyword-Based Ranking:** Relevance scoring relies on lexical keyword matching and recency rather than semantic vector embeddings.
- **External API Availability:** Live discovery depends on public arXiv, Crossref, and OpenAlex rate limits and uptime; if Crossref or arXiv abstracts are omitted by the publisher, ScholarSentinel reports them as unavailable rather than inventing text.
- **Polling-Based Live Progress:** The frontend polls `/api/research/runs/{id}` every `650ms` during active runs instead of WebSockets/SSE.
