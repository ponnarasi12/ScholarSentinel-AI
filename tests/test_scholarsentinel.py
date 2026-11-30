"""Comprehensive test suite for ScholarSentinel AI (connectors, agent, safety, API, persistence)."""

from dataclasses import replace
from pathlib import Path
import sys
import time
import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.config as config_mod
import app.database as db_mod
import app.main as main_mod
from app.agent.deduplicator import deduplicate_papers
from app.agent.orchestrator import create_research_run, execute_research_run
from app.agent.safety import clear_global_kill, request_run_kill
from app.connectors.arxiv import search_arxiv
from app.connectors.base import NormalizedPaper, SourceSearchResult, sanitize_http_url
from app.connectors.crossref import search_crossref
from app.connectors.openalex import search_openalex
from app.database import db_session, init_db
from app.main import app


def _patch_db_path(monkeypatch: pytest.MonkeyPatch, db_file: Path) -> None:
    patched = replace(config_mod.settings, database_path=db_file)
    monkeypatch.setattr(config_mod, "settings", patched)
    monkeypatch.setattr(db_mod, "settings", patched)
    monkeypatch.setattr(main_mod, "settings", patched)


@pytest.fixture()
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate each test with a fresh temporary SQLite database."""
    db_file = tmp_path / "test_scholarsentinel.db"
    _patch_db_path(monkeypatch, db_file)
    clear_global_kill()
    init_db(db_file)
    return db_file


def test_stage1_health_endpoint_works(temp_db: Path) -> None:
    """Verify Stage 1 GET /api/health remains healthy with all tables initialized."""
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"]["status"] == "connected"
    for table in ("research_runs", "papers", "run_papers", "audit_logs"):
        assert table in body["database"]["tables"]


def test_empty_and_excessively_long_queries_rejected(temp_db: Path) -> None:
    """Test #2: Reject empty, whitespace, punctuation-only, and oversized queries."""
    with TestClient(app) as client:
        for bad_topic in ("", "   ", "a", "!!!", "x" * 305):
            resp = client.post(
                "/api/research/search",
                json={"topic": bad_topic, "result_limit": 5},
            )
            assert resp.status_code == 422


def test_valid_query_workflow_and_audit_trail(temp_db: Path) -> None:
    """Tests #1 & #9: End-to-end valid query executes all agent steps and logs audit trail."""
    fake_connectors = {
        "arxiv": lambda q, limit: SourceSearchResult(
            source="arxiv",
            status="ok",
            papers=[
                NormalizedPaper(
                    title="Agentic Literature Intelligence for Safety",
                    authors=["Alice Smith", "Bob Jones"],
                    source="arxiv",
                    year=2025,
                    published_date="2025-02-10",
                    abstract="We study autonomous literature intelligence and citation verification in scientific agents.",
                    arxiv_id="2502.00123",
                    doi="10.1000/agent-lit-2025",
                    url="https://arxiv.org/abs/2502.00123v1",
                    pdf_url="https://arxiv.org/pdf/2502.00123v1",
                )
            ],
            duration_ms=25,
        ),
        "crossref": lambda q, limit: SourceSearchResult(
            source="crossref",
            status="ok",
            papers=[
                NormalizedPaper(
                    title="Agentic Literature Intelligence for Safety",
                    authors=["Alice Smith", "Bob Jones"],
                    source="crossref",
                    year=2025,
                    published_date="2025-02-10",
                    abstract="Publisher record.",
                    doi="10.1000/agent-lit-2025",
                    url="https://doi.org/10.1000/agent-lit-2025",
                )
            ],
            duration_ms=30,
        ),
        "openalex": lambda q, limit: SourceSearchResult(
            source="openalex",
            status="ok",
            papers=[
                NormalizedPaper(
                    title="Benchmarking Multi-Agent Tool Safety",
                    authors=["Carol White"],
                    source="openalex",
                    year=2024,
                    published_date="2024-11-01",
                    abstract="An empirical benchmark for tool safety and kill switches.",
                    openalex_id="W123456789",
                    url="https://openalex.org/W123456789",
                )
            ],
            duration_ms=20,
        ),
    }

    run_id = create_research_run(
        topic="agentic literature intelligence safety",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        db_path=temp_db,
    )
    execute_research_run(
        run_id,
        topic="agentic literature intelligence safety",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        connectors=fake_connectors,
        db_path=temp_db,
    )

    with TestClient(app) as client:
        detail = client.get(f"/api/research/runs/{run_id}").json()

    assert detail["run"]["status"] == "completed"
    assert detail["run"]["total_discovered"] == 3
    assert detail["run"]["duplicates_removed"] == 1
    assert detail["run"]["saved_count"] == 2
    assert len(detail["papers"]) == 2
    assert "arxiv" in detail["papers"][0]["sources"]
    assert "crossref" in detail["papers"][0]["sources"]
    assert "Evidence" in (detail["papers"][0]["summary"] or "") or "Abstract evidence" in (detail["papers"][0]["summary"] or "")

    actions = [log["action_type"] for log in detail["audit_logs"]]
    for expected in (
        "research_run_created",
        "search_plan_created",
        "source_search_arxiv",
        "source_search_crossref",
        "source_search_openalex",
        "results_verified",
        "deduplication_completed",
        "research_completed",
    ):
        assert expected in actions


def test_no_matching_papers(temp_db: Path) -> None:
    """Test #3: Query returning 0 papers from all sources completes honestly with 0 papers."""
    empty_connectors = {
        src: (lambda q, limit, s=src: SourceSearchResult(source=s, status="empty", papers=[], duration_ms=10))
        for src in ("arxiv", "crossref", "openalex")
    }
    run_id = create_research_run(
        topic="zzqxjnonexistenttopic998877",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        db_path=temp_db,
    )
    execute_research_run(
        run_id,
        topic="zzqxjnonexistenttopic998877",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        connectors=empty_connectors,
        db_path=temp_db,
    )

    with TestClient(app) as client:
        detail = client.get(f"/api/research/runs/{run_id}").json()

    assert detail["run"]["status"] == "completed"
    assert detail["run"]["saved_count"] == 0
    assert detail["papers"] == []
    assert "No matching papers were found" in detail["run"]["research_brief"]


def test_deduplication_and_no_false_merges(temp_db: Path) -> None:
    """Test #4: Deduplicate DOI/arXiv/title matches while preserving distinct papers."""
    papers = [
        NormalizedPaper(
            title="Autonomous Research Agents in Practice",
            authors=["Jane Doe"],
            source="arxiv",
            year=2025,
            arxiv_id="2501.00001",
            doi="10.5555/unique1",
        ),
        NormalizedPaper(
            title="Autonomous Research Agents in Practice",
            authors=["Jane Doe"],
            source="crossref",
            year=2025,
            doi="https://doi.org/10.5555/UNIQUE1",
            abstract="Longer abstract from Crossref.",
        ),
        NormalizedPaper(
            title="Autonomous Research Agents in Practice",
            authors=["Jane Doe"],
            source="openalex",
            year=2025,
            arxiv_id="2501.00001",
        ),
        # Distinct paper with same generic/similar title but different authors and year
        NormalizedPaper(
            title="Autonomous Research Agents in Practice",
            authors=["Completely Different Author"],
            source="crossref",
            year=2018,
            doi="10.5555/unrelated2018",
        ),
    ]
    unique, removed = deduplicate_papers(papers)
    assert removed == 2
    assert len(unique) == 2
    assert unique[0].abstract == "Longer abstract from Crossref."
    assert set(unique[0].sources) == {"arxiv", "crossref", "openalex"}


def test_repeated_searches_do_not_duplicate_sqlite_papers(temp_db: Path) -> None:
    """Test #4 & #7: Repeated runs reuse existing SQLite paper rows instead of duplicating them."""
    connector = {
        "arxiv": lambda q, limit: SourceSearchResult(
            source="arxiv",
            status="ok",
            papers=[
                NormalizedPaper(
                    title="Persistent Literature Graph Paper",
                    authors=["Ada Lovelace"],
                    source="arxiv",
                    year=2024,
                    arxiv_id="2405.11111",
                    doi="10.1000/persist-1",
                    abstract="Studying persistent SQLite literature stores.",
                    url="https://arxiv.org/abs/2405.11111",
                )
            ],
        )
    }

    for _ in range(2):
        rid = create_research_run(
            topic="persistent literature graph",
            result_limit=5,
            sources=["arxiv"],
            db_path=temp_db,
        )
        execute_research_run(
            rid,
            topic="persistent literature graph",
            result_limit=5,
            sources=["arxiv"],
            connectors=connector,
            db_path=temp_db,
        )

    with db_session(temp_db) as conn:
        paper_count = conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0]
        run_count = conn.execute("SELECT COUNT(*) FROM research_runs;").fetchone()[0]
    assert paper_count == 1
    assert run_count == 2


def test_unavailable_academic_source_handled_gracefully(temp_db: Path) -> None:
    """Test #5: One source returning HTTP 503 does not crash the run or fabricate results."""
    def failing_transport(_: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="Service Unavailable")

    with httpx.Client(transport=httpx.MockTransport(failing_transport)) as mock_client:
        crossref_res = search_crossref("llm safety", 5, client=mock_client)
    assert crossref_res.status == "error"
    assert crossref_res.papers == []
    assert "503" in (crossref_res.error_message or "")

    mixed_connectors = {
        "arxiv": lambda q, limit: SourceSearchResult(
            source="arxiv",
            status="ok",
            papers=[
                NormalizedPaper(
                    title="Resilient Multi-Source Discovery",
                    authors=["Alan Turing"],
                    source="arxiv",
                    year=2025,
                    arxiv_id="2503.00009",
                    url="https://arxiv.org/abs/2503.00009",
                )
            ],
        ),
        "crossref": lambda q, limit: crossref_res,
    }
    rid = create_research_run(
        topic="resilient discovery",
        result_limit=5,
        sources=["arxiv", "crossref"],
        db_path=temp_db,
    )
    execute_research_run(
        rid,
        topic="resilient discovery",
        result_limit=5,
        sources=["arxiv", "crossref"],
        connectors=mixed_connectors,
        db_path=temp_db,
    )

    with TestClient(app) as client:
        detail = client.get(f"/api/research/runs/{rid}").json()
    assert detail["run"]["status"] == "completed_with_warnings"
    assert detail["run"]["saved_count"] == 1
    assert detail["run"]["source_stats"]["crossref"]["status"] == "error"


def test_malformed_external_responses_and_untrusted_urls(temp_db: Path) -> None:
    """Test #6: Malformed XML/JSON and unsafe javascript: URLs are safely rejected/sanitized."""
    bad_xml_transport = httpx.MockTransport(
        lambda _: httpx.Response(200, text="<feed><unclosed></feed>")
    )
    with httpx.Client(transport=bad_xml_transport) as client:
        arxiv_res = search_arxiv("agents", 5, client=client)
    assert arxiv_res.status == "error"
    assert "Malformed XML" in (arxiv_res.error_message or "")

    bad_json_transport = httpx.MockTransport(
        lambda _: httpx.Response(200, text="{not valid json")
    )
    with httpx.Client(transport=bad_json_transport) as client:
        crossref_res = search_crossref("agents", 5, client=client)
        openalex_res = search_openalex("agents", 5, client=client)
    assert crossref_res.status == "error"
    assert openalex_res.status == "error"

    assert sanitize_http_url("javascript:alert(1)") is None
    assert sanitize_http_url("https://arxiv.org/abs/2501.00001") == "https://arxiv.org/abs/2501.00001"


def test_sqlite_persistence_across_backend_reinit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test #7: Data persists on disk across re-initializing SQLite (simulating backend restart)."""
    db_file = tmp_path / "restart_persist.db"
    _patch_db_path(monkeypatch, db_file)
    clear_global_kill()
    init_db(db_file)

    rid = create_research_run(
        topic="sqlite persistence check",
        result_limit=3,
        sources=["openalex"],
        db_path=db_file,
    )
    execute_research_run(
        rid,
        topic="sqlite persistence check",
        result_limit=3,
        sources=["openalex"],
        connectors={
            "openalex": lambda q, limit: SourceSearchResult(
                source="openalex",
                status="ok",
                papers=[
                    NormalizedPaper(
                        title="SQLite Persistence Verification Study",
                        authors=["Grace Hopper"],
                        source="openalex",
                        year=2025,
                        openalex_id="W9999",
                        url="https://openalex.org/W9999",
                    )
                ],
            )
        },
        db_path=db_file,
    )

    # Simulate backend restart by calling init_db again and querying through a fresh TestClient
    init_db(db_file)
    with TestClient(app) as client:
        runs = client.get("/api/research/runs").json()
        papers = client.get("/api/papers").json()
        logs = client.get("/api/audit-logs").json()

    assert len(runs) == 1
    assert runs[0]["topic"] == "sqlite persistence check"
    assert len(papers) == 1
    assert papers[0]["title"] == "SQLite Persistence Verification Study"
    assert len(logs) >= 5


def test_kill_switch_stops_mid_run_and_logs_audit(temp_db: Path) -> None:
    """Test #8 & #9: Kill switch stops remaining source searches and records audit trail."""
    executed_sources: list[str] = []

    def slow_arxiv(q: str, limit: int) -> SourceSearchResult:
        executed_sources.append("arxiv")
        # Trigger kill switch while step 2 is in progress before Crossref/OpenAlex run
        request_run_kill(rid, reason="Automated kill switch test", db_path=temp_db)
        time.sleep(0.05)
        return SourceSearchResult(source="arxiv", status="ok", papers=[])

    def should_not_run(src: str):
        def _fn(q: str, limit: int) -> SourceSearchResult:
            executed_sources.append(src)
            return SourceSearchResult(source=src, status="ok", papers=[])
        return _fn

    rid = create_research_run(
        topic="kill switch interruption",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        db_path=temp_db,
    )
    execute_research_run(
        rid,
        topic="kill switch interruption",
        result_limit=5,
        sources=["arxiv", "crossref", "openalex"],
        connectors={
            "arxiv": slow_arxiv,
            "crossref": should_not_run("crossref"),
            "openalex": should_not_run("openalex"),
        },
        db_path=temp_db,
    )

    assert executed_sources == ["arxiv"]
    with TestClient(app) as client:
        detail = client.get(f"/api/research/runs/{rid}").json()
    assert detail["run"]["status"] == "killed"
    assert detail["run"]["kill_requested"] is True
    actions = [log["action_type"] for log in detail["audit_logs"]]
    assert "kill_switch_requested" in actions
    assert "kill_switch_triggered" in actions
