import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

os.environ["APP_ENV"] = "test"
os.environ["AUTH_MODE"] = "development"
os.environ["DEV_JWT_SECRET"] = "doc01-integration-test-secret-32-bytes-minimum"
os.environ["JWT_ISSUER"] = "doc01.test"
os.environ["JWT_AUDIENCE"] = "doc01-test-api"
os.environ["EVIDENCE_SCAN_MODE"] = "clamav"
os.environ["EVIDENCE_STORAGE_ROOT"] = "./.test-evidence"

from autotrade.config import get_settings  # noqa: E402
from autotrade.evidence_scanner import ScanResult  # noqa: E402
from autotrade.main import app  # noqa: E402
from autotrade.migrate import apply_migrations  # noqa: E402
from autotrade.routes import evidence as evidence_routes  # noqa: E402


@pytest.fixture(scope="session")
def api_client() -> Iterator[TestClient]:
    get_settings.cache_clear()
    apply_migrations()
    with TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def clean_evidence_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        evidence_routes,
        "scan_evidence_file",
        lambda _path, _settings: ScanResult(
            outcome="clean",
            scanner_name="test-scanner",
            scanner_version="fixture",
            detail="Deterministic clean result for integration tests.",
        ),
    )
