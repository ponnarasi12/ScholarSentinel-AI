"""OpenAlex REST API connector for academic works metadata."""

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

OPENALEX_API_URL = "https://api.openalex.org/works"


def _reconstruct_abstract(inverted_index: object) -> str | None:
    """Reconstruct abstract text solely from OpenAlex abstract_inverted_index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return None
    positioned_words: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                positioned_words.append((pos, word))
    if not positioned_words:
        return None
    positioned_words.sort(key=lambda pair: pair[0])
    reconstructed = " ".join(word for _, word in positioned_words)
    return sanitize_untrusted_text(reconstructed, max_length=5000)


def _extract_openalex_id(raw_id: str | None) -> str | None:
    if not raw_id or not isinstance(raw_id, str):
        return None
    cleaned = raw_id.strip().rstrip("/")
    if "/" in cleaned:
        cleaned = cleaned.rsplit("/", 1)[-1]
    return cleaned or None


def search_openalex(
    query: str,
    limit: int = 10,
    *,
    client: httpx.Client | None = None,
) -> SourceSearchResult:
    """Query OpenAlex /works endpoint and normalize returned metadata."""
    started = time.perf_counter()
    params: dict[str, object] = {
        "search": query,
        "per-page": limit,
    }
    if settings.polite_contact_email:
        params["mailto"] = settings.polite_contact_email

    headers = {"User-Agent": "ScholarSentinelAI/0.2.0", "Accept": "application/json"}

    try:
        response = fetch_with_guardrails(
            OPENALEX_API_URL,
            source_name="openalex",
            params=params,
            headers=headers,
            client=client,
        )
        payload = response.json()
    except SourceRequestError as exc:
        return SourceSearchResult(
            source="openalex",
            status="error",
            error_message=str(exc),
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    except ValueError:
        return SourceSearchResult(
            source="openalex",
            status="error",
            error_message="Malformed JSON response from OpenAlex",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        return SourceSearchResult(
            source="openalex",
            status="error",
            error_message="Unexpected response structure from OpenAlex",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    papers: list[NormalizedPaper] = []
    for item in payload["results"]:
        if not isinstance(item, dict):
            continue
        title = sanitize_untrusted_text(
            item.get("title") or item.get("display_name"),
            strip_markup=True,
            max_length=500,
        )
        if not title:
            continue

        authors: list[str] = []
        authorships = item.get("authorships")
        if isinstance(authorships, list):
            for entry in authorships:
                if not isinstance(entry, dict):
                    continue
                author_obj = entry.get("author")
                if isinstance(author_obj, dict):
                    name = sanitize_untrusted_text(
                        author_obj.get("display_name"), max_length=150
                    )
                    if name:
                        authors.append(name)

        year_raw = item.get("publication_year")
        year = year_raw if isinstance(year_raw, int) else None
        published_date = sanitize_untrusted_text(
            item.get("publication_date"), max_length=32
        ) or (str(year) if year is not None else None)

        abstract = _reconstruct_abstract(item.get("abstract_inverted_index"))
        doi = normalize_doi(item.get("doi"))
        openalex_id = _extract_openalex_id(item.get("id"))

        primary_location = item.get("primary_location")
        landing_url = None
        location_pdf = None
        if isinstance(primary_location, dict):
            landing_url = sanitize_http_url(primary_location.get("landing_page_url"))
            location_pdf = sanitize_http_url(primary_location.get("pdf_url"))

        oa_block = item.get("open_access")
        oa_url = (
            sanitize_http_url(oa_block.get("oa_url"))
            if isinstance(oa_block, dict)
            else None
        )

        url = landing_url or sanitize_http_url(item.get("id"))
        pdf_url = location_pdf or oa_url

        papers.append(
            NormalizedPaper(
                title=title,
                authors=authors,
                source="openalex",
                sources=["openalex"],
                year=year,
                published_date=published_date,
                abstract=abstract,
                doi=doi,
                openalex_id=openalex_id,
                url=url,
                pdf_url=pdf_url,
            )
        )

    status = "ok" if papers else "empty"
    return SourceSearchResult(
        source="openalex",
        status=status,
        papers=papers,
        duration_ms=int((time.perf_counter() - started) * 1000),
    )
