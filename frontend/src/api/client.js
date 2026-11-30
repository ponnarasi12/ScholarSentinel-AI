const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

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
  const response = await fetch(`${API_BASE_URL}/api/health`, {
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
  const response = await fetch(`${API_BASE_URL}/api/research/runs`, {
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
  const response = await fetch(`${API_BASE_URL}/api/research/runs?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchResearchRunDetail(runId) {
  const response = await fetch(`${API_BASE_URL}/api/research/runs/${runId}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchPersistedPapers(limit = 100) {
  const response = await fetch(`${API_BASE_URL}/api/papers?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function fetchAuditLogs(limit = 100) {
  const response = await fetch(`${API_BASE_URL}/api/audit-logs?limit=${limit}`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function triggerRunKillSwitch(runId) {
  const response = await fetch(`${API_BASE_URL}/api/research/runs/${runId}/kill`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export async function triggerGlobalKillSwitch() {
  const response = await fetch(`${API_BASE_URL}/api/system/kill`, {
    method: "POST",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }
  return response.json();
}

export function isSafeHttpUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") {
    return false;
  }
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

export { API_BASE_URL };
