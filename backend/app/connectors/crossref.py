"""Crossref REST API connector for academic works metadata."""

import time
import httpx

from app.config import settings
from app.connectors.base import (
    NormalizedPaper,
    SourceRequestError,
    SourceSearchResult,
    fetch_with_guardrails,
    normalize_doi,
    sanitize_http_url,
    sanitize_untrusted_text,
)

CROSSREF_API_URL = "https://api.crossref.org/works"


def _extract_date(item: dict) -> tuple[str | None, int | None]:
    """Extract the best available publication date and year from Crossref date-parts."""
    for key in ("published", "published-online", "published-print", "issued"):
        block = item.get(key)
        if not isinstance(block, dict):
            continue
        date_parts = block.get("date-parts")
        if not isinstance(date_parts, list) or not date_parts:
            continue
        first = date_parts[0]
        if not isinstance(first, list) or not first:
            continue
        try:
            year = int(first[0])
        except (TypeError, ValueError):
            continue
        if len(first) >= 3:
            try:
                return f"{year:04d}-{int(first[1]):02d}-{int(first[2]):02d}", year
            except (TypeError, ValueError):
                return f"{year:04d}", year
        if len(first) == 2:
            try:
                return f"{year:04d}-{int(first[1]):02d}", year
            except (TypeError, ValueError):
                return f"{year:04d}", year
        return f"{year:04d}", year
    return None, None


def search_crossref(
    query: str,
    limit: int = 10,
    *,
    client: httpx.Client | None = None,
) -> SourceSearchResult:
    """Query Crossref /works endpoint and normalize returned metadata."""
    started = time.perf_counter()
    params = {
        "query": query,
        "rows": limit,
        "select": "DOI,title,author,abstract,published,published-print,published-online,issued,URL,link",
    }
    user_agent = (
        f"ScholarSentinelAI/0.2.0 (mailto:{settings.polite_contact_email})"
        if settings.polite_contact_email
        else "ScholarSentinelAI/0.2.0 (Academic Research Hackathon Project)"
    )
    headers = {"User-Agent": user_agent, "Accept": "application/json"}

    try:
        response = fetch_with_guardrails(
            CROSSREF_API_URL,
            source_name="crossref",
            params=params,
            headers=headers,
            client=client,
        )
        payload = response.json()
    except SourceRequestError as exc:
        return SourceSearchResult(
            source="crossref",
            status="error",
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    except ValueError:
        return SourceSearchResult(
            source="crossref",
            status="error",
            error_message="Malformed JSON response from Crossref",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    if not isinstance(payload, dict) or not isinstance(payload.get("message"), dict):
        return SourceSearchResult(
            source="crossref",
            status="error",
            error_message="Unexpected response structure from Crossref",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    items = payload["message"].get("items")
    if not isinstance(items, list):
        return SourceSearchResult(
            source="crossref",
            status="error",
            error_message="Missing items list in Crossref response",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    papers: list[NormalizedPaper] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_titles = item.get("title")
        raw_title = raw_titles[0] if isinstance(raw_titles, list) and raw_titles else None
        title = sanitize_untrusted_text(raw_title, strip_markup=True, max_length=500)
        if not title:
            continue

        authors: list[str] = []
        raw_authors = item.get("author")
        if isinstance(raw_authors, list):
            for author in raw_authors:
                if not isinstance(author, dict):
                    continue
                given = sanitize_untrusted_text(author.get("given"), max_length=80)
                family = sanitize_untrusted_text(author.get("family"), max_length=80)
                org_name = sanitize_untrusted_text(author.get("name"), max_length=120)
                full_name = " ".join(part for part in (given, family) if part) or org_name
                if full_name:
                    authors.append(full_name)

        published_date, year = _extract_date(item)
        abstract = sanitize_untrusted_text(
            item.get("abstract"), strip_markup=True, max_length=5000
        )
        doi = normalize_doi(item.get("DOI"))
        url = sanitize_http_url(item.get("URL")) or (
            f"https://doi.org/{doi}" if doi else None
        )

        pdf_url: str | None = None
        raw_links = item.get("link")
        if isinstance(raw_links, list):
            for link in raw_links:
                if (
                    isinstance(link, dict)
                    and link.get("content-type") == "application/pdf"
                ):
                    pdf_url = sanitize_http_url(link.get("URL"))
                    if pdf_url:
                        break

        papers.append(
            NormalizedPaper(
                title=title,
                authors=authors,
                source="crossref",
                sources=["crossref"],
                year=year,
                published_date=published_date,
                abstract=abstract,
                doi=doi,
                url=url,
                pdf_url=pdf_url,
            )
        )

    status = "ok" if papers else "empty"
    return SourceSearchResult(
        source="crossref",
        status=status,
        papers=papers,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
