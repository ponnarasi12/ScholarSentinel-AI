"""Pydantic schemas for Stage 1 and Stage 2 API requests and responses."""

import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator

from app.config import settings

ALLOWED_SOURCES = ("arxiv", "crossref", "openalex")


class DatabaseHealth(BaseModel):
    """Status details for the SQLite database."""

    status: str
    database_file: str
    tables: list[str]


class HealthResponse(BaseModel):
    """Response schema returned by GET /api/health."""

    status: str
    app_name: str
    version: str
    stage: str
    environment: str
    database: DatabaseHealth
    timestamp: str


class ResearchSearchRequest(BaseModel):
    """Validated request payload for POST /api/research/search."""

    topic: str = Field(..., description="Research topic or query string")
    result_limit: int = Field(
        default=10,
        ge=1,
        le=settings.max_result_limit,
        description="Maximum number of results to request per academic source",
    )
    sources: list[Literal["arxiv", "crossref", "openalex"]] = Field(
        default_factory=lambda: list(ALLOWED_SOURCES),
        description="Academic sources to search",
    )

    @field_validator("topic")
    @classmethod
    def validate_topic(cls, value: str) -> str:
        """Reject empty, punctuation-only, or excessively long research queries."""
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("Research topic cannot be empty.")
        if len(cleaned) < 2:
            raise ValueError("Research topic must be at least 2 characters long.")
        if len(cleaned) > settings.max_query_length:
            raise ValueError(
                f"Research topic cannot exceed {settings.max_query_length} characters."
            )
        if not re.search(r"[A-Za-z0-9]", cleaned):
            raise ValueError(
                "Research topic must contain at least one letter or number."
            )
        return cleaned

    @field_validator("sources")
    @classmethod
    def validate_sources(cls, value: list[str]) -> list[str]:
        """Deduplicate source list while ensuring at least one source is selected."""
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise ValueError("At least one academic source must be selected.")
        return deduped


class SourceStat(BaseModel):
    """Execution summary for one academic source during a search run."""

    source: str
    status: str
    fetched_count: int
    duration_ms: int
    error_message: str | None = None


class PaperOut(BaseModel):
    """Normalized academic paper returned by the API."""

    id: int
    title: str
    authors: list[str]
    year: int | None = None
    published_date: str | None = None
    abstract: str | None = None
    doi: str | None = None
    arxiv_id: str | None = None
    openalex_id: str | None = None
    source: str
    sources: list[str]
    url: str | None = None
    pdf_url: str | None = None
    relevance_score: float | None = None
    score_explanation: str | None = None
    summary: str | None = None
    created_at: str


class AuditLogOut(BaseModel):
    """Audit trail record returned by the API."""

    id: int
    run_id: int | None = None
    actor: str
    action_type: str
    status: str
    details: dict
    created_at: str


class ResearchRunOut(BaseModel):
    """Summary of a research run stored in SQLite."""

    id: int
    topic: str
    status: str
    kill_requested: bool = False
    current_step: str = "queued"
    progress_percent: int = 0
    steps_executed: int = 0
    max_steps: int = 12
    result_limit: int
    total_discovered: int
    duplicates_removed: int
    saved_count: int
    source_stats: dict[str, SourceStat]
    research_brief: str | None = None
    created_at: str
    updated_at: str
    error_message: str | None = None


class KillSwitchResponse(BaseModel):
    """Response returned when activating the kill switch."""

    status: str
    killed_runs: list[int]
    message: str


class ResearchRunDetailResponse(BaseModel):
    """Detailed response returned for a search run or history lookup."""

    run: ResearchRunOut
    papers: list[PaperOut]
    audit_logs: list[AuditLogOut]
