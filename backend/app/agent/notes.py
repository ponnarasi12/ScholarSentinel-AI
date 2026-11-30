"""Evidence-backed research note and literature brief generator (no LLM required)."""

import re

from app.connectors.base import NormalizedPaper
from app.models import SourceStat

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _extract_key_sentences(abstract: str | None, max_sentences: int = 2) -> list[str]:
    """Extract clean lead/key sentences directly from the retrieved abstract."""
    if not abstract:
        return []
    parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(abstract.strip()) if len(s.strip()) >= 20]
    if not parts:
        return [abstract[:280].strip()]
    if len(parts) <= max_sentences:
        return parts
    return [parts[0], parts[-1]]


def generate_paper_notes(
    paper: NormalizedPaper,
    *,
    relevance_score: float,
    score_explanation: str,
) -> str:
    """Create grounded research notes strictly from retrieved paper metadata and abstract."""
    lines: list[str] = []

    if paper.authors:
        author_preview = ", ".join(paper.authors[:3])
        if len(paper.authors) > 3:
            author_preview += f" (+{len(paper.authors) - 3} more)"
    else:
        author_preview = "Authors unavailable"

    date_text = paper.published_date or (str(paper.year) if paper.year else "Date unavailable")
    sources_text = ", ".join(paper.sources)
    lines.append(f"Metadata: {author_preview} | {date_text} | Sources: {sources_text}")

    sentences = _extract_key_sentences(paper.abstract, max_sentences=2)
    if sentences:
        lines.append("Abstract evidence: " + " ".join(sentences))
    else:
        lines.append("Abstract evidence: Abstract unavailable from source API.")

    lines.append(f"Relevance ({relevance_score}/100): {score_explanation}")
    return "\n".join(lines)


def generate_research_brief(
    *,
    topic: str,
    ranked_papers: list[tuple[NormalizedPaper, float, str]],
    source_stats: dict[str, SourceStat],
    duplicates_removed: int,
) -> str:
    """Generate an honest, evidence-only brief summarizing the completed research run."""
    ok_sources = [s for s, stat in source_stats.items() if stat.status == "ok"]
    empty_sources = [s for s, stat in source_stats.items() if stat.status == "empty"]
    failed_sources = [
        f"{s} ({stat.error_message or 'error'})"
        for s, stat in source_stats.items()
        if stat.status == "error"
    ]

    parts: list[str] = [
        f'Topic: "{topic}".',
        f"Unique papers saved: {len(ranked_papers)} (duplicates merged: {duplicates_removed}).",
    ]
    if ok_sources:
        parts.append(f"Sources returning results: {', '.join(ok_sources)}.")
    if empty_sources:
        parts.append(f"Sources returning 0 matches: {', '.join(empty_sources)}.")
    if failed_sources:
        parts.append(f"Unavailable/failed sources: {'; '.join(failed_sources)}.")

    if ranked_papers:
        top_items = []
        for idx, (paper, score, _) in enumerate(ranked_papers[:3], start=1):
            year_label = str(paper.year) if paper.year else "n.d."
            ref = f"DOI:{paper.doi}" if paper.doi else (paper.url or "no URL")
            top_items.append(f"{idx}. {paper.title} ({year_label}, score {score}, {ref})")
        parts.append("Top ranked evidence: " + " | ".join(top_items))
    else:
        parts.append("No matching papers were found across the available sources.")

    return " ".join(parts)
