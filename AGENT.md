# ScholarSentinel AI — Agent Architecture & Execution Model

ScholarSentinel AI is an autonomous research intelligence and literature management agent built without requiring paid APIs or external LLM keys.

## End-to-End Agent Workflow

When a user submits a research topic via the React dashboard (`POST /api/research/runs`) or synchronous API (`POST /api/research/search`), the orchestrator (`backend/app/agent/orchestrator.py`) executes a deterministic, auditable 7-step pipeline:

1. **Task Creation (`task_created`):**
   - Validates topic length (`2–300` characters, alphanumeric required) and per-source result limit (`1–25`).
   - Inserts a new row into `research_runs` and writes `research_run_created` to `audit_logs`.
2. **Search Planning (`planning_search`):**
   - Tokenizes the research topic, removes English stopwords, and constructs the planned query terms and source execution plan within configured execution budgets (`max_steps_per_run = 12`, `max_requests_per_run = 6`).
3. **Academic Tool Execution (`searching_<source>`):**
   - Executes modular HTTP connectors against allowlisted academic APIs:
     - **arXiv** (`https://export.arxiv.org/api/query`) — Atom XML feed parsed with `defusedxml`.
     - **Crossref** (`https://api.crossref.org/works`) — JSON REST API.
     - **OpenAlex** (`https://api.openalex.org/works`) — JSON REST API with inverted-index abstract reconstruction.
   - Normalizes title, authors, publication date/year, abstract, DOI, arXiv ID, OpenAlex ID, landing URL, and PDF URL without inventing missing fields.
   - Checks the **Kill Switch** and request budget before every tool call.
4. **Result Verification (`verifying_results`):**
   - Inspects per-source outcomes (`ok`, `empty`, `error`). If one source fails or times out, the agent logs the error and continues with remaining sources; if all sources fail, the run stops cleanly with `status="failed"`.
5. **Cross-Source Deduplication (`deduplicating`):**
   - Implemented in `backend/app/agent/deduplicator.py`.
   - Matches duplicates by:
     1. Normalized **DOI** (exact lowercase match).
     2. Normalized **arXiv ID** (version suffix stripped).
     3. Conservative **normalized title** fallback (requires meaningful title length `>= 15` chars / `>= 3` words, compatible publication years within `1` year, and overlapping author surnames when authors are present so unrelated papers are never merged).
   - Merges richer metadata (abstracts, PDF links, combined `sources` tags) from duplicate records.
6. **Explainable Relevance Ranking & Evidence Notes (`ranking_papers`, `generating_notes`):**
   - Implemented in `backend/app/agent/ranker.py` and `backend/app/agent/notes.py`.
   - Scores each paper (`0–100`) using transparent keyword coverage in title (`45` pts) and abstract (`28` pts), exact phrase bonuses (`+15` title, `+7` abstract), and optional recency (`0–5` pts only when a real publication year exists).
   - Generates grounded per-paper notes strictly from retrieved metadata and abstract sentences, plus a run-level evidence brief. Never fabricates citation counts or claims.
7. **SQLite Persistence (`persisting_results`):**
   - Saves unique papers into `papers` (merging with existing DB rows across repeated searches so no duplicate paper records are created), stores per-run ranking in `run_papers`, updates `research_runs`, and completes the `audit_logs` timeline.

## Execution Limits & Controls

- **Max Steps Per Run:** `12` (`Settings.max_steps_per_run`)
- **Max External Requests Per Run:** `6` (`Settings.max_requests_per_run`)
- **Kill Switch:** Checked before every pipeline step and every external API call.
