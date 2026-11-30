"""SQLite database initialization, safe migrations, and health verification helpers."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterator

from app.config import settings

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS research_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    kill_requested INTEGER NOT NULL DEFAULT 0,
    current_step TEXT NOT NULL DEFAULT 'queued',
    progress_percent INTEGER NOT NULL DEFAULT 0,
    steps_executed INTEGER NOT NULL DEFAULT 0,
    max_steps INTEGER NOT NULL DEFAULT 12,
    result_limit INTEGER NOT NULL DEFAULT 10,
    total_discovered INTEGER NOT NULL DEFAULT 0,
    duplicates_removed INTEGER NOT NULL DEFAULT 0,
    saved_count INTEGER NOT NULL DEFAULT 0,
    source_stats TEXT NOT NULL DEFAULT '{}',
    research_brief TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    title TEXT NOT NULL,
    normalized_title TEXT,
    authors TEXT NOT NULL DEFAULT '[]',
    year INTEGER,
    published_date TEXT,
    abstract TEXT,
    doi TEXT,
    arxiv_id TEXT,
    openalex_id TEXT,
    source TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    url TEXT,
    pdf_url TEXT,
    relevance_score REAL,
    score_explanation TEXT,
    collection_name TEXT,
    summary TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT,
    FOREIGN KEY (run_id) REFERENCES research_runs(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS run_papers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    paper_id INTEGER NOT NULL,
    rank_position INTEGER NOT NULL,
    relevance_score REAL NOT NULL,
    score_explanation TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, paper_id),
    FOREIGN KEY (run_id) REFERENCES research_runs(id) ON DELETE CASCADE,
    FOREIGN KEY (paper_id) REFERENCES papers(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    actor TEXT NOT NULL,
    action_type TEXT NOT NULL,
    status TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES research_runs(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi);
CREATE INDEX IF NOT EXISTS idx_papers_arxiv_id ON papers(arxiv_id);
CREATE INDEX IF NOT EXISTS idx_papers_normalized_title ON papers(normalized_title);
CREATE INDEX IF NOT EXISTS idx_run_papers_run_id ON run_papers(run_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_run_id ON audit_logs(run_id);
"""

MIGRATION_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("research_runs", "current_step", "TEXT NOT NULL DEFAULT 'queued'"),
    ("research_runs", "progress_percent", "INTEGER NOT NULL DEFAULT 0"),
    ("research_runs", "steps_executed", "INTEGER NOT NULL DEFAULT 0"),
    ("research_runs", "max_steps", "INTEGER NOT NULL DEFAULT 8"),
    ("research_runs", "result_limit", "INTEGER NOT NULL DEFAULT 10"),
    ("research_runs", "total_discovered", "INTEGER NOT NULL DEFAULT 0"),
    ("research_runs", "duplicates_removed", "INTEGER NOT NULL DEFAULT 0"),
    ("research_runs", "saved_count", "INTEGER NOT NULL DEFAULT 0"),
    ("research_runs", "source_stats", "TEXT NOT NULL DEFAULT '{}'"),
    ("research_runs", "research_brief", "TEXT"),
    ("papers", "normalized_title", "TEXT"),
    ("papers", "published_date", "TEXT"),
    ("papers", "sources", "TEXT NOT NULL DEFAULT '[]'"),
    ("papers", "score_explanation", "TEXT"),
    ("papers", "updated_at", "TEXT"),
)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row dictionary access and foreign keys enabled."""
    target_path = db_path or settings.database_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target_path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON;")
    return connection


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success, rolls back on error, and closes cleanly."""
    connection = get_connection(db_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _apply_safe_migrations(connection: sqlite3.Connection) -> None:
    """Add Stage 2 columns to an existing Stage 1 SQLite database without losing data."""
    existing_by_table: dict[str, set[str]] = {}
    for table_name, column_name, column_def in MIGRATION_COLUMNS:
        if table_name not in existing_by_table:
            rows = connection.execute(f"PRAGMA table_info({table_name});").fetchall()
            existing_by_table[table_name] = {row["name"] for row in rows}
        if column_name not in existing_by_table[table_name]:
            connection.execute(
                f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def};"
            )
            existing_by_table[table_name].add(column_name)


def init_db(db_path: Path | None = None) -> None:
    """Create initial SQLite tables and apply non-destructive migrations."""
    with db_session(db_path) as connection:
        # Ensure base tables exist before checking columns, then create indexes.
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS research_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                kill_requested INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                error_message TEXT
            );
            CREATE TABLE IF NOT EXISTS papers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER,
                title TEXT NOT NULL,
                authors TEXT NOT NULL DEFAULT '[]',
                year INTEGER,
                abstract TEXT,
                doi TEXT,
                arxiv_id TEXT,
                openalex_id TEXT,
                source TEXT NOT NULL,
                url TEXT,
                pdf_url TEXT,
                relevance_score REAL,
                collection_name TEXT,
                summary TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (run_id) REFERENCES research_runs(id) ON DELETE SET NULL
            );
            """
        )
        _apply_safe_migrations(connection)
        connection.executescript(SCHEMA_SQL)


def record_audit_log(
    connection: sqlite3.Connection,
    *,
    run_id: int | None,
    actor: str,
    action_type: str,
    status: str,
    details: dict[str, Any] | None = None,
) -> int:
    """Insert an audit trail entry inside the active SQLite transaction."""
    cursor = connection.execute(
        """
        INSERT INTO audit_logs (run_id, actor, action_type, status, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        (
            run_id,
            actor,
            action_type,
            status,
            json.dumps(details or {}, ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    return int(cursor.lastrowid)


def check_db_health(db_path: Path | None = None) -> dict:
    """Verify SQLite connectivity and inspect initialized user tables."""
    target_path = db_path or settings.database_path
    with db_session(target_path) as connection:
        connection.execute("SELECT 1;").fetchone()
        rows = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name;
            """
        ).fetchall()
    tables = [row["name"] for row in rows]
    return {
        "status": "connected",
        "database_file": target_path.name,
        "tables": tables,
    }
