import json

from sqlmodel import Session

from audit_agent.domain.entities import AuditRun
from audit_agent.infrastructure.models import RunScopeModel
from audit_agent.infrastructure.repositories.runs import SqlRunRepository
from audit_agent.infrastructure.repositories.scopes import SqlRunScopeRepository


def _run_id(session: Session, sha: str = "a" * 40) -> str:
    run = SqlRunRepository(session).create(
        AuditRun.new("acme/demo", sha, "refs/heads/agent-audit", 3)
    )
    return run.id


def test_replace_and_get_roundtrip(session: Session) -> None:
    run_id = _run_id(session)
    scopes = SqlRunScopeRepository(session)

    scopes.replace(run_id, ("src/app.py", "docs/readme.md"))

    assert scopes.get(run_id) == ("src/app.py", "docs/readme.md")


def test_replace_with_empty_scope_stores_empty_tuple(session: Session) -> None:
    run_id = _run_id(session)
    scopes = SqlRunScopeRepository(session)

    scopes.replace(run_id, ())

    assert scopes.get(run_id) == ()


def test_replace_overwrites_existing_scope(session: Session) -> None:
    run_id = _run_id(session)
    scopes = SqlRunScopeRepository(session)

    scopes.replace(run_id, ("src/app.py",))
    scopes.replace(run_id, ("tests/test_app.py", "src/lib.py"))

    assert scopes.get(run_id) == ("tests/test_app.py", "src/lib.py")


def test_get_missing_scope_returns_empty_tuple(session: Session) -> None:
    scopes = SqlRunScopeRepository(session)

    assert scopes.get("missing-run-id") == ()


def test_get_tolerates_invalid_json(session: Session) -> None:
    run_id = _run_id(session)
    session.add(RunScopeModel(run_id=run_id, paths_json="not-json"))
    session.commit()
    scopes = SqlRunScopeRepository(session)

    assert scopes.get(run_id) == ()


def test_replace_stores_compact_json(session: Session) -> None:
    run_id = _run_id(session)
    scopes = SqlRunScopeRepository(session)

    scopes.replace(run_id, ("src/app.py", "docs/readme.md"))

    model = session.get(RunScopeModel, run_id)
    assert model is not None
    expected = json.dumps(["src/app.py", "docs/readme.md"], separators=(",", ":"))
    assert model.paths_json == expected
