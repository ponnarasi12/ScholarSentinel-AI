import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchAuditLogs,
  fetchBackendHealth,
  fetchPersistedPapers,
  fetchResearchRunDetail,
  fetchResearchRuns,
  getApiBaseUrl,
  isSafeHttpUrl,
  setApiBaseUrl,
  startResearchRun,
  triggerGlobalKillSwitch,
  triggerRunKillSwitch,
} from "./api/client.js";

const ALL_SOURCES = [
  { id: "arxiv", label: "arXiv" },
  { id: "crossref", label: "Crossref" },
  { id: "openalex", label: "OpenAlex" },
];

const MAX_TOPIC_LENGTH = 300;

function formatStepLabel(step) {
  if (!step) return "Idle";
  return step.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatDateTime(isoString) {
  if (!isoString) return "—";
  try {
    return new Date(isoString).toLocaleString();
  } catch {
    return isoString;
  }
}

function PaperCard({ paper, index }) {
  const [expanded, setExpanded] = useState(false);
  const abstractText = paper.abstract || "";
  const isLongAbstract = abstractText.length > 340;
  const displayedAbstract =
    expanded || !isLongAbstract
      ? abstractText
      : `${abstractText.slice(0, 340)}...`;

  const safeUrl = isSafeHttpUrl(paper.url) ? paper.url : null;
  const safePdfUrl = isSafeHttpUrl(paper.pdf_url) ? paper.pdf_url : null;
  const safeDoiUrl = paper.doi ? `https://doi.org/${encodeURI(paper.doi)}` : null;

  return (
    <article className="paper-card">
      <div className="paper-top-row">
        <div className="paper-badges">
          <span className="rank-badge">#{index + 1}</span>
          {paper.relevance_score !== null &&
            paper.relevance_score !== undefined && (
              <span className="score-badge">
                Score: {paper.relevance_score}/100
              </span>
            )}
          {(paper.sources || [paper.source]).map((src) => (
            <span key={src} className={`source-chip source-${src}`}>
              {src}
            </span>
          ))}
        </div>
        <span className="paper-date">
          {paper.published_date ||
            (paper.year ? String(paper.year) : "Date unavailable")}
        </span>
      </div>

      <h3 className="paper-title">{paper.title}</h3>

      <p className="paper-authors">
        <strong>Authors:</strong>{" "}
        {paper.authors && paper.authors.length > 0
          ? paper.authors.join(", ")
          : "Authors unavailable"}
      </p>

      <div className="paper-meta-row">
        <span>
          <strong>DOI:</strong>{" "}
          {paper.doi ? (
            safeDoiUrl ? (
              <a
                href={safeDoiUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-link"
              >
                {paper.doi}
              </a>
            ) : (
              <code>{paper.doi}</code>
            )
          ) : (
            <span className="muted-inline">Unavailable</span>
          )}
        </span>
        {paper.arxiv_id && (
          <span>
            <strong>arXiv:</strong> <code>{paper.arxiv_id}</code>
          </span>
        )}
        {paper.openalex_id && (
          <span>
            <strong>OpenAlex:</strong> <code>{paper.openalex_id}</code>
          </span>
        )}
      </div>

      <div className="paper-abstract-block">
        <strong>Abstract:</strong>{" "}
        {abstractText ? (
          <>
            <span>{displayedAbstract}</span>
            {isLongAbstract && (
              <button
                type="button"
                className="text-link-btn"
                onClick={() => setExpanded((prev) => !prev)}
              >
                {expanded ? "Show less" : "Show full abstract"}
              </button>
            )}
          </>
        ) : (
          <span className="muted-inline">Abstract unavailable from source</span>
        )}
      </div>

      {paper.score_explanation && (
        <p className="paper-explanation">
          <strong>Why this rank:</strong> {paper.score_explanation}
        </p>
      )}

      {paper.summary && (
        <div className="paper-notes">
          <strong>Evidence Notes:</strong>
          <pre className="notes-pre">{paper.summary}</pre>
        </div>
      )}

      <div className="paper-links">
        {safeUrl ? (
          <a
            href={safeUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="link-btn"
          >
            Original Source
          </a>
        ) : (
          <span className="muted-inline">Source URL unavailable</span>
        )}
        {safePdfUrl && (
          <a
            href={safePdfUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="link-btn link-btn-secondary"
          >
            PDF Link
          </a>
        )}
      </div>
    </article>
  );
}

export default function App() {
  const [topic, setTopic] = useState("");
  const [resultLimit, setResultLimit] = useState(5);
  const [selectedSources, setSelectedSources] = useState([
    "arxiv",
    "crossref",
    "openalex",
  ]);
  const [formError, setFormError] = useState("");
  const [actionNotice, setActionNotice] = useState("");

  const [connectionState, setConnectionState] = useState("checking");
  const [apiBaseUrl, setActiveApiBaseUrl] = useState(() => getApiBaseUrl());
  const [backendUrlInput, setBackendUrlInput] = useState(() => getApiBaseUrl());
  const [healthData, setHealthData] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [lastChecked, setLastChecked] = useState("");

  const [activeRun, setActiveRun] = useState(null);
  const [papers, setPapers] = useState([]);
  const [runsHistory, setRunsHistory] = useState([]);
  const [auditLogs, setAuditLogs] = useState([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isKilling, setIsKilling] = useState(false);

  const pollingRef = useRef(null);

  const stopPolling = useCallback(() => {
    if (pollingRef.current) {
      clearInterval(pollingRef.current);
      pollingRef.current = null;
    }
  }, []);

  const loadWorkspaceData = useCallback(async () => {
    try {
      const [runs, persistedPapers, logs] = await Promise.all([
        fetchResearchRuns(25),
        fetchPersistedPapers(100),
        fetchAuditLogs(100),
      ]);
      setRunsHistory(runs);
      setAuditLogs(logs);
      if (runs.length > 0) {
        const latest = await fetchResearchRunDetail(runs[0].id);
        setActiveRun(latest.run);
        setPapers(latest.papers.length > 0 ? latest.papers : persistedPapers);
      } else {
        setPapers(persistedPapers);
      }
    } catch {
      // Errors are surfaced through health status
    }
  }, []);

  const checkHealth = useCallback(async () => {
    setConnectionState("checking");
    setHealthError("");

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 5000);

    try {
      const data = await fetchBackendHealth(controller.signal);
      setHealthData(data);
      setConnectionState("connected");
      setLastChecked(new Date().toLocaleTimeString());
    } catch (err) {
      setHealthData(null);
      setConnectionState("disconnected");
      setLastChecked(new Date().toLocaleTimeString());
      if (err.name === "AbortError") {
        setHealthError("Request timed out while contacting the backend.");
      } else {
        setHealthError(
          err.message || "Unable to reach the FastAPI backend server."
        );
      }
    } finally {
      clearTimeout(timeoutId);
    }
  }, []);

  useEffect(() => {
    checkHealth();
    loadWorkspaceData();
    return () => stopPolling();
  }, [checkHealth, loadWorkspaceData, stopPolling]);

  const pollRunUntilDone = useCallback(
    (runId) => {
      stopPolling();
      const pollOnce = async () => {
        try {
          const detail = await fetchResearchRunDetail(runId);
          setActiveRun(detail.run);
          setPapers(detail.papers);
          const [runs, logs] = await Promise.all([
            fetchResearchRuns(25),
            fetchAuditLogs(100),
          ]);
          setRunsHistory(runs);
          setAuditLogs(logs);

          if (!["pending", "running"].includes(detail.run.status)) {
            stopPolling();
            setIsSubmitting(false);
          }
        } catch (err) {
          stopPolling();
          setIsSubmitting(false);
          setFormError(err.message || "Failed while polling research run.");
        }
      };

      pollOnce();
      pollingRef.current = setInterval(pollOnce, 650);
    },
    [stopPolling]
  );

  // Resume polling if page loaded while a run was already in progress
  useEffect(() => {
    if (
      activeRun &&
      ["pending", "running"].includes(activeRun.status) &&
      !pollingRef.current
    ) {
      pollRunUntilDone(activeRun.id);
    }
  }, [activeRun, pollRunUntilDone]);

  const toggleSource = (sourceId) => {
    setSelectedSources((prev) =>
      prev.includes(sourceId)
        ? prev.filter((item) => item !== sourceId)
        : [...prev, sourceId]
    );
  };

  const handleStartResearch = async (event) => {
    event.preventDefault();
    setFormError("");
    setActionNotice("");

    const trimmed = topic.trim().replace(/\s+/g, " ");
    if (!trimmed) {
      setFormError("Please enter a research topic before starting.");
      return;
    }
    if (trimmed.length < 2) {
      setFormError("Research topic must be at least 2 characters long.");
      return;
    }
    if (trimmed.length > MAX_TOPIC_LENGTH) {
      setFormError(
        `Research topic is too long (${trimmed.length}/${MAX_TOPIC_LENGTH} characters).`
      );
      return;
    }
    if (!/[A-Za-z0-9]/.test(trimmed)) {
      setFormError("Research topic must include letters or numbers.");
      return;
    }
    if (selectedSources.length === 0) {
      setFormError("Select at least one academic source.");
      return;
    }

    setIsSubmitting(true);
    try {
      const created = await startResearchRun({
        topic: trimmed,
        resultLimit,
        sources: selectedSources,
      });
      setActiveRun(created.run);
      setPapers([]);
      pollRunUntilDone(created.run.id);
    } catch (err) {
      setIsSubmitting(false);
      setFormError(err.message || "Failed to start research run.");
    }
  };

  const handleKillSwitch = async () => {
    setIsKilling(true);
    setActionNotice("");
    try {
      let res;
      if (activeRun && ["pending", "running"].includes(activeRun.status)) {
        res = await triggerRunKillSwitch(activeRun.id);
        const detail = await fetchResearchRunDetail(activeRun.id);
        setActiveRun(detail.run);
      } else {
        res = await triggerGlobalKillSwitch();
      }
      setActionNotice(res.message);
      const [runs, logs] = await Promise.all([
        fetchResearchRuns(25),
        fetchAuditLogs(100),
      ]);
      setRunsHistory(runs);
      setAuditLogs(logs);
      stopPolling();
      setIsSubmitting(false);
    } catch (err) {
      setFormError(err.message || "Kill switch request failed.");
    } finally {
      setIsKilling(false);
    }
  };

  const handleSelectRun = async (runId) => {
    setFormError("");
    setActionNotice("");
    try {
      const detail = await fetchResearchRunDetail(runId);
      setActiveRun(detail.run);
      setPapers(detail.papers);
      if (["pending", "running"].includes(detail.run.status)) {
        pollRunUntilDone(detail.run.id);
      } else {
        stopPolling();
      }
    } catch (err) {
      setFormError(err.message || "Could not load selected research run.");
    }
  };

  const handleApplyBackendUrl = (event) => {
    event.preventDefault();
    setHealthError("");
    try {
      const updated = setApiBaseUrl(backendUrlInput);
      setActiveApiBaseUrl(updated);
      setBackendUrlInput(updated);
      checkHealth();
      loadWorkspaceData();
    } catch (err) {
      setHealthError(err.message || "Invalid backend URL.");
    }
  };

  const statusLabel =
    connectionState === "connected"
      ? "Connected"
      : connectionState === "checking"
        ? "Checking..."
        : "Disconnected";

  const isRunActive =
    activeRun && ["pending", "running"].includes(activeRun.status);

  return (
    <div className="app-shell">
      <header className="top-header">
        <div className="brand-block">
          <div className="brand-badge">SS</div>
          <div>
            <h1>ScholarSentinel AI</h1>
            <p className="subtitle">
              Autonomous Research Intelligence &amp; Literature Management Agent
            </p>
          </div>
        </div>

        <div className="header-controls">
          <div
            className={`status-pill status-${connectionState}`}
            role="status"
            aria-live="polite"
          >
            <span className="status-dot" />
            <span>Backend: {statusLabel}</span>
          </div>
          <button
            type="button"
            className="secondary-btn"
            onClick={checkHealth}
            disabled={connectionState === "checking"}
          >
            {connectionState === "checking" ? "Checking..." : "Refresh Health"}
          </button>
          <button
            type="button"
            className="kill-btn"
            onClick={handleKillSwitch}
            disabled={isKilling || connectionState !== "connected"}
            title="Immediately halt active agent execution and record an audit event."
          >
            {isKilling
              ? "Stopping..."
              : isRunActive
                ? `Kill Switch (Stop #${activeRun.id})`
                : "Kill Switch"}
          </button>
        </div>
      </header>

      <main className="main-content">
        {/* Live Backend & Database Health Telemetry */}
        <section className="card health-card" aria-labelledby="health-heading">
          <div className="card-header">
            <div>
              <h2 id="health-heading">System &amp; Backend Status</h2>
              <p className="card-caption">
                Live response from <code>GET {apiBaseUrl}/api/health</code>
              </p>
            </div>
            {lastChecked && (
              <span className="timestamp-tag">Last checked: {lastChecked}</span>
            )}
          </div>

          {connectionState === "connected" && healthData ? (
            <div className="health-grid">
              <div className="metric-box">
                <span className="metric-label">Service Status</span>
                <strong className="metric-value text-success">
                  {healthData.status} ({healthData.stage})
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">SQLite Database</span>
                <strong className="metric-value">
                  {healthData.database?.status} —{" "}
                  <code>{healthData.database?.database_file}</code>
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">Initialized Tables</span>
                <strong className="metric-value">
                  {healthData.database?.tables?.length
                    ? healthData.database.tables.join(", ")
                    : "None"}
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">Server Timestamp (UTC)</span>
                <strong className="metric-value mono">
                  {healthData.timestamp}
                </strong>
              </div>
            </div>
          ) : connectionState === "checking" ? (
            <p className="muted-message">
              Contacting FastAPI backend at <code>{apiBaseUrl}</code>...
            </p>
          ) : (
            <div className="error-banner" role="alert">
              <strong>Disconnected from backend:</strong>{" "}
              {healthError || "Backend is not reachable."}{" "}
              <span className="error-hint">
                Make sure the FastAPI backend (Uvicorn) is running on{" "}
                <code>{apiBaseUrl}</code>
                {typeof window !== "undefined" &&
                window.location.hostname.endsWith("github.io")
                  ? " (GitHub Pages hosts the static React UI only; run Uvicorn locally or paste a hosted FastAPI backend URL below)."
                  : "."}
              </span>
              <form className="backend-url-form" onSubmit={handleApplyBackendUrl}>
                <input
                  type="url"
                  className="backend-url-input"
                  value={backendUrlInput}
                  onChange={(event) => setBackendUrlInput(event.target.value)}
                  placeholder="http://127.0.0.1:8000 or https://your-backend.onrender.com"
                  aria-label="FastAPI Backend URL"
                />
                <button type="submit" className="secondary-btn">
                  Connect Backend
                </button>
              </form>
            </div>
          )}
        </section>

        {/* Research Mission Launcher */}
        <section className="card launcher-card" aria-labelledby="launcher-heading">
          <div className="card-header">
            <div>
              <h2 id="launcher-heading">Research Mission Setup</h2>
              <p className="card-caption">
                Enter a research topic to autonomously plan searches across
                arXiv, Crossref, and OpenAlex, deduplicate papers, rank
                relevance, and persist evidence notes in SQLite.
              </p>
            </div>
            <span className="stage-badge">Autonomous Agent Ready</span>
          </div>

          <form className="launcher-form" onSubmit={handleStartResearch}>
            <label htmlFor="research-topic" className="sr-only">
              Research topic or question
            </label>
            <input
              id="research-topic"
              type="text"
              className="topic-input"
              maxLength={MAX_TOPIC_LENGTH + 20}
              placeholder="e.g., Multi-agent memory safety in large language models"
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
            />

            <div className="limit-control">
              <label htmlFor="result-limit">Limit / source</label>
              <select
                id="result-limit"
                value={resultLimit}
                onChange={(event) => setResultLimit(Number(event.target.value))}
              >
                <option value={3}>3</option>
                <option value={5}>5</option>
                <option value={10}>10</option>
                <option value={15}>15</option>
                <option value={25}>25</option>
              </select>
            </div>

            <button
              type="submit"
              className="primary-btn"
              disabled={
                isSubmitting || isRunActive || connectionState !== "connected"
              }
            >
              {isSubmitting || isRunActive
                ? "Agent Running..."
                : "Start Research"}
            </button>
          </form>

          <div className="source-selector-row">
            <span className="selector-label">Academic Sources:</span>
            {ALL_SOURCES.map((src) => (
              <label key={src.id} className="source-checkbox">
                <input
                  type="checkbox"
                  checked={selectedSources.includes(src.id)}
                  onChange={() => toggleSource(src.id)}
                />
                <span>{src.label}</span>
              </label>
            ))}
            <span className="char-counter">
              {topic.trim().length}/{MAX_TOPIC_LENGTH} chars
            </span>
          </div>

          {formError && (
            <div className="error-banner mt-sm" role="alert">
              {formError}
            </div>
          )}
          {actionNotice && (
            <div className="warning-banner mt-sm" role="status">
              {actionNotice}
            </div>
          )}
        </section>

        {/* Active Agent Execution & Source Distribution */}
        <section className="card" aria-labelledby="activity-heading">
          <div className="card-header">
            <div>
              <h2 id="activity-heading">Agent Activity &amp; Execution Status</h2>
              <p className="card-caption">
                {activeRun
                  ? `Run #${activeRun.id} — Topic: "${activeRun.topic}"`
                  : "Start a research query or select a run from history."}
              </p>
            </div>
            {activeRun && (
              <span className={`run-status-pill run-${activeRun.status}`}>
                {activeRun.status.replace(/_/g, " ")}
              </span>
            )}
          </div>

          {activeRun ? (
            <>
              <div className="progress-wrapper">
                <div className="progress-labels">
                  <span>
                    Current Step: <strong>{formatStepLabel(activeRun.current_step)}</strong>
                  </span>
                  <span>
                    Steps: {activeRun.steps_executed}/{activeRun.max_steps} ({activeRun.progress_percent}%)
                  </span>
                </div>
                <div className="progress-track">
                  <div
                    className={`progress-fill ${
                      activeRun.status === "killed"
                        ? "fill-warning"
                        : activeRun.status === "failed"
                          ? "fill-danger"
                          : ""
                    }`}
                    style={{ width: `${activeRun.progress_percent}%` }}
                  />
                </div>
              </div>

              <div className="metrics-strip">
                <div className="metric-box">
                  <span className="metric-label">Papers Discovered (Raw)</span>
                  <strong className="metric-value">{activeRun.total_discovered}</strong>
                </div>
                <div className="metric-box">
                  <span className="metric-label">Duplicates Removed</span>
                  <strong className="metric-value">{activeRun.duplicates_removed}</strong>
                </div>
                <div className="metric-box">
                  <span className="metric-label">Unique Ranked Papers</span>
                  <strong className="metric-value">{activeRun.saved_count}</strong>
                </div>
              </div>

              {activeRun.error_message && (
                <div className="warning-banner mt-sm">{activeRun.error_message}</div>
              )}

              {activeRun.research_brief && (
                <div className="brief-box mt-sm">
                  <strong>Evidence Brief:</strong> {activeRun.research_brief}
                </div>
              )}

              <div className="source-dist-grid mt-sm">
                {Object.values(activeRun.source_stats || {}).map((stat) => (
                  <div key={stat.source} className="source-stat-card">
                    <div className="source-stat-top">
                      <strong className="source-name">{stat.source}</strong>
                      <span className={`mini-status mini-${stat.status}`}>
                        {stat.status}
                      </span>
                    </div>
                    <div className="source-stat-body">
                      <span>Fetched: {stat.fetched_count}</span>
                      <span>Time: {stat.duration_ms} ms</span>
                    </div>
                    {stat.error_message && (
                      <p className="source-err">{stat.error_message}</p>
                    )}
                  </div>
                ))}
              </div>
            </>
          ) : (
            <div className="empty-state">
              <p className="empty-title">No autonomous runs executed yet</p>
              <p className="empty-desc">
                Submit a research topic above to launch real multi-source
                discovery and evidence synthesis.
              </p>
            </div>
          )}
        </section>

        {/* Ranked Research Library */}
        <section className="card" aria-labelledby="library-heading">
          <div className="card-header">
            <div>
              <h2 id="library-heading">Research Library (Ranked Papers)</h2>
              <p className="card-caption">
                Untrusted external metadata is sanitized. Relevance scores are
                explained transparently with zero fabricated metrics.
              </p>
            </div>
            <span className="count-pill">{papers.length} papers</span>
          </div>

          {papers.length > 0 ? (
            <div className="papers-list">
              {papers.map((paper, idx) => (
                <PaperCard key={paper.id} paper={paper} index={idx} />
              ))}
            </div>
          ) : (
            <div className="empty-state">
              <p className="empty-title">No papers to display for this view</p>
              <p className="empty-desc">
                Matching papers retrieved from arXiv, Crossref, and OpenAlex
                will appear here after a search completes.
              </p>
            </div>
          )}
        </section>

        {/* Bottom Split: Research History & Audit Trail */}
        <section className="bottom-split">
          <article className="card">
            <div className="card-header">
              <div>
                <h2>Research History</h2>
                <p className="card-caption">
                  Click any previous run stored in SQLite to inspect its results.
                </p>
              </div>
              <span className="count-pill">{runsHistory.length} runs</span>
            </div>

            {runsHistory.length > 0 ? (
              <div className="history-list">
                {runsHistory.map((run) => (
                  <button
                    key={run.id}
                    type="button"
                    className={`history-item ${
                      activeRun?.id === run.id ? "history-active" : ""
                    }`}
                    onClick={() => handleSelectRun(run.id)}
                  >
                    <div className="history-top">
                      <strong>#{run.id} {run.topic}</strong>
                      <span className={`mini-status mini-${run.status}`}>
                        {run.status}
                      </span>
                    </div>
                    <div className="history-meta">
                      <span>Saved: {run.saved_count}</span>
                      <span>Dupes merged: {run.duplicates_removed}</span>
                      <span>{formatDateTime(run.created_at)}</span>
                    </div>
                  </button>
                ))}
              </div>
            ) : (
              <div className="empty-state">
                <p className="empty-title">No search history yet</p>
                <p className="empty-desc">
                  Completed and stopped research sessions persist in SQLite.
                </p>
              </div>
            )}
          </article>

          <article className="card">
            <div className="card-header">
              <div>
                <h2>Audit Trail</h2>
                <p className="card-caption">
                  Transparent log of agent planning, tool calls, errors, and kill switches.
                </p>
              </div>
              <span className="count-pill">{auditLogs.length} events</span>
            </div>

            {auditLogs.length > 0 ? (
              <div className="audit-list">
                {auditLogs.map((log) => (
                  <div key={log.id} className="audit-item">
                    <div className="audit-top">
                      <span className="audit-action">
                        [{log.actor}] {log.action_type}
                        {log.run_id ? ` (Run #${log.run_id})` : ""}
                      </span>
                      <span className={`mini-status mini-${log.status}`}>
                        {log.status}
                      </span>
                    </div>
                    <div className="audit-time">
                      {formatDateTime(log.created_at)}
                    </div>
                    <code className="audit-details">
                      {JSON.stringify(log.details)}
                    </code>
                  </div>
                ))}
              </div>
            ) : (
              <div className="empty-state">
                <p className="empty-title">No audit events recorded</p>
                <p className="empty-desc">
                  Every search plan, external API request, and safety action is
                  logged here.
                </p>
              </div>
            )}
          </article>
        </section>
      </main>
    </div>
  );
}
