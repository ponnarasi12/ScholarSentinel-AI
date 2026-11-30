"""Autonomous research agent orchestrator with planning, tool execution, safety, and persistence."""

import json
import logging
from pathlib import Path
import sqlite3
from typing import Callable

from app.agent.deduplicator import deduplicate_papers, find_existing_paper_row
from app.agent.notes import generate_paper_notes, generate_research_brief
from app.agent.ranker import extract_query_terms, rank_papers
from app.agent.safety import (
    ExecutionBudgetExceeded,
    KillSwitchTriggered,
    check_kill_or_abort,
    clear_global_kill,
)
from app.config import settings
from app.connectors.arxiv import search_arxiv
from app.connectors.base import NormalizedPaper, SourceSearchResult, normalize_title
from app.connectors.crossref import search_crossref
from app.connectors.openalex import search_openalex
from app.database import db_session, record_audit_log, utc_now_iso
from app.models import SourceStat

logger = logging.getLogger(__name__)

ConnectorFn = Callable[[str, int], SourceSearchResult]

DEFAULT_CONNECTORS: dict[str, ConnectorFn] = {
    "arxiv": search_arxiv,
    "crossref": search_crossref,
    "openalex": search_openalex,
}


def _update_run_state(
    run_id: int,
    *,
    db_path: Path | None = None,
    status: str | None = None,
    current_step: str | None = None,
    progress_percent: int | None = None,
    steps_executed: int | None = None,
    total_discovered: int | None = None,
    duplicates_removed: int | None = None,
    saved_count: int | None = None,
    source_stats: dict[str, SourceStat] | None = None,
    research_brief: str | None = None,
    error_message: str | None = None,
) -> None:
    """Persist live agent progress and status fields to SQLite."""
    updates: list[str] = ["updated_at = ?"]
    values: list[object] = [utc_now_iso()]

    field_map = {
        "status": status,
        "current_step": current_step,
        "progress_percent": progress_percent,
        "steps_executed": steps_executed,
        "total_discovered": total_discovered,
        "duplicates_removed": duplicates_removed,
        "saved_count": saved_count,
        "research_brief": research_brief,
        "error_message": error_message,
    }
    for col, val in field_map.items():
        if val is not None:
            updates.append(f"{col} = ?")
            values.append(val)

    if source_stats is not None:
        updates.append("source_stats = ?")
        values.append(
            json.dumps({k: v.model_dump() for k, v in source_stats.items()}, ensure_ascii=False)
        )

    values.append(run_id)
    sql = f"UPDATE research_runs SET {', '.join(updates)} WHERE id = ?;"
    with db_session(db_path) as connection:
        connection.execute(sql, values)


def _upsert_paper(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    paper: NormalizedPaper,
    relevance_score: float,
    score_explanation: str,
    summary_notes: str,
) -> int:
    """Insert a new unique paper or merge new metadata into an existing SQLite row."""
    existing = find_existing_paper_row(connection, paper)
    now = utc_now_iso()
    norm_title = normalize_title(paper.title)

    if existing is None:
        cursor = connection.execute(
            """
            INSERT INTO papers (
                run_id, title, normalized_title, authors, year, published_date,
                abstract, doi, arxiv_id, openalex_id, source, sources,
                url, pdf_url, relevance_score, score_explanation, summary,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                run_id,
                paper.title,
                norm_title,
                json.dumps(paper.authors, ensure_ascii=False),
                paper.year,
                paper.published_date,
                paper.abstract,
                paper.doi,
                paper.arxiv_id,
                paper.openalex_id,
                paper.source,
                json.dumps(paper.sources, ensure_ascii=False),
                paper.url,
                paper.pdf_url,
                relevance_score,
                score_explanation,
                summary_notes,
                now,
                now,
            ),
        )
        return int(cursor.lastrowid)

    try:
        old_authors = json.loads(existing["authors"] or "[]")
    except ValueError:
        old_authors = []
    try:
        old_sources = json.loads(existing["sources"] or "[]")
    except ValueError:
        old_sources = [existing["source"]] if existing["source"] else []

    merged_sources = list(dict.fromkeys([*old_sources, *paper.sources, paper.source]))
    merged_authors = (
        paper.authors if len(paper.authors) > len(old_authors) else old_authors
    )
    old_abstract = existing["abstract"]
    merged_abstract = (
        paper.abstract
        if paper.abstract and (not old_abstract or len(paper.abstract) > len(old_abstract))
        else old_abstract
    )
    old_pub_date = existing["published_date"]
    merged_pub_date = (
        paper.published_date
        if paper.published_date
        and (not old_pub_date or len(paper.published_date) > len(old_pub_date))
        else old_pub_date
    )

    connection.execute(
        """
        UPDATE papers
        SET authors = ?,
            year = COALESCE(year, ?),
            published_date = ?,
            abstract = ?,
            doi = COALESCE(doi, ?),
            arxiv_id = COALESCE(arxiv_id, ?),
            openalex_id = COALESCE(openalex_id, ?),
            sources = ?,
            url = COALESCE(url, ?),
            pdf_url = COALESCE(pdf_url, ?),
            relevance_score = ?,
            score_explanation = ?,
            summary = ?,
            updated_at = ?
        WHERE id = ?;
        """,
        (
            json.dumps(merged_authors, ensure_ascii=False),
            paper.year,
            merged_pub_date,
            merged_abstract,
            paper.doi,
            paper.arxiv_id,
            paper.openalex_id,
            json.dumps(merged_sources, ensure_ascii=False),
            paper.url,
            paper.pdf_url,
            relevance_score,
            score_explanation,
            summary_notes,
            now,
            existing["id"],
        ),
    )
    return int(existing["id"])


def create_research_run(
    *,
    topic: str,
    result_limit: int,
    sources: list[str],
    db_path: Path | None = None,
) -> int:
    """Create a pending research_runs record and log creation in audit_logs."""
    clear_global_kill()
    now = utc_now_iso()
    initial_stats = {
        src: SourceStat(source=src, status="pending", fetched_count=0, duration_ms=0).model_dump()
        for src in sources
    }
    with db_session(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO research_runs (
                topic, status, kill_requested, current_step, progress_percent,
                steps_executed, max_steps, result_limit, source_stats,
                created_at, updated_at
            ) VALUES (?, 'running', 0, 'task_created', 5, 0, ?, ?, ?, ?, ?);
            """,
            (
                topic,
                settings.max_steps_per_run,
                result_limit,
                json.dumps(initial_stats, ensure_ascii=False),
                now,
                now,
            ),
        )
        run_id = int(cursor.lastrowid)
        record_audit_log(
            connection,
            run_id=run_id,
            actor="user",
            action_type="research_run_created",
            status="ok",
            details={
                "topic": topic,
                "result_limit": result_limit,
                "sources": sources,
                "max_steps": settings.max_steps_per_run,
                "max_requests": settings.max_requests_per_run,
            },
        )
    return run_id


def execute_research_run(
    run_id: int,
    *,
    topic: str,
    result_limit: int,
    sources: list[str],
    connectors: dict[str, ConnectorFn] | None = None,
    db_path: Path | None = None,
) -> None:
    """Run the full autonomous research workflow with safety checks and audit logging."""
    active_connectors = connectors or DEFAULT_CONNECTORS
    steps_executed = 0
    requests_made = 0
    source_stats: dict[str, SourceStat] = {
        src: SourceStat(source=src, status="pending", fetched_count=0, duration_ms=0)
        for src in sources
    }

    def advance_step(step_name: str, progress: int) -> None:
        nonlocal steps_executed
        check_kill_or_abort(run_id, db_path=db_path)
        steps_executed += 1
        if steps_executed > settings.max_steps_per_run:
            raise ExecutionBudgetExceeded(
                f"Exceeded maximum execution steps ({settings.max_steps_per_run})."
            )
        _update_run_state(
            run_id,
            db_path=db_path,
            current_step=step_name,
            progress_percent=progress,
            steps_executed=steps_executed,
            source_stats=source_stats,
        )

    try:
        # Step 1: Search Planning
        advance_step("planning_search", 15)
        keywords = extract_query_terms(topic)
        planned_query = " ".join(keywords) if keywords else topic
        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="search_plan_created",
                status="ok",
                details={
                    "original_topic": topic,
                    "extracted_keywords": keywords,
                    "planned_query": planned_query,
                    "planned_sources": sources,
                    "limit_per_source": result_limit,
                },
            )

        # Step 2: Execute Academic Source Tools
        raw_papers: list[NormalizedPaper] = []
        total_sources = max(1, len(sources))
        for index, source_name in enumerate(sources):
            progress_pct = 20 + int(((index + 1) / total_sources) * 35)
            advance_step(f"searching_{source_name}", progress_pct)

            if requests_made >= settings.max_requests_per_run:
                raise ExecutionBudgetExceeded(
                    f"Exceeded maximum external API requests ({settings.max_requests_per_run})."
                )
            connector = active_connectors.get(source_name)
            if connector is None:
                source_stats[source_name] = SourceStat(
                    source=source_name,
                    status="error",
                    fetched_count=0,
                    duration_ms=0,
                    error_message=f"Unknown connector '{source_name}'",
                )
                continue

            requests_made += 1
            result = connector(topic, result_limit)
            source_stats[source_name] = SourceStat(
                source=source_name,
                status=result.status,
                fetched_count=len(result.papers),
                duration_ms=result.duration_ms,
                error_message=result.error_message,
            )
            raw_papers.extend(result.papers)

            with db_session(db_path) as connection:
                record_audit_log(
                    connection,
                    run_id=run_id,
                    actor="agent",
                    action_type=f"source_search_{source_name}",
                    status="error" if result.status == "error" else "ok",
                    details={
                        "source": source_name,
                        "result_status": result.status,
                        "fetched_count": len(result.papers),
                        "duration_ms": result.duration_ms,
                        "error_message": result.error_message,
                    },
                )

            _update_run_state(
                run_id,
                db_path=db_path,
                total_discovered=len(raw_papers),
                source_stats=source_stats,
            )

        # Step 3: Verify Retrieved Results
        advance_step("verifying_results", 65)
        failed_sources = [s for s, st in source_stats.items() if st.status == "error"]
        ok_or_empty_sources = [s for s, st in source_stats.items() if st.status != "error"]

        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="results_verified",
                status="warning" if failed_sources else "ok",
                details={
                    "raw_count": len(raw_papers),
                    "successful_sources": ok_or_empty_sources,
                    "failed_sources": failed_sources,
                },
            )

        if not ok_or_empty_sources:
            brief = generate_research_brief(
                topic=topic,
                ranked_papers=[],
                source_stats=source_stats,
                duplicates_removed=0,
            )
            _update_run_state(
                run_id,
                db_path=db_path,
                status="failed",
                current_step="failed",
                progress_percent=100,
                total_discovered=0,
                duplicates_removed=0,
                saved_count=0,
                source_stats=source_stats,
                research_brief=brief,
                error_message="All selected academic sources were unavailable or returned errors.",
            )
            return

        # Step 4: Deduplicate Papers
        advance_step("deduplicating", 75)
        unique_papers, duplicates_removed = deduplicate_papers(raw_papers)
        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="deduplication_completed",
                status="ok",
                details={
                    "raw_count": len(raw_papers),
                    "unique_count": len(unique_papers),
                    "duplicates_removed": duplicates_removed,
                },
            )

        # Step 5: Explainable Relevance Ranking
        advance_step("ranking_papers", 85)
        ranked = rank_papers(unique_papers, topic)

        # Step 6: Evidence-Backed Notes & Brief
        advance_step("generating_notes", 92)
        papers_with_notes: list[tuple[NormalizedPaper, float, str, str]] = []
        for paper, score, explanation in ranked:
            notes = generate_paper_notes(
                paper,
                relevance_score=score,
                score_explanation=explanation,
            )
            papers_with_notes.append((paper, score, explanation, notes))

        brief = generate_research_brief(
            topic=topic,
            ranked_papers=ranked,
            source_stats=source_stats,
            duplicates_removed=duplicates_removed,
        )

        # Step 7: Persist to SQLite (check kill switch right before writing)
        advance_step("persisting_results", 97)
        now = utc_now_iso()
        with db_session(db_path) as connection:
            for rank_pos, (paper, score, explanation, notes) in enumerate(
                papers_with_notes, start=1
            ):
                paper_id = _upsert_paper(
                    connection,
                    run_id=run_id,
                    paper=paper,
                    relevance_score=score,
                    score_explanation=explanation,
                    summary_notes=notes,
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO run_papers (
                        run_id, paper_id, rank_position, relevance_score,
                        score_explanation, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (run_id, paper_id, rank_pos, score, explanation, now),
                )

            final_status = "completed_with_warnings" if failed_sources else "completed"
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="research_completed",
                status="warning" if failed_sources else "ok",
                details={
                    "final_status": final_status,
                    "total_discovered": len(raw_papers),
                    "duplicates_removed": duplicates_removed,
                    "saved_count": len(papers_with_notes),
                    "failed_sources": failed_sources,
                },
            )

        _update_run_state(
            run_id,
            db_path=db_path,
            status=final_status,
            current_step="completed",
            progress_percent=100,
            total_discovered=len(raw_papers),
            duplicates_removed=duplicates_removed,
            saved_count=len(papers_with_notes),
            source_stats=source_stats,
            research_brief=brief,
            error_message=(
                f"Partial warnings: {', '.join(failed_sources)} unavailable."
                if failed_sources
                else None
            ),
        )

    except KillSwitchTriggered as exc:
        logger.warning("Research run %s stopped by kill switch", run_id)
        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="kill_switch_triggered",
                status="warning",
                details={"message": str(exc), "steps_executed": steps_executed},
            )
        _update_run_state(
            run_id,
            db_path=db_path,
            status="killed",
            current_step="killed_by_user",
            source_stats=source_stats,
            error_message="Stopped by user kill switch.",
        )

    except ExecutionBudgetExceeded as exc:
        logger.warning("Research run %s stopped by budget limit: %s", run_id, exc)
        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="execution_budget_exceeded",
                status="error",
                details={"message": str(exc), "steps_executed": steps_executed},
            )
        _update_run_state(
            run_id,
            db_path=db_path,
            status="failed",
            current_step="budget_exceeded",
            source_stats=source_stats,
            error_message=str(exc),
        )

    except Exception as exc:
        logger.exception("Research run %s failed unexpectedly", run_id)
        with db_session(db_path) as connection:
            record_audit_log(
                connection,
                run_id=run_id,
                actor="agent",
                action_type="research_failed",
                status="error",
                details={"error": f"{exc.__class__.__name__}: {exc}"},
            )
        _update_run_state(
            run_id,
            db_path=db_path,
            status="failed",
            current_step="failed",
            source_stats=source_stats,
            error_message=f"Agent execution failed: {exc.__class__.__name__}",
        )
