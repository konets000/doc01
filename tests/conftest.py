import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"
os.environ["AUTH_MODE"] = "development"
os.environ["DEV_JWT_SECRET"] = "doc01-integration-test-secret-32-bytes-minimum"
os.environ["JWT_ISSUER"] = "doc01.test"
os.environ["JWT_AUDIENCE"] = "doc01-test-api"

from autotrade.config import get_settings  # noqa: E402
from autotrade.main import app  # noqa: E402
from autotrade.migrate import apply_migrations  # noqa: E402


@pytest.fixture(scope="session")
def api_client() -> Iterator[TestClient]:
    get_settings.cache_clear()
    apply_migrations()
    with TestClient(app) as client:
        yield client
