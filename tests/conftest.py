from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from audit_agent.infrastructure import models  # noqa: F401 - populate metadata
from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.db import get_session
from audit_agent.main import app


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch) -> None:
    """Keep ambient .env values (a real webhook secret) out of the test suite."""

    monkeypatch.setattr(settings, "webhook_secret", "")


@pytest.fixture()
def test_engine(tmp_path) -> Generator[Engine, None, None]:
    database_url = f"sqlite:///{tmp_path / 'test.db'}"
    engine = create_engine(
        database_url,
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def session(test_engine: Engine) -> Generator[Session, None, None]:
    with Session(test_engine) as session:
        yield session


@pytest.fixture()
def client(test_engine: Engine) -> Generator[TestClient, None, None]:
    def _get_session() -> Generator[Session, None, None]:
        with Session(test_engine) as session:
            yield session

    app.dependency_overrides[get_session] = _get_session
    # No `with` block: the app lifespan is not needed because the test engine
    # already created the schema. Requests still execute normally.
    test_client = TestClient(app)
    yield test_client
    app.dependency_overrides.clear()
