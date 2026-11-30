"""arXiv Atom API connector using defusedxml for safe parsing of untrusted XML."""

import time
import defusedxml.ElementTree as ET
from defusedxml.common import DefusedXmlException
import httpx

from app.connectors.base import (
    NormalizedPaper,
    SourceRequestError,
    SourceSearchResult,
    fetch_with_guardrails,
    normalize_arxiv_id,
    normalize_doi,
    sanitize_http_url,
    sanitize_untrusted_text,
)

ARXIV_API_URL = "https://export.arxiv.org/api/query"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def _parse_year(date_str: str | None) -> int | None:
    if not date_str or len(date_str) < 4:
        return None
    try:
        return int(date_str[:4])
    except ValueError:
        return None


def search_arxiv(
    query: str,
    limit: int = 10,
    *,
    client: httpx.Client | None = None,
) -> SourceSearchResult:
    """Query the live arXiv Atom feed and normalize returned entries."""
    started = time.perf_counter()
    params = {
        "search_query": f"all:{query}",
        "start": 0,
        "max_results": limit,
        "sortBy": "relevance",
        "sortOrder": "descending",
    }
    headers = {"User-Agent": "ScholarSentinelAI/0.2.0"}

    try:
        response = fetch_with_guardrails(
            ARXIV_API_URL,
            source_name="arxiv",
            params=params,
            headers=headers,
            client=client,
        )
        root = ET.fromstring(response.text)
    except SourceRequestError as exc:
        return SourceSearchResult(
            source="arxiv",
            status="error",
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    except (ET.ParseError, DefusedXmlException, ValueError) as exc:
        return SourceSearchResult(
            source="arxiv",
            status="error",
            error_message=f"Malformed XML response from arXiv: {exc.__class__.__name__}",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    if root is None or not root.tag.endswith("feed"):
        return SourceSearchResult(
            source="arxiv",
            status="error",
            error_message="Unexpected XML root element from arXiv",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    papers: list[NormalizedPaper] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        title = sanitize_untrusted_text(entry.findtext("atom:title", default="", namespaces=ATOM_NS), max_length=500)
        if not title:
            continue

        raw_id = sanitize_untrusted_text(entry.findtext("atom:id", default="", namespaces=ATOM_NS), max_length=300)
        arxiv_id = normalize_arxiv_id(raw_id)
        url = sanitize_http_url(raw_id)

        authors: list[str] = []
        for author_el in entry.findall("atom:author", ATOM_NS):
            name = sanitize_untrusted_text(
                author_el.findtext("atom:name", default="", namespaces=ATOM_NS),
                max_length=150,
            )
            if name:
                authors.append(name)

        published_raw = sanitize_untrusted_text(
            entry.findtext("atom:published", default="", namespaces=ATOM_NS),
            max_length=40,
        )
        published_date = published_raw[:10] if published_raw and len(published_raw) >= 10 else published_raw
        year = _parse_year(published_date)

        abstract = sanitize_untrusted_text(
            entry.findtext("atom:summary", default="", namespaces=ATOM_NS),
            max_length=5000,
        )
        doi = normalize_doi(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS))

        pdf_url: str | None = None
        for link_el in entry.findall("atom:link", ATOM_NS):
            if link_el.attrib.get("title") == "pdf" or link_el.attrib.get("type") == "application/pdf":
                pdf_url = sanitize_http_url(link_el.attrib.get("href"))
                if pdf_url:
                    break

        papers.append(
            NormalizedPaper(
                title=title,
                authors=authors,
                source="arxiv",
                sources=["arxiv"],
                year=year,
                published_date=published_date,
                abstract=abstract,
                doi=doi,
                arxiv_id=arxiv_id,
                url=url,
                pdf_url=pdf_url,
            )
        )

    status = "ok" if papers else "empty"
    return SourceSearchResult(
        source="arxiv",
        status=status,
        papers=papers,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
