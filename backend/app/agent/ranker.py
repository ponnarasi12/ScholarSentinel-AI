"""Explainable keyword and recency relevance ranking without fabricated metrics."""

from datetime import datetime, timezone
import re

from app.connectors.base import NormalizedPaper

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "into",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "this",
        "to",
        "using",
        "via",
        "with",
    }
)
_WORD_RE = re.compile(r"[a-z0-9]+")


def extract_query_terms(topic: str) -> list[str]:
    """Extract deduplicated lowercase search terms from a research topic."""
    tokens = _WORD_RE.findall(topic.lower())
    meaningful = [tok for tok in tokens if len(tok) >= 2 and tok not in _STOPWORDS]
    if not meaningful:
        meaningful = [tok for tok in tokens if len(tok) >= 1]
    return list(dict.fromkeys(meaningful))


def _token_set(text: str | None) -> set[str]:
    if not text:
        return set()
    return set(_WORD_RE.findall(text.lower()))


def score_paper(
    paper: NormalizedPaper,
    topic: str,
    *,
    reference_year: int | None = None,
) -> tuple[float, str]:
    """Compute a transparent 0-100 relevance score and explanation for one paper."""
    terms = extract_query_terms(topic)
    phrase = " ".join(_WORD_RE.findall(topic.lower()))

    title_lower = " ".join(_WORD_RE.findall(paper.title.lower()))
    abstract_lower = " ".join(_WORD_RE.findall((paper.abstract or "").lower()))

    title_tokens = _token_set(paper.title)
    abstract_tokens = _token_set(paper.abstract)

    reasons: list[str] = []
    score = 0.0

    if terms:
        title_hits = [t for t in terms if t in title_tokens]
        abstract_hits = [t for t in terms if t in abstract_tokens]

        title_ratio = len(title_hits) / len(terms)
        score += title_ratio * 45.0
        if title_hits:
            reasons.append(
                f"Title matched {len(title_hits)}/{len(terms)} terms ({', '.join(title_hits[:5])})"
            )
        else:
            reasons.append(f"Title matched 0/{len(terms)} query terms")

        if phrase and len(terms) >= 2 and phrase in title_lower:
            score += 15.0
            reasons.append("Exact topic phrase in title (+15)")

        if paper.abstract:
            abstract_ratio = len(abstract_hits) / len(terms)
            score += abstract_ratio * 28.0
            if abstract_hits:
                reasons.append(
                    f"Abstract matched {len(abstract_hits)}/{len(terms)} terms ({', '.join(abstract_hits[:5])})"
                )
            else:
                reasons.append(f"Abstract matched 0/{len(terms)} query terms")
            if phrase and len(terms) >= 2 and phrase in abstract_lower:
                score += 7.0
                reasons.append("Exact topic phrase in abstract (+7)")
        else:
            reasons.append("Abstract unavailable (0 abstract points)")
    else:
        reasons.append("No keyword terms available for matching")

    current_year = reference_year or datetime.now(timezone.utc).year
    if paper.year is not None:
        age = max(0, current_year - paper.year)
        if age <= 1:
            recency_pts = 5.0
        elif age <= 3:
            recency_pts = 3.5
        elif age <= 5:
            recency_pts = 2.0
        elif age <= 10:
            recency_pts = 1.0
        else:
            recency_pts = 0.0
        score += recency_pts
        reasons.append(f"Year {paper.year} (+{recency_pts:g} recency)")
    else:
        reasons.append("Publication year unavailable (0 recency points)")

    final_score = round(min(100.0, max(0.0, score)), 1)
    return final_score, "; ".join(reasons)


def rank_papers(
    papers: list[NormalizedPaper],
    topic: str,
) -> list[tuple[NormalizedPaper, float, str]]:
    """Score and sort papers from highest relevance score to lowest."""
    scored: list[tuple[NormalizedPaper, float, str]] = []
    for paper in papers:
        score, explanation = score_paper(paper, topic)
        scored.append((paper, score, explanation))

    scored.sort(
        key=lambda item: (
            item[1],
            item[0].year or 0,
            1 if item[0].abstract else 0,
        ),
        reverse=True,
    )
    return scored
