"""Deduplication logic across academic sources and against SQLite persistence."""

import json
import sqlite3

from app.connectors.base import NormalizedPaper, normalize_arxiv_id, normalize_doi, normalize_title


def _author_surnames(authors: list[str]) -> set[str]:
    """Extract lowercase last-name tokens for conservative title-fallback verification."""
    surnames: set[str] = set()
    for author in authors:
        parts = [p.strip(".,;:").lower() for p in author.split() if p.strip(".,;:")]
        if parts:
            last = parts[-1]
            if len(last) >= 2:
                surnames.add(last)
    return surnames


def _titles_match_safely(
    *,
    title_a: str,
    year_a: int | None,
    authors_a: list[str],
    title_b: str,
    year_b: int | None,
    authors_b: list[str],
) -> bool:
    """Match normalized titles only when guards prevent merging unrelated papers."""
    norm_a = normalize_title(title_a)
    norm_b = normalize_title(title_b)
    if not norm_a or norm_a != norm_b:
        return False

    # Guard 1: reject short/generic titles like "Editorial", "Preface", "Introduction"
    if len(norm_a) < 15 or len(norm_a.split()) < 3:
        return False

    # Guard 2: if both publication years are known, they must be within 1 year
    if year_a is not None and year_b is not None and abs(year_a - year_b) > 1:
        return False

    # Guard 3: if both records list authors, require at least one overlapping surname
    if authors_a and authors_b:
        surnames_a = _author_surnames(authors_a)
        surnames_b = _author_surnames(authors_b)
        if surnames_a and surnames_b and not (surnames_a & surnames_b):
            return False

    return True


def are_papers_duplicate(paper_a: NormalizedPaper, paper_b: NormalizedPaper) -> bool:
    """Determine if two normalized papers represent the same scholarly work."""
    doi_a = normalize_doi(paper_a.doi)
    doi_b = normalize_doi(paper_b.doi)
    if doi_a and doi_b:
        return doi_a == doi_b

    arxiv_a = normalize_arxiv_id(paper_a.arxiv_id)
    arxiv_b = normalize_arxiv_id(paper_b.arxiv_id)
    if arxiv_a and arxiv_b:
        return arxiv_a == arxiv_b

    return _titles_match_safely(
        title_a=paper_a.title,
        year_a=paper_a.year,
        authors_a=paper_a.authors,
        title_b=paper_b.title,
        year_b=paper_b.year,
        authors_b=paper_b.authors,
    )


def merge_papers(primary: NormalizedPaper, incoming: NormalizedPaper) -> NormalizedPaper:
    """Merge non-empty metadata fields from an incoming duplicate into primary."""
    combined_sources = list(dict.fromkeys([*primary.sources, *incoming.sources, incoming.source]))

    authors = primary.authors
    if not authors or (incoming.authors and len(incoming.authors) > len(authors)):
        authors = incoming.authors

    abstract = primary.abstract
    if incoming.abstract and (not abstract or len(incoming.abstract) > len(abstract)):
        abstract = incoming.abstract

    published_date = primary.published_date
    if incoming.published_date and (
        not published_date or len(incoming.published_date) > len(published_date)
    ):
        published_date = incoming.published_date

    return NormalizedPaper(
        title=primary.title if len(primary.title) >= len(incoming.title) else incoming.title,
        authors=authors,
        source=primary.source,
        sources=combined_sources,
        year=primary.year or incoming.year,
        published_date=published_date,
        abstract=abstract,
        doi=normalize_doi(primary.doi) or normalize_doi(incoming.doi),
        arxiv_id=normalize_arxiv_id(primary.arxiv_id) or normalize_arxiv_id(incoming.arxiv_id),
        openalex_id=primary.openalex_id or incoming.openalex_id,
        url=primary.url or incoming.url,
        pdf_url=primary.pdf_url or incoming.pdf_url,
    )


def deduplicate_papers(papers: list[NormalizedPaper]) -> tuple[list[NormalizedPaper], int]:
    """Deduplicate a batch of papers across sources, returning unique list and removed count."""
    unique_papers: list[NormalizedPaper] = []
    doi_index: dict[str, int] = {}
    arxiv_index: dict[str, int] = {}
    title_index: dict[str, list[int]] = {}
    duplicates_removed = 0

    for candidate in papers:
        match_idx: int | None = None
        doi = normalize_doi(candidate.doi)
        arxiv_id = normalize_arxiv_id(candidate.arxiv_id)
        norm_title = normalize_title(candidate.title)

        if doi and doi in doi_index:
            match_idx = doi_index[doi]
        elif arxiv_id and arxiv_id in arxiv_index:
            match_idx = arxiv_index[arxiv_id]
        elif norm_title and norm_title in title_index:
            for existing_idx in title_index[norm_title]:
                if _titles_match_safely(
                    title_a=unique_papers[existing_idx].title,
                    year_a=unique_papers[existing_idx].year,
                    authors_a=unique_papers[existing_idx].authors,
                    title_b=candidate.title,
                    year_b=candidate.year,
                    authors_b=candidate.authors,
                ):
                    match_idx = existing_idx
                    break

        if match_idx is not None:
            merged = merge_papers(unique_papers[match_idx], candidate)
            unique_papers[match_idx] = merged
            duplicates_removed += 1
            if merged.doi:
                doi_index[merged.doi] = match_idx
            if merged.arxiv_id:
                arxiv_index[merged.arxiv_id] = match_idx
            merged_norm = normalize_title(merged.title)
            if merged_norm:
                title_index.setdefault(merged_norm, [])
                if match_idx not in title_index[merged_norm]:
                    title_index[merged_norm].append(match_idx)
        else:
            idx = len(unique_papers)
            unique_papers.append(candidate)
            if doi:
                doi_index[doi] = idx
            if arxiv_id:
                arxiv_index[arxiv_id] = idx
            if norm_title:
                title_index.setdefault(norm_title, []).append(idx)

    return unique_papers, duplicates_removed


def find_existing_paper_row(
    connection: sqlite3.Connection,
    paper: NormalizedPaper,
) -> sqlite3.Row | None:
    """Find a matching persisted paper in SQLite to prevent duplicate rows across runs."""
    doi = normalize_doi(paper.doi)
    if doi:
        row = connection.execute(
            "SELECT * FROM papers WHERE lower(doi) = ? LIMIT 1;", (doi,)
        ).fetchone()
        if row is not None:
            return row

    arxiv_id = normalize_arxiv_id(paper.arxiv_id)
    if arxiv_id:
        row = connection.execute(
            "SELECT * FROM papers WHERE lower(arxiv_id) = ? LIMIT 1;", (arxiv_id,)
        ).fetchone()
        if row is not None:
            return row

    norm_title = normalize_title(paper.title)
    if norm_title and len(norm_title) >= 15 and len(norm_title.split()) >= 3:
        rows = connection.execute(
            "SELECT * FROM papers WHERE normalized_title = ?;", (norm_title,)
        ).fetchall()
        for row in rows:
            try:
                existing_authors = json.loads(row["authors"] or "[]")
            except ValueError:
                existing_authors = []
            if _titles_match_safely(
                title_a=row["title"],
                year_a=row["year"],
                authors_a=existing_authors,
                title_b=paper.title,
                year_b=paper.year,
                authors_b=paper.authors,
            ):
                return row

    return None
