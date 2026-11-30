const DEFAULT_API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const STORAGE_KEY = "scholarsentinel_api_url";

export function isSafeHttpUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") {
    return false;
  }
  try {
    const parsed = new URL(rawUrl.trim());
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export function getApiBaseUrl() {
  if (typeof window !== "undefined" && window.localStorage) {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && isSafeHttpUrl(saved)) {
      return saved.trim().replace(/\/+$/, "");
    }
  }
  return DEFAULT_API_BASE_URL;
}

export function setApiBaseUrl(nextUrl) {
  if (typeof window === "undefined" || !window.localStorage) {
    return DEFAULT_API_BASE_URL;
  }
  const trimmed = (nextUrl || "").trim().replace(/\/+$/, "");
  if (!trimmed) {
    window.localStorage.removeItem(STORAGE_KEY);
    return DEFAULT_API_BASE_URL;
  }
  if (!isSafeHttpUrl(trimmed)) {
    throw new Error("Backend URL must start with http:// or https://");
  }
  window.localStorage.setItem(STORAGE_KEY, trimmed);
  return trimmed;
}

async function parseErrorResponse(response) {
  let errorDetail = `Backend responded with HTTP ${response.status}`;
  try {
    const errorBody = await response.json();
    if (errorBody?.error) {
      if (Array.isArray(errorBody.details) && errorBody.details.length > 0) {
        const firstMsg = errorBody.details[0]?.msg;
        errorDetail = firstMsg ? `${errorBody.error}: ${firstMsg}` : errorBody.error;
      } else {
        errorDetail = errorBody.error;
      }
    } else if (errorBody?.detail) {
      errorDetail =
        typeof errorBody.detail === "string"
          ? errorBody.detail
          : JSON.stringify(errorBody.detail);
    }
  } catch {
    // Ignore non-JSON error responses
  }
  return new Error(errorDetail);
}

export async function fetchBackendHealth(signal) {
  const response = await fetch(`${getApiBaseUrl()}/api/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function startResearchRun({ topic, resultLimit, sources }) {
  const response = await fetch(`${getApiBaseUrl()}/api/research/runs`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify({
      topic,
      result_limit: Number(resultLimit),
      sources,
    }),
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchResearchRuns(limit = 25) {
  const response = await fetch(`${getApiBaseUrl()}/api/research/runs?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchResearchRunDetail(runId) {
  const response = await fetch(`${getApiBaseUrl()}/api/research/runs/${runId}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchPersistedPapers(limit = 100) {
  const response = await fetch(`${getApiBaseUrl()}/api/papers?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchAuditLogs(limit = 100) {
  const response = await fetch(`${getApiBaseUrl()}/api/audit-logs?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function triggerRunKillSwitch(runId) {
  const response = await fetch(`${getApiBaseUrl()}/api/research/runs/${runId}/kill`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function triggerGlobalKillSwitch() {
  const response = await fetch(`${getApiBaseUrl()}/api/system/kill`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export { DEFAULT_API_BASE_URL };
