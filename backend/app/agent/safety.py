"""Safety controls: persistent + in-memory kill switch and execution budget checks."""

from pathlib import Path
import threading

from app.database import db_session, record_audit_log, utc_now_iso

_kill_lock = threading.Lock()
_killed_run_ids: set[int] = set()
_global_kill_active: bool = False


class KillSwitchTriggered(Exception):
    """Raised immediately when an operator activates the kill switch."""


class ExecutionBudgetExceeded(Exception):
    """Raised when an agent run reaches its configured step or HTTP request cap."""


def request_run_kill(
    run_id: int,
    *,
    reason: str = "User activated kill switch",
    db_path: Path | None = None,
) -> bool:
    """Activate the kill switch for a specific run in memory and SQLite."""
    with _kill_lock:
        _killed_run_ids.add(run_id)

    with db_session(db_path) as connection:
        existing = connection.execute(
            "SELECT id, status FROM research_runs WHERE id = ?;", (run_id,)
        ).fetchone()
        if existing is None:
            return False

        now = utc_now_iso()
        new_status = "killed" if existing["status"] in ("pending", "running") else existing["status"]
        connection.execute(
            """
            UPDATE research_runs
            SET kill_requested = 1,
                status = ?,
                current_step = CASE
                    WHEN status IN ('pending', 'running') THEN 'killed_by_user'
                    ELSE current_step
                END,
                updated_at = ?
            WHERE id = ?;
            """,
            (new_status, now, run_id),
        )
        record_audit_log(
            connection,
            run_id=run_id,
            actor="user",
            action_type="kill_switch_requested",
            status="warning",
            details={"reason": reason, "previous_status": existing["status"]},
        )
    return True


def request_global_kill(
    *,
    reason: str = "User activated global emergency stop",
    db_path: Path | None = None,
) -> list[int]:
    """Activate the global kill switch and stop all active/pending runs."""
    with _kill_lock:
        global _global_kill_active
        _global_kill_active = True

    killed_ids: list[int] = []
    with db_session(db_path) as connection:
        active_rows = connection.execute(
            "SELECT id FROM research_runs WHERE status IN ('pending', 'running');"
        ).fetchall()
        now = utc_now_iso()
        for row in active_rows:
            rid = int(row["id"])
            killed_ids.append(rid)
            with _kill_lock:
                _killed_run_ids.add(rid)
            connection.execute(
                """
                UPDATE research_runs
                SET kill_requested = 1,
                    status = 'killed',
                    current_step = 'killed_by_user',
                    updated_at = ?
                WHERE id = ?;
                """,
                (now, rid),
            )
        record_audit_log(
            connection,
            run_id=None,
            actor="user",
            action_type="global_kill_switch_requested",
            status="warning",
            details={"reason": reason, "killed_run_ids": killed_ids},
        )
    return killed_ids


def clear_global_kill() -> None:
    """Reset the in-memory global kill flag (e.g., when starting a fresh explicit run or in tests)."""
    with _kill_lock:
        global _global_kill_active
        _global_kill_active = False


def is_kill_requested(run_id: int, db_path: Path | None = None) -> bool:
    """Check both fast in-memory state and persistent SQLite kill flag."""
    with _kill_lock:
        if _global_kill_active or run_id in _killed_run_ids:
            return True

    with db_session(db_path) as connection:
        row = connection.execute(
            "SELECT kill_requested FROM research_runs WHERE id = ?;", (run_id,)
        ).fetchone()
        if row is not None and int(row["kill_requested"]) == 1:
            with _kill_lock:
                _killed_run_ids.add(run_id)
            return True
    return False


def check_kill_or_abort(run_id: int, db_path: Path | None = None) -> None:
    """Raise KillSwitchTriggered if the kill switch is active for this run."""
    if is_kill_requested(run_id, db_path=db_path):
        raise KillSwitchTriggered(f"Run {run_id} halted by kill switch.")
