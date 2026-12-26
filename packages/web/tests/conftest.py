from pathlib import Path

import pytest
from core.repository import PlanRepository
from fastapi.testclient import TestClient
from web.app import create_app


@pytest.fixture
def client(db_path: Path) -> TestClient:
    app = create_app(db_path=db_path)
    return TestClient(app)


@pytest.fixture
def plan_id(repo: PlanRepository) -> int:
    return repo.get_or_create_default()[0]
