"""Shared normalization, sanitization, rate limiting, and HTTP helpers for academic connectors."""

from dataclasses import dataclass, field
import html
import re
import threading
import time
from urllib.parse import urlparse
import httpx

from app.config import settings

_TAG_RE = re.compile(r"<[^>]+>")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ARXIV_VERSION_RE = re.compile(r"v\d+$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")

_rate_lock = threading.Lock()
_last_request_by_source: dict[str, float] = {}


class SourceRequestError(Exception):
    """Raised when an external academic API request fails or returns invalid HTTP status."""


@dataclass
class NormalizedPaper:
    """Common metadata structure shared by all academic connectors."""

    title: str
    authors: list[str]
    source: str
    sources: list[str] = field(default_factory=list)
    year: int | None = None
    published_date: str | None = None
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    openalex_id: str | None = None
    url: str | None = None
    pdf_url: str | None = None

    def __post_init__(self) -> None:
        if not self.sources:
            self.sources = [self.source]


@dataclass
class SourceSearchResult:
    """Result container returned by a single academic source connector."""

    source: str
    status: str  # "ok" | "empty" | "error"
    papers: list[NormalizedPaper] = field(default_factory=list)
    error_message: str | None = None
    duration_ms: int = 0


def sanitize_untrusted_text(
    text: str | None,
    *,
    strip_markup: bool = False,
    max_length: int = 5000,
) -> str | None:
    """Clean untrusted external text without executing or interpreting content."""
    if text is None:
        return None
    cleaned = str(text)
    if strip_markup:
        cleaned = _TAG_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        return cleaned[: max_length - 3].rstrip() + "..."
    return cleaned


def sanitize_http_url(raw_url: str | None) -> str | None:
    """Allow only http:// or https:// URLs from untrusted external metadata."""
    if not raw_url:
        return None
    candidate = raw_url.strip()
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return candidate


def normalize_doi(raw_doi: str | None) -> str | None:
    """Normalize a DOI string to lowercase canonical form without URL prefixes."""
    if not raw_doi:
        return None
    cleaned = raw_doi.strip()
    for prefix in (
        "https://doi.org/",
        "http://doi.org/",
        "https://dx.doi.org/",
        "http://dx.doi.org/",
        "doi:",
    ):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break
    cleaned = cleaned.strip().lower()
    return cleaned or None


def normalize_arxiv_id(raw_id: str | None) -> str | None:
    """Extract canonical arXiv identifier without URL prefix or version suffix."""
    if not raw_id:
        return None
    cleaned = raw_id.strip()
    if "arxiv.org/abs/" in cleaned.lower():
        cleaned = cleaned.split("/abs/", 1)[1]
    elif "arxiv.org/pdf/" in cleaned.lower():
        cleaned = cleaned.split("/pdf/", 1)[1].removesuffix(".pdf")
    elif cleaned.lower().startswith("arxiv:"):
        cleaned = cleaned[6:]
    cleaned = cleaned.strip().rstrip("/")
    cleaned = _ARXIV_VERSION_RE.sub("", cleaned)
    return cleaned.lower() or None


def normalize_title(raw_title: str | None) -> str:
    """Normalize a paper title for safe fallback duplicate matching."""
    if not raw_title:
        return ""
    lowered = raw_title.lower()
    stripped = _NON_ALNUM_RE.sub(" ", lowered)
    return " ".join(stripped.split()).strip()


def _wait_for_rate_limit(source_name: str) -> None:
    """Enforce a minimum polite interval between live HTTP requests per source."""
    interval = settings.rate_limit_interval_seconds
    if interval <= 0:
        return
    with _rate_lock:
        now = time.monotonic()
        last = _last_request_by_source.get(source_name)
        if last is not None:
            wait_for = interval - (now - last)
            if wait_for > 0:
                time.sleep(wait_for)
        _last_request_by_source[source_name] = time.monotonic()


def fetch_with_guardrails(
    url: str,
    *,
    source_name: str,
    params: dict | None = None,
    headers: dict[str, str] | None = None,
    client: httpx.Client | None = None,
) -> httpx.Response:
    """Perform an allowlisted HTTP GET with timeout, rate limiting, and bounded retries."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in settings.allowlisted_hosts:
        raise SourceRequestError(f"Blocked non-allowlisted host: {parsed.netloc}")

    owns_client = client is None
    active_client = client or httpx.Client(
        timeout=settings.http_timeout_seconds,
        follow_redirects=True,
    )

    try:
        attempts = settings.http_max_retries + 1
        last_error: Exception | None = None
        for attempt in range(attempts):
            if owns_client:
                _wait_for_rate_limit(source_name)
            try:
                response = active_client.get(url, params=params, headers=headers)
            except httpx.TimeoutException as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(0.6)
                    continue
                raise SourceRequestError(
                    f"{source_name} request timed out after {settings.http_timeout_seconds}s"
                ) from exc
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < attempts - 1:
                    time.sleep(0.6)
                    continue
                raise SourceRequestError(
                    f"{source_name} network error: {exc.__class__.__name__}"
                ) from exc

            if response.status_code == 429:
                if attempt < attempts - 1:
                    retry_after = response.headers.get("Retry-After", "1")
                    try:
                        delay = min(float(retry_after), 2.5)
                    except ValueError:
                        delay = 1.0
                    time.sleep(max(delay, 0.5))
                    continue
                raise SourceRequestError(f"{source_name} rate limited (HTTP 429)")

            if response.status_code in (502, 503, 504):
                if attempt < attempts - 1:
                    time.sleep(0.8)
                    continue
                raise SourceRequestError(
                    f"{source_name} temporarily unavailable (HTTP {response.status_code})"
                )

            if response.status_code >= 400:
                raise SourceRequestError(
                    f"{source_name} returned HTTP {response.status_code}"
                )

            return response

        raise SourceRequestError(f"{source_name} failed: {last_error}")
    finally:
        if owns_client:
            active_client.close()
