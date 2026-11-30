"""API routes for autonomous research runs, paper library, kill switch, and audit logs."""

import json
import sqlite3
import threading
from fastapi import APIRouter, HTTPException, Query, status

from app.agent.orchestrator import create_research_run, execute_research_run
from app.agent.safety import request_global_kill, request_run_kill
from app.database import db_session
from app.models import (
    AuditLogOut,
    KillSwitchResponse,
    PaperOut,
    ResearchRunDetailResponse,
    ResearchRunOut,
    ResearchSearchRequest,
    SourceStat,
)

router = APIRouter(tags=["Research Agent"])


def _row_to_run(row: sqlite3.Row) -> ResearchRunOut:
    raw_stats = json.loads(row["source_stats"] or "{}")
    parsed_stats = {
        key: SourceStat(**val) for key, val in raw_stats.items() if isinstance(val, dict)
    }
    return ResearchRunOut(
        id=int(row["id"]),
        topic=row["topic"],
        status=row["status"],
        kill_requested=bool(row["kill_requested"]),
        current_step=row["current_step"] or "queued",
        progress_percent=int(row["progress_percent"] or 0),
        steps_executed=int(row["steps_executed"] or 0),
        max_steps=int(row["max_steps"] or 8),
        result_limit=int(row["result_limit"] or 10),
        total_discovered=int(row["total_discovered"] or 0),
        duplicates_removed=int(row["duplicates_removed"] or 0),
        saved_count=int(row["saved_count"] or 0),
        source_stats=parsed_stats,
        research_brief=row["research_brief"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        error_message=row["error_message"],
    )


def _row_to_paper(row: sqlite3.Row) -> PaperOut:
    try:
        authors = json.loads(row["authors"] or "[]")
    except ValueError:
        authors = []
    try:
        sources = json.loads(row["sources"] or "[]")
    except ValueError:
        sources = [row["source"]] if row["source"] else []
    if not sources and row["source"]:
        sources = [row["source"]]

    score = row["relevance_score"]
    explanation = row["score_explanation"]
    if "run_rank_score" in row.keys() and row["run_rank_score"] is not None:
        score = row["run_rank_score"]
    if "run_score_explanation" in row.keys() and row["run_score_explanation"]:
        explanation = row["run_score_explanation"]

    return PaperOut(
        id=int(row["id"]),
        title=row["title"],
        authors=authors,
        year=row["year"],
        published_date=row["published_date"],
        abstract=row["abstract"],
        doi=row["doi"],
        arxiv_id=row["arxiv_id"],
        openalex_id=row["openalex_id"],
        source=row["source"],
        sources=sources,
        url=row["url"],
        pdf_url=row["pdf_url"],
        relevance_score=score,
        score_explanation=explanation,
        summary=row["summary"],
        created_at=row["created_at"],
    )


def _row_to_audit(row: sqlite3.Row) -> AuditLogOut:
    try:
        details = json.loads(row["details"] or "{}")
    except ValueError:
        details = {}
    return AuditLogOut(
        id=int(row["id"]),
        run_id=row["run_id"],
        actor=row["actor"],
        action_type=row["action_type"],
        status=row["status"],
        details=details if isinstance(details, dict) else {"value": details},
        created_at=row["created_at"],
    )


def _load_run_detail(run_id: int) -> ResearchRunDetailResponse:
    with db_session() as connection:
        run_row = connection.execute(
            "SELECT * FROM research_runs WHERE id = ?;", (run_id,)
        ).fetchone()
        if run_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Research run {run_id} not found.",
            )

        paper_rows = connection.execute(
            """
            SELECT p.*,
                   rp.relevance_score AS run_rank_score,
                   rp.score_explanation AS run_score_explanation
            FROM run_papers rp
            JOIN papers p ON p.id = rp.paper_id
            WHERE rp.run_id = ?
            ORDER BY rp.rank_position ASC;
            """,
            (run_id,),
        ).fetchall()

        audit_rows = connection.execute(
            """
            SELECT * FROM audit_logs
            WHERE run_id = ?
            ORDER BY id ASC;
            """,
            (run_id,),
        ).fetchall()

    return ResearchRunDetailResponse(
        run=_row_to_run(run_row),
        papers=[_row_to_paper(r) for r in paper_rows],
        audit_logs=[_row_to_audit(r) for r in audit_rows],
    )


@router.post(
    "/research/runs",
    response_model=ResearchRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_research_run(payload: ResearchSearchRequest) -> ResearchRunDetailResponse:
    """Create a research run and launch autonomous execution in the background."""
    run_id = create_research_run(
        topic=payload.topic,
        result_limit=payload.result_limit,
        sources=list(payload.sources),
    )
    worker = threading.Thread(
        target=execute_research_run,
        args=(run_id,),
        kwargs={
            "topic": payload.topic,
            "result_limit": payload.result_limit,
            "sources": list(payload.sources),
        },
        daemon=True,
    )
    worker.start()
    return _load_run_detail(run_id)


@router.post("/research/search", response_model=ResearchRunDetailResponse)
def run_research_sync(payload: ResearchSearchRequest) -> ResearchRunDetailResponse:
    """Create and execute a research run synchronously until completion."""
    run_id = create_research_run(
        topic=payload.topic,
        result_limit=payload.result_limit,
        sources=list(payload.sources),
    )
    execute_research_run(
        run_id,
        topic=payload.topic,
        result_limit=payload.result_limit,
        sources=list(payload.sources),
    )
    return _load_run_detail(run_id)


@router.get("/research/runs", response_model=list[ResearchRunOut])
def list_research_runs(limit: int = Query(default=25, ge=1, le=100)) -> list[ResearchRunOut]:
    """Return recent research runs from SQLite ordered newest first."""
    with db_session() as connection:
        rows = connection.execute(
            "SELECT * FROM research_runs ORDER BY id DESC LIMIT ?;", (limit,)
        ).fetchall()
    return [_row_to_run(r) for r in rows]


@router.get("/research/runs/{run_id}", response_model=ResearchRunDetailResponse)
def get_research_run_detail(run_id: int) -> ResearchRunDetailResponse:
    """Return full status, ranked papers, and audit trail for a research run."""
    return _load_run_detail(run_id)


@router.post("/research/runs/{run_id}/kill", response_model=KillSwitchResponse)
def kill_research_run(run_id: int) -> KillSwitchResponse:
    """Trigger the kill switch for a specific research run."""
    found = request_run_kill(run_id)
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Research run {run_id} not found.",
        )
    return KillSwitchResponse(
        status="killed",
        killed_runs=[run_id],
        message=f"Kill switch activated for run #{run_id}.",
    )


@router.post("/system/kill", response_model=KillSwitchResponse)
def kill_all_runs() -> KillSwitchResponse:
    """Trigger the global emergency kill switch across all active runs."""
    killed_ids = request_global_kill()
    return KillSwitchResponse(
        status="killed",
        killed_runs=killed_ids,
        message=(
            f"Emergency kill switch activated. Stopped {len(killed_ids)} active run(s)."
        ),
    )


@router.get("/papers", response_model=list[PaperOut])
def list_persisted_papers(limit: int = Query(default=100, ge=1, le=300)) -> list[PaperOut]:
    """Return deduplicated academic papers persisted in SQLite."""
    with db_session() as connection:
        rows = connection.execute(
            """
            SELECT * FROM papers
            ORDER BY COALESCE(relevance_score, 0) DESC, id DESC
            LIMIT ?;
            """,
            (limit,),
        ).fetchall()
    return [_row_to_paper(r) for r in rows]


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_audit_logs(limit: int = Query(default=100, ge=1, le=500)) -> list[AuditLogOut]:
    """Return persisted audit trail records ordered newest first."""
    with db_session() as connection:
        rows = connection.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?;", (limit,)
        ).fetchall()
    return [_row_to_audit(r) for r in rows]
