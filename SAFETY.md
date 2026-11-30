# ScholarSentinel AI — Safety, Trust Boundaries & Reliability

ScholarSentinel AI treats all external academic API responses and paper abstracts as **untrusted external input** and enforces practical runtime guardrails.

## 1. Kill Switch (Emergency Stop)

- **Per-Run Kill Switch:** `POST /api/research/runs/{run_id}/kill`
- **Global Kill Switch:** `POST /api/system/kill`
- **How it works (`backend/app/agent/safety.py`):**
  - Sets both an in-memory thread-safe kill flag and `kill_requested = 1` in SQLite `research_runs`.
  - Checked before every pipeline step, every external HTTP tool call, and before writing final results.
  - Immediately halts remaining steps, marks the run `killed`, and records both `kill_switch_requested` and `kill_switch_triggered` in `audit_logs`.

## 2. Untrusted External Content Boundary

- **No instruction execution:** The agent uses deterministic parsing, keyword scoring, and sentence extraction—never an eval/shell tool or unconstrained LLM prompt that could follow prompt-injection instructions hidden inside paper abstracts.
- **Safe XML parsing:** arXiv Atom XML is parsed using `defusedxml.ElementTree` to prevent XML entity expansion / XXE attacks.
- **Sanitization (`backend/app/connectors/base.py`):**
  - Strips control characters and markup tags (e.g., Crossref `<jats:p>` tags) and caps field lengths.
  - Validates all external `url` and `pdf_url` values with `sanitize_http_url` (allowing only `http://` and `https://`) on the backend AND `isSafeHttpUrl` on the React frontend before rendering links, blocking `javascript:` or `data:` URLs.
  - React renders all retrieved text using standard JSX escaping (no `dangerouslySetInnerHTML`).

## 3. Network & Host Guardrails

- **Allowlisted hosts only:** `fetch_with_guardrails` enforces `https://` requests strictly to `export.arxiv.org`, `api.crossref.org`, and `api.openalex.org`.
- **Timeouts & bounded retries:** `12.0s` request timeout and at most `1` retry on transient `429`/`502`/`503`/`504` or network errors.
- **Polite rate limiting:** Minimum `0.5s` interval between live requests per source.

## 4. Data Integrity, Audit Trail & Secrets

- **Audit Trail:** Every run creation, search plan, source request (including latency and failure reason), verification check, deduplication count, completion, and kill switch event is recorded in SQLite `audit_logs`.
- **No unauthorized file modifications:** The agent only writes to its configured SQLite database (`backend/data/scholarsentinel.db`).
- **No exposed secrets:** `.env` files, API keys, `venv/`, `node_modules/`, and `*.db` runtime databases are excluded via `.gitignore`. No LLM or paid API key is required or embedded in frontend code.
